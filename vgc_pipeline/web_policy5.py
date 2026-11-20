"""Private stdin/stdout inference worker. Never receives the human's private view."""
import hashlib
import json
from pathlib import Path
import sys
import torch
from .model5 import Policy5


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
    hidden = torch.zeros(1, model.hidden)
    print(json.dumps({'type': 'ready'}), flush=True)
    for line in sys.stdin:
        msg = json.loads(line)
        if msg.get('type') == 'reset':
            hidden = torch.zeros(1, model.hidden)
            continue
        obs = torch.tensor([msg['observation']], dtype=torch.float32)
        actions = torch.tensor([msg['actions']], dtype=torch.float32)
        classes = torch.tensor([msg['action_classes']], dtype=torch.int64)
        if obs.shape != (1, 3241) or actions.shape[-1] != 532 or not torch.isfinite(obs).all() or not torch.isfinite(actions).all():
            raise ValueError('Invalid features')
        with torch.inference_mode():
            dist, _, hidden = model.forward_batch(obs, actions, hidden, torch.ones(classes.shape, dtype=torch.bool), classes)
            index = int(dist.sample().item())
        print(json.dumps({'type': 'choice', 'id': msg['id'], 'index': index}), flush=True)


if __name__ == '__main__':
    main()
