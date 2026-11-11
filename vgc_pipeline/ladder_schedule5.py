"""Local 2-hour rated evaluation windows / 30-minute breaks, with an absolute cutoff."""
from __future__ import annotations

import argparse
import ctypes
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from .storage import atomic_json, latest_status

ROOT = Path(__file__).resolve().parents[1]
HK = timezone(timedelta(hours=8))


def windows(start, deadline, play_seconds=7200, break_seconds=1800):
    if play_seconds <= 0 or break_seconds < 0 or deadline <= start:
        raise ValueError('Invalid ladder evaluation schedule')
    result = []
    while start < deadline:
        result.append({'start': start, 'end': min(start + play_seconds, deadline)})
        start += play_seconds + break_seconds
    return result


def local_time(value):
    return datetime.fromtimestamp(value, HK).strftime('%d %b %H:%M GMT+8')


def run(config_path):
    cfg = json.loads(config_path.read_text())
    out = (ROOT / cfg['run_directory']).resolve()
    out.relative_to(ROOT)
    out.mkdir(parents=True, exist_ok=True)
    if time.time() >= cfg['deadline_unix']:
        raise RuntimeError('Authorized cutoff has passed; no games started')
    import msvcrt
    lock = (out / 'schedule.lock').open('a+b')
    lock.seek(0)
    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
    plan_path = out / 'schedule.json'
    if plan_path.exists():
        raise RuntimeError('Schedule already exists; inspect it before attempting recovery')
    plan = {'settings': cfg, 'created_at': time.time(), 'windows': windows(time.time(), cfg['deadline_unix'])}
    atomic_json(plan_path, plan)
    awake = ctypes.windll.kernel32.SetThreadExecutionState(0x80000001)
    if not awake:
        raise RuntimeError('Could not keep system awake for the authorized evaluation')
    child = None
    last_report = 0.

    def control():
        try:
            return json.loads((out / 'control.json').read_text()).get('action', 'run')
        except (FileNotFoundError, json.JSONDecodeError):
            return 'run'

    def publish(state, index=None, **extra):
        nonlocal last_report
        data = {'state': state, 'pid': os.getpid(), 'updated_at_unix': time.time(),
                'deadline_unix': cfg['deadline_unix'], 'deadline_local': cfg['deadline_local'],
                'current_block': index, 'concurrency': 1, 'choice_delay_seconds': [5, 15],
                'timer_after_seconds': 3, 'play_seconds': 7200, 'break_seconds': 1800, **extra}
        atomic_json(out / 'status.json', data)
        if time.monotonic() - last_report < 10 and state not in ('complete', 'failed', 'stopped'):
            return
        last_report = time.monotonic()
        policy = ('Frozen Stage 5 Final' if cfg.get('policy_stage') == 5 else
                  'Frozen Stage 4 weights plus versioned mechanics/belief correction')
        lines = ['# Rated ladder evaluation', '', f"**State: {state}** — updated {local_time(time.time())}",
                 f"Hard cutoff: **{cfg['deadline_local']}**. One battle at a time; random 5–15 second choices; timer after three seconds.",
                 f'{policy}. CPU inference with frozen weights.',
                 'Ordinary Showdown ladder cannot exclude bot accounts. Known bot games are marked; other opponents remain unclassified.', '',
                 '| Block | Play window | State | Wins | Losses | Draws | Report |', '| --- | --- | --- | --- | --- | --- | --- |']
        all_games = []
        for i, window in enumerate(plan['windows'], 1):
            block = out / f'block-{i:02d}'
            status = latest_status(block / 'status.json')
            try:
                session = json.loads((block / 'session.json').read_text())
                games = session['games']
            except (OSError, ValueError):
                games = []
            counts = {r: sum(g.get('result') == r for g in games) for r in ['win', 'loss', 'draw']}
            all_games.extend(games)
            lines.append(f"| {i} | {local_time(window['start'])} – {local_time(window['end'])} | {status['state']} | {counts['win']} | {counts['loss']} | {counts['draw']} | [Details](block-{i:02d}/report.md) |")
        lines += ['', '| Opponent class | Wins | Losses | Draws |', '| --- | --- | --- | --- |']
        for label, known in [('Known bot', True), ('Unclassified opponent', False)]:
            subset = [g for g in all_games if bool(g.get('known_bot')) == known]
            counts = [sum(g.get('result') == r for g in subset) for r in ['win', 'loss', 'draw']]
            lines.append(f'| {label} | {counts[0]} | {counts[1]} | {counts[2]} |')
        lines += ['', 'The last ten minutes of each play window are reserved for finishing the active game; no new searches are started then.',
                  'Boundary forfeits, search timeouts and infrastructure interruptions are recorded separately from competitive results.']
        (out / 'report.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')

    try:
        publish('starting')
        for index, window in enumerate(plan['windows'], 1):
            while time.time() < window['start'] or control() == 'pause':
                if control() == 'stop' or time.time() >= cfg['deadline_unix']:
                    publish('stopped')
                    return
                publish('paused' if control() == 'pause' else 'break', index, next_play_unix=window['start'])
                time.sleep(1)
            if control() == 'stop' or time.time() >= cfg['deadline_unix']:
                break
            block = out / f'block-{index:02d}'
            block_cfg = {**cfg, 'run_directory': str(block.relative_to(ROOT)).replace('\\', '/'),
                         'session_kind': 'rated_ladder_block', 'runner_module': 'vgc_pipeline.ladder_v5',
                         'deadline_unix': window['end'], 'deadline_local': local_time(window['end']),
                         'queue_until_unix': max(time.time(), window['end'] - 600)}
            block.mkdir(parents=True, exist_ok=True)
            atomic_json(block / 'config.json', block_cfg)
            with (block / 'output.log').open('a', encoding='utf-8') as output, (block / 'error.log').open('a', encoding='utf-8') as error:
                child = subprocess.Popen([sys.executable, '-m', 'vgc_pipeline.live_window4', '--config',
                                          str((block / 'config.json').relative_to(ROOT))], cwd=ROOT,
                                         stdout=output, stderr=error, creationflags=subprocess.CREATE_NO_WINDOW)
                last_control = None
                while child.poll() is None:
                    action = control()
                    if action != last_control:
                        atomic_json(block / 'control.json', {'action': action})
                        last_control = action
                    block_status = latest_status(block / 'status.json')
                    publish('playing_window', index, runner_status=block_status)
                    time.sleep(1)
                code = child.wait()
                child = None
            state = latest_status(block / 'status.json')['state']
            if state not in ('complete', 'window_complete', 'stopped'):
                publish('failed', index, reason=f'Block runner ended as {state}, supervisor exit {code}; inspect before restarting')
                return
            if control() == 'stop':
                publish('stopped', index)
                return
        publish('complete')
    finally:
        if child and child.poll() is None:
            # Request orderly cancellation/forfeit through the owning live runner.
            atomic_json(block / 'control.json', {'action': 'stop'})
            try:
                child.wait(timeout=15)
            except subprocess.TimeoutExpired:
                import psutil
                parent = psutil.Process(child.pid)
                for process in reversed(parent.children(recursive=True)):
                    try:
                        process.kill()
                    except psutil.NoSuchProcess:
                        pass
                parent.kill()
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000)
        lock.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['run', 'status', 'pause', 'resume', 'stop'], nargs='?', default='status')
    parser.add_argument('--config', default='configs/ladder-20261029.json')
    args = parser.parse_args()
    path = ROOT / args.config
    cfg = json.loads(path.read_text())
    out = ROOT / cfg['run_directory']
    if args.command == 'run':
        run(path)
    elif args.command == 'status':
        data = latest_status(out / 'status.json')
        data['heartbeat_age_seconds'] = round(time.time() - data.get('updated_at_unix', time.time()), 1)
        if data['heartbeat_age_seconds'] > 30 and data['state'] not in ('complete', 'failed', 'stopped', 'not_started'):
            data.update(stored_state=data['state'], state='stale_heartbeat')
        print(json.dumps(data, indent=2))
    else:
        atomic_json(out / 'control.json', {'action': 'run' if args.command == 'resume' else args.command})
        print('Control saved:', args.command)


if __name__ == '__main__':
    main()
