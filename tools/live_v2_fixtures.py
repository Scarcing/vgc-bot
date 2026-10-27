"""Collect local seat-only fixtures for live/offline encoder parity checks."""
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from vgc_pipeline.bridge import Bridge

cfg=json.loads((ROOT/'configs/stage2.json').read_text())
teams=json.loads((ROOT/'data/curated/corpus.json').read_text())['validation']
bridge=Bridge(cfg['node'],ROOT,ROOT/'artifacts/live-v2-fixtures.log')
fixtures={}
try:
    for game in range(4):
        bridge.send({'type':'start','teams':[teams[game]['packed'],teams[game+4]['packed']],
            'seed':[42,game+1,19,23],'encoding':'structured-v2','audit':True,'baselines':True})
        while True:
            msg=bridge.receive()
            if msg['type']=='end':break
            if msg['type']=='choice_unavailable':continue
            if msg['type']!='request':raise RuntimeError(str(msg))
            fixtures.setdefault(msg['phase'],msg)
            scores=[x['heuristic'] for x in msg['baseline']]
            index=max(range(len(scores)),key=lambda i:scores[i]) if msg['phase']=='move' else 0
            bridge.send({'type':'choose','seat':msg['seat'],'id':msg['id'],'index':index})
        if all(k in fixtures for k in ('preview','move','switch')):break
finally:bridge.close()
if set(fixtures)!={'preview','move','switch'}:raise RuntimeError('Missing a required live parity fixture')
(ROOT/'research/live-v2-fixtures.json').write_text(json.dumps(fixtures),encoding='utf-8')
print('Collected preview, move and forced-switch fixtures from actual local player streams')
