"""Atomic publication with bounded retries for Windows readers/scanners."""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import time


def replace_with_retry(source, destination, timeout=2.0):
    deadline = time.monotonic() + timeout
    delay = 0.025
    while True:
        try:
            os.replace(source, destination)
            return
        except OSError as exc:
            # Windows readers may omit FILE_SHARE_DELETE, temporarily preventing
            # replacement. Do not retry disk errors, missing files, etc.
            transient = isinstance(exc, PermissionError) or getattr(exc, 'winerror', None) in (5, 32, 33)
            remaining = deadline - time.monotonic()
            if not transient or remaining <= 0:
                raise
            time.sleep(min(delay, remaining))
            delay = min(delay * 2, 0.2)


def atomic_json(path, value, timeout=2.0):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent,
                                         prefix=path.name + '.', suffix='.tmp', delete=False) as f:
            temporary = Path(f.name)
            json.dump(value, f, indent=2)
            f.write('\n')
            f.flush()
        replace_with_retry(temporary, path, timeout=timeout)
    finally:
        if temporary is not None:
            try: temporary.unlink(missing_ok=True)
            except OSError: pass


def latest_status(primary):
    """Read whichever successfully published status copy has the newest heartbeat."""
    primary = Path(primary)
    candidates = []
    for path in (primary, primary.with_name('status-fallback.json')):
        try:
            status = json.loads(path.read_text(encoding='utf-8'))
            candidates.append(status)
        except (OSError, ValueError):
            continue
    return max(candidates, key=lambda s: s.get('updated_at_unix', 0)) if candidates else {'state': 'not_started'}
