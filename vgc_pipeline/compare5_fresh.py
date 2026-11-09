"""Bounded frozen comparison on a new team pool."""

import argparse
from collections import defaultdict
from itertools import combinations
import json
import math
import os
import random
import statistics
import sys
import traceback

from .compare5 import Comparison, ROOT, StopRequested, digest, fixture_jobs, read_json
from .storage import atomic_json


class FreshComparison(Comparison):
    def __init__(self, config):
        super().__init__(config)
        self.matchups = list(combinations(self.teams, 2))
        random.Random(config['seed']).shuffle(self.matchups)
        self.fixture_limit = len(self.matchups) * config['seeds_per_matchup']
        self.target_reached = False

    def verify_manifest(self):
        cfg = self.config
        checks = dict(cfg['source_sha256'])
        checks[cfg['corpus_path']] = cfg['corpus_sha256']
        checks.update((model['path'], model['sha256']) for model in cfg['models'].values())
        for name, fingerprint in checks.items():
            if digest(ROOT / name) != fingerprint:
                raise RuntimeError('Fingerprint mismatch: ' + name)
        manifest = {
            'config': cfg,
            'frozen_weights': True,
            'optimizer_present': False,
            'design': 'All unordered team matchups. Four simulator seeds per matchup and four balanced legs per checkpoint pair and seed.',
            'analysis': 'Equal weight per matchup and approximate team jackknife intervals. Prespecified target of 55% against Stage 5 Best with a lower bound above 50%.',
        }
        path = self.out / 'manifest.json'
        previous = read_json(path, None)
        if previous is not None and previous != manifest:
            raise RuntimeError('Comparison manifest mismatch')
        atomic_json(path, manifest)

    def wait_if_paused(self):
        if self.ledger.cursor() >= self.fixture_limit:
            self.target_reached = True
            raise StopRequested()
        super().wait_if_paused()

    def run_batch(self, jobs):
        # Keep the parent's job identities and retry logic, with an exhaustive team schedule.
        fixture = jobs[0]['fixture']
        teams = self.matchups[fixture % len(self.matchups)]
        scheduled = {job['job_id']: job for job in fixture_jobs(self.config, teams, fixture)}
        super().run_batch([scheduled[job['job_id']] for job in jobs])

    def status(self, state, reason=None, force=False):
        if state == 'stopped' and self.target_reached:
            state, reason = 'complete', 'Completed the fixed fixture schedule'
        super().status(state, reason, force)

    def report(self, force=False):
        previous = self.last_report
        super().report(force)
        if self.last_report == previous:
            return

        by_pair = defaultdict(lambda: defaultdict(list))
        query = '''SELECT pair, fixture, AVG(score), record FROM games
                   WHERE status='complete' GROUP BY pair, fixture HAVING COUNT(*)=4'''
        for pair, _, score, record in self.ledger.db.execute(query):
            teams = tuple(sorted(json.loads(record)['teams']))
            by_pair[pair][teams].append(score)
        summary = {}
        for pair, matchups in by_pair.items():
            scores = {teams: statistics.mean(results) for teams, results in matchups.items()}
            teams = set().union(*scores)
            mean = statistics.mean(scores.values())
            interval = None
            if len(teams) >= 12 and len(scores) >= 30:
                estimates = [statistics.mean(score for ids, score in scores.items() if team not in ids)
                             for team in sorted(teams)]
                center = statistics.mean(estimates)
                se = math.sqrt((len(teams) - 1) / len(teams) * sum((x - center) ** 2 for x in estimates))
                interval = [max(0, mean - 2.21 * se), min(1, mean + 2.21 * se)]
            summary[pair] = {'unique_matchups': len(scores), 'teams': len(teams), 'score': mean,
                             'approx_team_jackknife_95_interval': interval}

        path = self.out / 'report.json'
        data = json.loads(path.read_text(encoding='utf-8'))
        data.update(matchup_weighted=summary, target_fixtures=self.fixture_limit,
                    target_games=self.fixture_limit * 12)
        atomic_json(path, data)
        lines = ['', f'Fixed schedule: {self.fixture_limit} fixtures, {self.fixture_limit * 12:,} game slots.',
                 '', '| Checkpoint pairing | Distinct team matchups | Equal-matchup score | Approx. team jackknife interval |',
                 '|---|---:|---:|---:|']
        for pair, row in sorted(summary.items()):
            bounds = row['approx_team_jackknife_95_interval']
            interval = f'{bounds[0]:.1%}–{bounds[1]:.1%}' if bounds else 'Pending coverage'
            lines.append(f'| {pair} | {row["unique_matchups"]} | {row["score"]:.1%} | {interval} |')
        with (self.out / 'report.md').open('a', encoding='utf-8') as report:
            report.write('\n'.join(lines) + '\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', required=True)
    args = parser.parse_args()
    config = json.loads((ROOT / args.config).read_text(encoding='utf-8'))
    FreshComparison(config).run()


if __name__ == '__main__':
    code = 0
    try:
        main()
    except BaseException:
        traceback.print_exc()
        code = 1
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(code)
