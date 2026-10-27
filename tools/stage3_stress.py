"""Bounded local tactical-policy simulation stress check; no GPU/login."""
import json
from pathlib import Path
import random
import sys
import time

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from vgc_pipeline.bridge import Bridge

cfg=json.loads((ROOT/'configs/stage3.json').read_text());teams=json.loads((ROOT/'data/curated-stage3/corpus.json').read_text())['train']
rng=random.Random(314159);bridge=Bridge(cfg['node'],ROOT,ROOT/'artifacts/stage3-stress.log',script='tools/stage3_bridge.cjs')
games=[];began=time.monotonic()
try:
    for game in range(64):
        chosen=[rng.choice(teams) for _ in range(2)]
        bridge.send({'type':'start','teams':[t['packed'] for t in chosen],'seed':[rng.randrange(65536) for _ in range(4)]})
        requests=0;switches=0;pivots=0;unavailable=0
        while True:
            msg=bridge.receive()
            if msg['type']=='end':break
            if msg['type']=='choice_unavailable':unavailable+=1;continue
            if msg['type']!='request':raise RuntimeError(str(msg))
            requests+=1
            if requests>600:raise RuntimeError('Tactical stress game exceeded request ceiling: '+str([t['id'] for t in chosen]))
            if msg['phase']=='preview' or (game%4==0 and rng.random()<.2):index=rng.randrange(len(msg['choices']))
            else:
                scores=[d['score'] for d in msg['tactical']];best=max(scores)
                index=rng.choice([i for i,s in enumerate(scores) if abs(s-best)<1e-7])
            if msg['phase']=='move':switches+=int(msg['tactical'][index]['switches']>0);pivots+=int(msg['tactical'][index]['pivots']>0)
            bridge.send({'type':'choose','seat':msg['seat'],'id':msg['id'],'index':index})
        games.append({'teams':[t['id'] for t in chosen],'requests':requests,'hard_switches':switches,'pivots':pivots,'unavailable_choices':unavailable,'winner':msg['winner']})
finally:bridge.close()
report={'games':len(games),'seconds':round(time.monotonic()-began,2),'max_requests':max(g['requests'] for g in games),'hard_switches':sum(g['hard_switches'] for g in games),'pivots':sum(g['pivots'] for g in games),'records':games}
(ROOT/'research/stage3-stress.json').write_text(json.dumps(report,indent=2));print(json.dumps({k:v for k,v in report.items() if k!='records'},indent=2))
