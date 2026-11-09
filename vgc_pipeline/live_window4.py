"""Torch-free owner process: observe live runner exit and finalize stale reports."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import psutil

from .live_reporting4 import TERMINAL, finalize_interruption
from .storage import atomic_json, latest_status

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', default='configs/stage4-live-20261026.json')
    args = parser.parse_args()
    cfg = json.loads((ROOT / args.config).read_text())
    deadline = cfg['deadline_unix']
    if time.time() >= deadline:
        raise RuntimeError('Authorized deadline passed; no runner launched')
    out = (ROOT / cfg['run_directory']).resolve()
    out.relative_to(ROOT)
    out.mkdir(parents=True, exist_ok=True)
    runner = cfg.get('runner_module', 'vgc_pipeline.live_stage4')
    if runner not in {'vgc_pipeline.live_stage4', 'vgc_pipeline.challenge_batch4', 'vgc_pipeline.ladder_v5'}:
        raise ValueError('Unknown live runner module')
    child = subprocess.Popen([sys.executable, '-m', runner, 'run', '--config', args.config],
                             cwd=ROOT, creationflags=subprocess.CREATE_NO_WINDOW)
    started = time.time()
    stop_requested_at = None
    reason = None
    while child.poll() is None:
        now = time.time()
        status = latest_status(out / 'status.json')
        heartbeat = status.get('updated_at_unix', started)
        # A prior session's status does not serve as this new child's heartbeat.
        if heartbeat < started:
            heartbeat = started
        if stop_requested_at is None and (now >= deadline or now - heartbeat > 90):
            reason = 'Authorized live deadline reached' if now >= deadline else 'Live runner heartbeat absent for 90 seconds'
            stop_requested_at = now
            atomic_json(out / 'control.json', {'action': 'stop', 'reason': reason})
        if stop_requested_at is not None and now - stop_requested_at > 10:
            # Terminate only this owned child tree, never unrelated Python/Node processes.
            try:
                process = psutil.Process(child.pid)
                for descendant in reversed(process.children(recursive=True)):
                    try:
                        descendant.kill()
                    except psutil.NoSuchProcess:
                        pass
                process.kill()
            except psutil.NoSuchProcess:
                pass
            child.wait(timeout=5)
            break
        atomic_json(out / 'live-supervisor.json', {'state': 'watching', 'pid': os.getpid(),
                    'runner_launcher_pid': child.pid, 'started_at': started, 'updated_at_unix': now,
                    'deadline_unix': deadline, 'stop_reason': reason})
        time.sleep(1)
    code = child.wait()
    status = latest_status(out / 'status.json')
    if (out / 'session.json').exists() and status.get('state') not in TERMINAL:
        finalize_interruption(out, verified_process_absent=True, exit_code=code,
                              reason=reason or f'Live runner exited without a final status (exit code {code}); cause unconfirmed')
    atomic_json(out / 'live-supervisor.json', {'state': 'exited', 'runner_exit_code': code,
                'updated_at_unix': time.time(), 'deadline_unix': deadline, 'stop_reason': reason})


if __name__ == '__main__':
    main()
