"""Audit-preserving, stopped-run migration of the stage-three deadline only."""
import copy
from datetime import datetime
import hashlib
import json
from pathlib import Path
import shutil
import time

import psutil
import torch

from vgc_pipeline.storage import atomic_json, replace_with_retry

ROOT = Path(__file__).resolve().parents[1]
RUN = ROOT / 'artifacts/stage3'
CONFIG = ROOT / 'configs/stage3.json'


def config_hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def equal(left, right):
    assert type(left) is type(right)
    if isinstance(left, torch.Tensor):
        assert torch.equal(left, right)
    elif isinstance(left, dict):
        assert left.keys() == right.keys()
        for key in left:
            equal(left[key], right[key])
    elif isinstance(left, (tuple, list)):
        assert len(left) == len(right)
        for a, b in zip(left, right):
            equal(a, b)
    else:
        assert left == right


def main():
    status = json.loads((RUN / 'status.json').read_text())
    assert status['state'] in ('stopped', 'window_complete')
    assert not psutil.pid_exists(status['pid']), 'Trainer must have fully exited'
    old = json.loads(CONFIG.read_text())
    assert old['window_end_unix'] == 1792400117, 'Unexpected previous deadline'
    new = copy.deepcopy(old)
    new['window_end_unix'] = int(datetime.fromisoformat('2026-10-20T06:00:00+08:00').timestamp())
    assert new['window_end_unix'] > old['window_end_unix']
    manifest_path = RUN / 'implementation.json'
    manifest = json.loads(manifest_path.read_text())
    assert manifest['config_hash'] == config_hash(old)
    for name, expected in manifest['source_sha256'].items():
        assert hashlib.sha256((ROOT / name).read_bytes()).hexdigest() == expected, name
    latest = RUN / json.loads((RUN / 'latest.json').read_text())['path']
    paths = [latest] + [RUN / name for name in ('champion.pt', 'evaluated-latest.pt') if (RUN / name).exists()]
    archive = RUN / 'migrations' / 'deadline-20261020-0600-gmt8'
    archive.mkdir(parents=True, exist_ok=False)
    shutil.copy2(CONFIG, archive / CONFIG.name)
    shutil.copy2(manifest_path, archive / manifest_path.name)
    shutil.copy2(RUN / 'status.json', archive / 'status.json')
    staged = []
    records = []
    for path in paths:
        backup = archive / path.name
        shutil.copy2(path, backup)
        saved = torch.load(backup, map_location='cpu', weights_only=False)
        assert saved['config'] == old
        if 'config_hash' in saved:
            assert saved['config_hash'] == config_hash(old)
        saved['config'] = new
        if 'config_hash' in saved:
            saved['config_hash'] = config_hash(new)
        temporary = path.with_suffix('.deadline.tmp')
        torch.save(saved, temporary)
        checked = torch.load(temporary, map_location='cpu', weights_only=False)
        original = torch.load(backup, map_location='cpu', weights_only=False)
        for key in ('config', 'config_hash'):
            original.pop(key, None)
            checked.pop(key, None)
        equal(original, checked)
        staged.append((temporary, path))
        records.append({'path': str(path.relative_to(ROOT)), 'backup_sha256': hashlib.sha256(backup.read_bytes()).hexdigest(),
                        'migrated_sha256': hashlib.sha256(temporary.read_bytes()).hexdigest(), 'all_non_config_state_exactly_equal': True})
    # All source and tensor checks pass before committing the stopped-run migration.
    for temporary, path in staged:
        replace_with_retry(temporary, path)
    atomic_json(CONFIG, new)
    manifest['config_hash'] = config_hash(new)
    atomic_json(manifest_path, manifest)
    audit = {'authorized_request': 'Extend until 20 October 2026 06:00 GMT+8', 'migrated_at_unix': time.time(),
             'old_window_end_unix': old['window_end_unix'], 'new_window_end_unix': new['window_end_unix'],
             'old_config_hash': config_hash(old), 'new_config_hash': config_hash(new),
             'only_config_key_changed': 'window_end_unix', 'source_hashes_unchanged': True, 'checkpoints': records}
    atomic_json(archive / 'audit.json', audit)
    print(json.dumps(audit, indent=2))


if __name__ == '__main__':
    main()
