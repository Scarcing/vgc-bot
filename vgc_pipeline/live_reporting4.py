"""Torch-free live reporting and honest recovery of interrupted sessions."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import time

from .storage import atomic_json, latest_status

HK = timezone(timedelta(hours=8))
TERMINAL = {'complete', 'window_complete', 'stopped', 'failed', 'blocked_external',
            'interrupted', 'interrupted_window_expired', 'connection_interrupted', 'network_unavailable'}
FINISHED = {'win', 'loss', 'draw'}


def timestamp(value):
    return datetime.fromtimestamp(value, HK).strftime('%d %B %Y %H:%M:%S GMT+8') if value else 'unavailable'


def observed_status(out, now=None):
    now = time.time() if now is None else now
    result = dict(latest_status(Path(out) / 'status.json'))
    age = max(0, now - result.get('last_runner_heartbeat_unix', result.get('updated_at_unix', now)))
    result['heartbeat_age_seconds'] = round(age, 1)
    if result.get('state') not in TERMINAL | {'not_started'} and age > 30:
        result['stored_state'] = result.get('state')
        result['state'] = 'stale_heartbeat'
        result['reason'] = 'No recent heartbeat; saved playing/waiting state does not confirm a running process'
    return result


def write_report(out, session, status=None, now=None):
    out = Path(out)
    now = time.time() if now is None else now
    status = observed_status(out, now) if status is None else status
    settings = session['settings']
    learning = settings.get('ladder_adaptation')
    stage = ('Stage 5 Ladder Adaptation' if learning else
             'Stage 5 Final' if settings.get('policy_stage') == 5 else 'Stage 4')
    lines = [f'# {stage} live evaluation', '',
             f"**Session state: {status.get('state', 'unknown')}**",
             f"Last trainer heartbeat: {timestamp(status.get('last_runner_heartbeat_unix', status.get('updated_at_unix')))}.",
             f'Report generated: {timestamp(now)}.', '']
    if status.get('reason'):
        lines += [f"Status: {status['reason']}", '']
    if session.get('model_variant'):
        lines += [f"Model variant: {session['model_variant']}.", '']
    if status.get('room'):
        room = status['room']
        lines += [f'[Current / last recorded battle](https://play.pokemonshowdown.com/{room}). '
                  f"Last recorded turn: {status.get('turn', 'unavailable')}.", '']
    multi = bool(session.get('teams'))
    team_note = (f'{stage} policy with three distinct curated teams and full stat-point spreads.' if multi else
                 f'Frozen {stage} policy with the published Riopaser MC463 team and full stat-point spreads.')
    lines += [team_note,
              'One battle at a time. Every preview, move and replacement waits a random 5–15 seconds from the request.',
              f"Timer requested after three seconds unless already on. Authorized cutoff: {settings['deadline_local']}.",
              'Updates run between battles on confirmed completed games.' if learning else
              'No online weight updates or automatic public replay uploads.', '']
    if multi:
        lines += ['| Team | Composition | Source |', '| --- | --- | --- |']
        for team in session['teams']:
            lines.append(f"| {team['id']} — {team['title']} | {team['family'].replace('|', ', ')} | [Paste]({team['paste']}) |")
        lines.append('')
    for mode, title in [('challenge', settings.get('opponent', 'mikumiku37')), ('search', 'Rated ladder')]:
        if mode == 'search' and settings.get('session_kind') == 'challenge_batch':
            continue
        games = [g for g in session['games'] if g['mode'] == mode and g['result'] in FINISHED]
        counts = {r: sum(g['result'] == r for g in games) for r in FINISHED}
        lines += [f"## {title}: {counts['win']} wins, {counts['loss']} losses, {counts['draw']} draws", '',
                  '| Attempt | Team | Opponent | Result | Battle | Turns |', '| --- | --- | --- | --- | --- | --- |']
        for i, g in enumerate(session['games'], 1):
            if g['mode'] != mode:
                continue
            room = g.get('room')
            link = f'[View battle](https://play.pokemonshowdown.com/{room})' if room else '—'
            lines.append(f"| {i} | {g.get('team_id', '—')} | {g.get('opponent', '—')} | {g['result']} | {link} | {g.get('turns', '—')} |")
        lines.append('')
    lines += ['Interrupted/unverified games are excluded from the win/loss record; their server result is unknown.',
              'This small evaluation sample does not establish general multi-team strength.']
    (out / 'report.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')


def finalize_interruption(out, *, verified_process_absent, now=None, exit_code=None, reason=None, stop_control=True):
    """Only an owning supervisor or a verified external process check may finalize a run."""
    if not verified_process_absent:
        raise ValueError('Process absence must be verified before modifying a session')
    out = Path(out)
    now = time.time() if now is None else now
    status = latest_status(out / 'status.json')
    session = json.loads((out / 'session.json').read_text())
    if status.get('state') in TERMINAL:
        write_report(out, session, status, now)
        return status
    audit = out / 'recovery' / datetime.fromtimestamp(now, timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    audit.mkdir(parents=True, exist_ok=True)
    for name in ['status.json', 'status-fallback.json', 'session.json', 'report.md', 'manifest.json']:
        path = out / name
        if path.exists():
            (audit / name).write_bytes(path.read_bytes())
    expired = now >= session['settings']['deadline_unix']
    reason = reason or 'Runner exited without publishing a final status; cause unconfirmed'
    for game in session['games']:
        if game['result'] == 'pending':
            game.update(result='interrupted_unverified', interruption_detected_at=now,
                        last_known_alive_at=status.get('updated_at_unix'), error=reason)
    session.update(interruption_detected_at=now, end_reason=reason)
    if exit_code is not None:
        session['runner_exit_code'] = exit_code
    status.update(state='interrupted_window_expired' if expired else 'interrupted', reason=reason,
                  last_runner_heartbeat_unix=status.get('updated_at_unix'), updated_at_unix=now,
                  last_runner_pid=status.get('pid'), pid=None, action='stop',
                  recovery_audit_directory=str(audit), verified_runner_absent=True)
    atomic_json(out / 'session.json', session)
    atomic_json(out / 'status.json', status)
    if stop_control:
        atomic_json(out / 'control.json', {'action': 'stop', 'reason': reason})
    write_report(out, session, status, now)
    return status
