"""Play a complete loopback battle with the exported serving weights."""
import json
import os
from pathlib import Path
import subprocess
import sys
import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from vgc_pipeline.model5 import Policy5

torch.set_num_threads(2)
saved = torch.load('artifacts/serving-stage5/weights.pt', map_location='cpu', weights_only=True)
model = Policy5(saved['model_config']).eval()
model.load_state_dict(saved['policy'])
teams = json.loads(Path('artifacts/serving-stage5/teams.json').read_text())
child = subprocess.Popen([os.environ.get('NODE', 'node'), 'tools/stage5_bridge.cjs'], stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, text=True, encoding='utf-8')
send = lambda msg: (child.stdin.write(json.dumps(msg) + '\n'), child.stdin.flush())
hidden = {}
count = 0
try:
    for line in child.stdout:
        msg = json.loads(line)
        if msg['type'] == 'ready':
            send({'type': 'start', 'teams': [t['packed'] for t in teams[:2]], 'seed': [20, 26, 11, 20], 'audit': True, 'baseline_seats': []})
        elif msg['type'] == 'request':
            count += 1
            if count > 600:
                raise RuntimeError('Smoke battle exceeded request budget')
            seat = msg['seat']
            with torch.inference_mode():
                obs = torch.tensor([msg['observation']], dtype=torch.float32)
                actions = torch.tensor([msg['actions']], dtype=torch.float32)
                classes = torch.tensor([msg['action_classes']], dtype=torch.int64)
                dist, _, state = model.forward_batch(obs, actions, hidden.get(seat, torch.zeros(1, model.hidden)), torch.ones(classes.shape, dtype=torch.bool), classes)
                assert torch.isfinite(dist.probs).all()
                index = int(dist.sample().item())
            hidden[seat] = state
            send({'type': 'choose', 'seat': seat, 'id': msg['id'], 'index': index})
        elif msg['type'] == 'end':
            print('Frozen serving weights completed local battle:', count, 'decisions')
            break
        elif msg['type'] == 'fatal':
            raise RuntimeError(msg)
    else:
        raise RuntimeError('Simulator exited before battle completed')
finally:
    child.terminate()
    child.wait(timeout=5)
