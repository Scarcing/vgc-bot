"""Bounded CPU-only diagnosis; two preview requests and a turn-one state, no training/network."""
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import torch
from vgc_pipeline.bridge import Bridge
from vgc_pipeline.model3 import Policy3
from vgc_pipeline.stage3 import packed3
from vgc_pipeline.storage import atomic_json


def main():
    torch.set_num_threads(2)
    cfg = json.loads((ROOT / 'configs/stage3.json').read_text())
    run = ROOT / 'artifacts/stage3'
    own = json.loads((ROOT / 'data/curated/benchmark-team.json').read_text())
    corpus = json.loads((run / 'corpus.json').read_text())
    pool = corpus['train'] + corpus['validation'] + corpus['test']
    foe_species = {'Charizard', 'Venusaur', 'Aegislash', 'Incineroar', 'Sylveon', 'Garchomp'}
    foe = max(pool, key=lambda t: len(set(t['species']) & foe_species))
    bridge = Bridge(cfg['node'], ROOT, ROOT / 'research/stage3-feedback-simulator.log', script='tools/stage3_bridge.cjs')
    messages = {}
    try:
        bridge.send({'type': 'start', 'teams': [own['packed'], foe['packed']], 'seed': [31, 41, 59, 26], 'audit': True})
        for _ in range(6):
            msg = bridge.receive()
            assert msg['type'] == 'request', msg.get('type')
            if msg['phase'] == 'preview':
                if msg['seat'] == 'p1':
                    messages['preview'] = msg
                    choice = 'team 1356'
                else:
                    request = msg['evidence']['request']
                    names = [p['details'].split(',')[0] for p in request['side']['pokemon']]
                    lead = [names.index('Garchomp') + 1, names.index('Venusaur') + 1]
                    back = sorted(i for i in range(1, 7) if i not in lead)[:2]
                    choice = 'team ' + ''.join(map(str, lead + back))
                bridge.send({'type': 'choose', 'seat': msg['seat'], 'id': msg['id'], 'index': msg['choices'].index(choice)})
            elif msg['seat'] == 'p1':
                messages['move'] = msg
                break
            # Hold the opponent's turn-one request without providing any order.
        assert set(messages) == {'preview', 'move'}
    finally:
        bridge.close()
    atomic_json(ROOT / 'research/stage3-feedback-fixtures.json', messages)
    results = []
    latest = json.loads((run / 'latest.json').read_text())['path']
    for filename in ('champion.pt', latest):
        path = run / filename
        before = hashlib.sha256(path.read_bytes()).hexdigest()
        saved = torch.load(path, map_location='cpu', weights_only=False)
        model = Policy3(saved['config']['model']).eval()
        model.load_state_dict(saved['policy'])
        hidden = torch.zeros(1, model.hidden)
        record = {'checkpoint': filename, 'decisions': saved['decisions'], 'parameters': sum(p.numel() for p in model.parameters()), 'phases': {}}
        for phase, msg in messages.items():
            with torch.inference_mode():
                obs, actions, mask, classes = packed3(torch, [msg], 'cpu')
                dist, value, hidden = model.forward_batch(obs, actions, hidden, mask, classes)
                probs = dist.probs[0]
                indices = probs.topk(min(5, len(msg['choices']))).indices.tolist()
                switches = sum(float(probs[i]) for i, c in enumerate(msg['choices']) if phase == 'move' and 'switch ' in c)
                record['phases'][phase] = {'choices': len(msg['choices']), 'voluntary_switch_probability': switches if phase == 'move' else None,
                    'top_choices': [{'order': msg['choices'][i], 'probability': float(probs[i])} for i in indices]}
        assert hashlib.sha256(path.read_bytes()).hexdigest() == before
        record['checkpoint_unchanged'] = True
        results.append(record)
    atomic_json(ROOT / 'research/stage3-feedback-audit.json', {
        'scope': 'Offline CPU inference, no optimizer and no external battles',
        'limitation': 'Reconstructed matchup using public corpus MC451 (five of six species match game 2); not the hidden actual opponent set or an exact replay',
        'own_team': own['id'], 'opponent_fixture': foe['id'], 'models': results})
    print(json.dumps(results, indent=2))


if __name__ == '__main__':
    main()
