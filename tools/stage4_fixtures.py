import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from vgc_pipeline.bridge import Bridge
config=json.loads((ROOT/'configs/stage4.json').read_text());teams=json.loads((ROOT/'data/curated-stage3/corpus.json').read_text())['train']
bridge=Bridge(config['node'],ROOT,ROOT/'artifacts/stage4-fixtures.log',script='tools/stage4_bridge.cjs');fixtures={}
try:
    for game in range(4):
        bridge.send({'type':'start','teams':[teams[game]['packed'],teams[game+4]['packed']],'seed':[42,game+1,19,23],'audit':True})
        requests=0
        while True:
            msg=bridge.receive()
            if msg['type']=='end':break
            if msg['type']=='choice_unavailable':continue
            if msg['type']!='request':raise RuntimeError(str(msg))
            requests+=1
            if requests>600:raise RuntimeError('Fixture game too long')
            fixtures.setdefault(msg['phase'],msg)
            scores=[x['heuristic'] for x in msg['baseline']]
            index=max(range(len(scores)),key=lambda i:scores[i]) if msg['phase']=='move' else 0
            bridge.send({'type':'choose','seat':msg['seat'],'id':msg['id'],'index':index})
        if set(fixtures)=={'preview','move','switch'}:break
finally:bridge.close()
if set(fixtures)!={'preview','move','switch'}:raise RuntimeError('Missing stage-three fixture')
(ROOT/'research/stage4-fixtures.json').write_text(json.dumps(fixtures),encoding='utf-8')
print('Stage-four local player fixtures collected')
