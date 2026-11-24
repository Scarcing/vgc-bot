"""Private policy worker. Bot play and opt-in player advice have separate memory."""
import hashlib
import json
from pathlib import Path
import sys
import torch
from .model5 import Policy5


class BattlePolicies:
    """One frozen model, with independently owned recurrent state for each match."""

    def __init__(self, model):
        self.model = model
        self.hidden = {}
        self.advice_hidden = {}
        self.peer_advice_hidden = {}

    def handle(self, msg):
        battle = msg['battle']
        if not isinstance(battle, str) or not 1 <= len(battle) <= 64:
            raise ValueError('Invalid battle identifier')
        if msg.get('type') == 'start':
            if battle in self.hidden or len(self.hidden) >= 4:
                raise ValueError('Battle capacity exceeded or duplicate battle')
            self.hidden[battle] = torch.zeros(1, self.model.hidden)
            return None
        if msg.get('type') == 'release':
            self.hidden.pop(battle, None)
            self.advice_hidden.pop(battle, None)
            self.peer_advice_hidden.pop(battle, None)
            return None
        if battle not in self.hidden:
            raise ValueError('Unknown battle')
        advice = msg.get('type') == 'advice'
        memory = (self.peer_advice_hidden if msg.get('seat') == 'p2' else self.advice_hidden) if advice else self.hidden
        if advice and (battle not in memory or msg.get('reset')):
            memory[battle] = torch.zeros(1, self.model.hidden)
        obs = torch.tensor([msg['observation']], dtype=torch.float32)
        actions = torch.tensor([msg['actions']], dtype=torch.float32)
        classes = torch.tensor([msg['action_classes']], dtype=torch.int64)
        if obs.shape != (1, 3241) or actions.shape[-1] != 532 or not torch.isfinite(obs).all() or not torch.isfinite(actions).all():
            raise ValueError('Invalid features')
        with torch.inference_mode():
            dist, _, hidden = self.model.forward_batch(obs, actions, memory[battle], torch.ones(classes.shape, dtype=torch.bool), classes)
            memory[battle] = hidden
            # Advice must not consume RNG or change the playing bot's memory.
            if not advice:
                index = int(dist.sample().item())
        if advice:
            return {'type': 'advice', 'battle': battle, 'id': msg['id'],
                    'seat': msg.get('seat', 'p1'),
                    'probabilities': dist.probs[0].tolist()}
        return {'type': 'choice', 'battle': battle, 'id': msg['id'], 'index': index,
                'probabilities': dist.probs[0].tolist()}


def main():
    manifest = json.loads(Path('artifacts/serving-stage5/manifest.json').read_text())
    for name, sha in manifest['sha256'].items():
        if hashlib.sha256(Path(name).read_bytes()).hexdigest() != sha:
            raise RuntimeError('Serving bundle integrity failure: ' + name)
    saved = torch.load(manifest['weights'], map_location='cpu', weights_only=True)
    if saved['encoding'] != 'cts-v5-corrected-typed168-beliefs72-move64-preview-outcomes-v1':
        raise ValueError('Wrong policy encoding')
    torch.set_num_threads(1)
    torch.set_num_interop_threads(1)
    model = Policy5(saved['model_config']).eval()
    model.load_state_dict(saved['policy'])
    model.requires_grad_(False)
    policies = BattlePolicies(model)
    print(json.dumps({'type': 'ready'}), flush=True)
    for line in sys.stdin:
        msg = json.loads(line)
        reply = policies.handle(msg)
        if reply is not None:
            print(json.dumps(reply), flush=True)


if __name__ == '__main__':
    main()
