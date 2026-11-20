"""Update a separate Stage 5 policy from confirmed rated ladder trajectories."""

import copy
import gzip
import json
import math
import random
import re

from .storage import atomic_json, replace_with_retry


class LadderAdaptation:
    batch_games = 8
    heads = ('score.', 'preview_score.', 'class_score.', 'value.')

    def __init__(self, torch, model, settings, root, out, encoding, config):
        self.torch, self.model = torch, model
        self.reference = copy.deepcopy(model).eval().requires_grad_(False)
        self.parameters = [parameter for name, parameter in model.named_parameters() if name.startswith(self.heads)]
        self.optimizer = torch.optim.AdamW(self.parameters, lr=1e-5, weight_decay=0)
        self.settings, self.root = settings, root
        self.run = out.parent
        self.path = self.run / 'ladder-adapted.pt'
        self.encoding = encoding
        self.config = config
        self.anchor = settings['checkpoint_sha256']
        self.seen, self.skipped, self.updates, self.decisions = set(), {}, 0, 0
        if self.path.exists():
            saved = torch.load(self.path, map_location='cpu', weights_only=False)
            if (saved['base_sha256'], saved['encoding']) != (self.anchor, self.encoding):
                raise ValueError('Ladder checkpoint does not match Stage 5 Final')
            model.load_state_dict(saved['policy'])
            self.optimizer.load_state_dict(saved['optimizer'])
            self.seen.update(saved['games'])
            self.skipped.update(saved['skipped'])
            self.updates, self.decisions = saved['updates'], saved['ladder_decisions']

    def progress(self):
        return {'updates': self.updates, 'trained_games': len(self.seen), 'skipped_games': len(self.skipped),
                'trained_decisions': self.decisions, 'checkpoint': str(self.path)}

    def save(self):
        tmp = self.path.with_suffix('.pt.tmp')
        self.torch.save({'policy': self.model.state_dict(), 'optimizer': self.optimizer.state_dict(),
                         'config': self.config, 'encoding': self.encoding, 'base_sha256': self.anchor,
                         'games': sorted(self.seen), 'skipped': self.skipped, 'updates': self.updates,
                         'ladder_decisions': self.decisions}, tmp)
        replace_with_retry(tmp, self.path)
        atomic_json(self.run / 'learning.json', self.progress())

    def batches(self, check, flush=False):
        history = self.root / self.settings['ladder_adaptation']['history_directory']
        paths = [*sorted(history.glob('block-*/session.json')), *sorted(self.run.glob('block-*/session.json'))]
        batch = []
        for path in paths:
            check()
            session = json.loads(path.read_text(encoding='utf-8'))
            if session['settings'].get('checkpoint_sha256') != self.anchor or session['settings'].get('policy_stage') != 5:
                continue
            candidates = [game for game in session['games'] if game['mode'] == 'search' and
                          game['result'] in ('win', 'loss', 'draw') and game.get('room') not in self.seen | self.skipped.keys()]
            if not candidates:
                continue
            sent = {}
            timing = path.parent / 'timing.jsonl'
            if timing.is_file():
                with timing.open(encoding='utf-8') as stream:
                    for line in stream:
                        try:
                            event = json.loads(line)
                        except ValueError:
                            continue  # A process exit can truncate the last line.
                        if event.get('type') == 'choice_sent':
                            sent.setdefault(event['room'], {})[event['id']] = event['choice']
            for game in candidates:
                check()
                room = game.get('room')
                if not isinstance(room, str) or not re.fullmatch(r'battle-[a-z0-9-]+', room):
                    continue
                if room in self.seen or room in self.skipped or any(key == room for key, _ in batch):
                    continue
                try:
                    steps = self.trajectory(path.parent, game, sent.get(room, {}))
                except (OSError, ValueError, KeyError, TypeError, IndexError, EOFError) as error:
                    self.skipped[room] = str(error)
                    continue
                batch.append((room, steps))
                if len(batch) == self.batch_games:
                    yield batch
                    batch = []
        if batch and flush:
            yield batch

    def trajectory(self, folder, game, sent):
        from .model3 import gae_trajectory

        if game.get('unavailable_choices') or game.get('requests', 0) < 2:
            raise ValueError('Requires a complete trajectory without rejected orders')
        steps = []
        with gzip.open(folder / (game['room'] + '-trajectories.jsonl.gz'), 'rt', encoding='utf-8') as stream:
            for line in stream:
                row = json.loads(line)
                request = row['request']
                index = row['selected_index']
                probability = row['behavior_probabilities'][index]
                if (row['checkpoint_sha256'] != self.anchor or request['room'] != game['room'] or
                        not 0 <= index < len(request['choices']) or sent.get(request['id']) != request['choices'][index] or
                        not 0 < probability <= 1 or not math.isfinite(row['value'])):
                    raise ValueError('Trajectory does not match the confirmed submitted orders')
                steps.append({**{key: request[key] for key in ('observation', 'actions', 'action_classes', 'turn')},
                              'id': request['id'], 'phase': request['phase'], 'potential': 0.,
                              'index': index, 'logp': math.log(probability), 'value': row['value'],
                              'hidden': row['previous_hidden']})
        ids = [step['id'] for step in steps]
        if (len(steps) != game['requests'] or sorted(set(ids)) != ids or set(ids) != sent.keys() or
                steps[0]['phase'] != 'preview'):
            raise ValueError('Incomplete ladder trajectory')
        reward = {'win': 1., 'loss': -1., 'draw': 0.}[game['result']]
        gae_trajectory(steps, reward, .997, .95, 0.)
        return steps

    def fit(self, batch, check):
        from .stage4 import packed3

        t = self.torch
        steps = [step for _, trajectory in batch for step in trajectory]
        random.Random(self.settings['seed'] + self.updates).shuffle(steps)
        # The observation and recurrent layers stay frozen so logged hidden states remain valid.
        for parameter in self.parameters:
            parameter.requires_grad_(True)
        try:
            for offset in range(0, len(steps), 8):
                check()
                group = steps[offset:offset + 8]
                obs, actions, mask, classes = packed3(t, group, 'cpu')
                hidden = t.tensor([step['hidden'] for step in group], dtype=t.float32)
                choices = t.tensor([step['index'] for step in group])
                old_logp = t.tensor([step['logp'] for step in group])
                advantages = t.tensor([step['advantage'] for step in group]).clamp(-2., 2.)
                returns = t.tensor([step['return'] for step in group])
                dist, value, _ = self.model.forward_batch(obs, actions, hidden, mask, classes)
                with t.no_grad():
                    reference, _, _ = self.reference.forward_batch(obs, actions, hidden, mask, classes)
                ratio = (dist.log_prob(choices) - old_logp).clamp(-10, 10).exp()
                objective = t.minimum(ratio * advantages, ratio.clamp(.9, 1.1) * advantages)
                # Replace padded logits before subtraction to avoid (-inf) - (-inf).
                log_ratio = reference.logits.masked_fill(~mask, 0) - dist.logits.masked_fill(~mask, 0)
                kl = (reference.probs * log_ratio).sum(dim=1).mean()
                loss = -objective.mean() + .25 * (value - returns).square().mean() + .5 * kl
                if not t.isfinite(loss):
                    raise ValueError('Nonfinite ladder update')
                self.optimizer.zero_grad(set_to_none=True)
                loss.backward()
                t.nn.utils.clip_grad_norm_(self.parameters, .5, error_if_nonfinite=True)
                self.optimizer.step()
        finally:
            self.model.requires_grad_(False)
            self.optimizer.zero_grad(set_to_none=True)
        self.seen.update(room for room, _ in batch)
        self.updates += 1
        self.decisions += len(steps)
        self.save()
