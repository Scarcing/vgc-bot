"""Frozen Stage 5 Final CPU inference for incoming Showdown challenges."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

import torch
from .model5 import Policy5

ROOT = Path(__file__).resolve().parents[1]
ENCODING = 'cts-v5-corrected-typed168-beliefs72-move64-preview-outcomes-v1'


def main():
    os.chdir(ROOT)
    manifest = json.loads(Path(os.environ.get('TINKATOOL_BUNDLE', 'artifacts/serving-stage5/manifest.json')).read_text())
    for name, sha in manifest['sha256'].items():
        if hashlib.sha256(Path(name).read_bytes()).hexdigest() != sha:
            raise RuntimeError('Serving bundle integrity failure: ' + name)
    saved = torch.load(manifest['weights'], map_location='cpu', weights_only=True)
    if saved['encoding'] != ENCODING:
        raise ValueError('Stage 5 encoding mismatch')
    torch.set_num_threads(2)
    torch.set_num_interop_threads(1)
    model = Policy5(saved['model_config']).eval()
    model.load_state_dict(saved['policy'])
    model.requires_grad_(False)
    del saved
    hidden = {}
    child = subprocess.Popen([os.environ.get('NODE', 'node'), '--max-old-space-size=512', 'tools/serve_stage5.cjs'],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding='utf-8', bufsize=1)
    try:
        for line in child.stdout:
            msg = json.loads(line)
            kind = msg['type']
            if kind == 'request':
                room = msg['room']
                obs = torch.tensor([msg['observation']], dtype=torch.float32)
                actions = torch.tensor([msg['actions']], dtype=torch.float32)
                classes = torch.tensor([msg['action_classes']], dtype=torch.int64)
                if obs.shape != (1, 3241) or actions.shape[-1] != 532 or not torch.isfinite(obs).all() or not torch.isfinite(actions).all():
                    raise ValueError('Invalid Stage 5 features')
                mask = torch.ones(classes.shape, dtype=torch.bool)
                with torch.inference_mode():
                    dist, _, state = model.forward_batch(obs, actions, hidden.get(room, torch.zeros(1, model.hidden)), mask, classes)
                    index = int(dist.sample().item())
                hidden[room] = state
                child.stdin.write(json.dumps({'room': room, 'id': msg['id'], 'index': index}) + '\n')
                child.stdin.flush()
            elif kind == 'end':
                hidden.pop(msg['room'], None)
                print(json.dumps(msg), flush=True)
            elif kind in ('fatal', 'battle_error'):
                raise RuntimeError(msg.get('message', kind))
            else:
                print(json.dumps(msg), flush=True)
        raise RuntimeError('Showdown transport exited')
    finally:
        child.terminate()
        try:
            child.wait(timeout=5)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()


if __name__ == '__main__':
    main()
