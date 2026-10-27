"""Bounded offline policy/value search over public-information sampled first-turn worlds."""
import argparse
import hashlib
import json
from pathlib import Path
import time

import numpy as np
import torch
from .bridge import Bridge
from .model4 import Policy4
from .stage4 import packed3
from .simultaneous_game import solve
from .storage import atomic_json

ROOT=Path(__file__).resolve().parents[1]


def candidates(message, probabilities, count=6):
    """Keep defensive alternatives available even if their policy mass collapsed."""
    choices=message['choices'];chosen=[]
    # Protect action names are numeric; inspect the player's active request when available.
    request=message.get('evidence',{}).get('request')
    def protects(choice):
        if not request:return False
        for slot,part in enumerate(choice.split(', ')):
            fields=part.split(' ')
            if fields[0]=='move':
                move=request.get('active',[{}]*2)[slot].get('moves',[])[int(fields[1])-1]
                if move.get('id','').lower() in ('protect','detect','spikyshield','banefulbunker','silktrap','burningbulwark'):return True
        return False
    categories=[lambda c:c.count('switch ')==1,protects,lambda c:c.count('switch ')==2]
    ranked=sorted(range(len(choices)),key=lambda i:float(probabilities[i]),reverse=True)
    for predicate in categories:
        possible=[i for i in ranked if predicate(choices[i])]
        if possible and possible[0] not in chosen:chosen.append(possible[0])
    for i in ranked:
        if i not in chosen:chosen.append(i)
        if len(chosen)>=count:break
    return chosen[:count]


def run(checkpoint,fixture,out,worlds=4,seed_count=4,width=6):
    if not 1<=worlds<=16 or not 1<=seed_count<=16 or not 3<=width<=8:raise ValueError('Offline budget exceeded')
    torch.set_num_threads(2)
    before=hashlib.sha256(checkpoint.read_bytes()).hexdigest()
    saved=torch.load(checkpoint,map_location='cpu',weights_only=False)
    cfg=saved['config'];model=Policy4(cfg['model']).eval();model.load_state_dict(saved['policy'])
    data=json.loads(fixture.read_text());message=data['move'];own=json.loads((ROOT/'data/curated/benchmark-team.json').read_text())
    if message['observation'].__len__()!=3073:raise ValueError('Stage-four fixture required')
    started=time.monotonic();rng=np.random.default_rng(20261020)
    bridge=Bridge(cfg['node'],ROOT,out.with_suffix('.simulator.log'),script='tools/search_v4.cjs')
    def policy(msg):
        with torch.inference_mode():
            obs,actions,mask,classes=packed3(torch,[msg],'cpu')
            dist,_,hidden=model.forward_batch(obs,actions,torch.zeros(1,model.hidden),mask,classes)
        return dist.probs[0],hidden
    try:
        bridge.send({'type':'initialize','own_packed':own['packed'],'evidence':message['evidence'],'worlds':worlds,'seed':20261020})
        sampled=bridge.receive()['worlds'];probabilities,hidden=policy(message)
        rows=candidates(message,probabilities,width);orders=[message['choices'][i] for i in rows]
        strategies=[];summaries=[]
        for world in sampled:
            if time.monotonic()-started>120:raise TimeoutError('Bounded offline search deadline')
            foe=world['opponent'];foe_prob,_=policy(foe);columns=candidates(foe,foe_prob,width)
            bridge.send({'type':'cells','world':world['world'],'own_actions':orders,'foe_actions':[foe['choices'][i] for i in columns],
                'seeds':rng.integers(0,65536,size=(seed_count,4)).tolist()})
            cells=bridge.receive()['cells'];matrix=np.zeros((len(rows),len(columns)));counts=np.zeros_like(matrix)
            nonterminal=[c for c in cells if c['terminal'] is None]
            values={}
            # Bound host activation memory as well as the number of simulated cells.
            for offset in range(0,len(nonterminal),32):
                batch=nonterminal[offset:offset+32]
                with torch.inference_mode():
                    obs=torch.tensor([c['successor']['observation'] for c in batch],dtype=torch.float32)
                    actions=torch.zeros(len(batch),1,468);mask=torch.ones(len(batch),1,dtype=torch.bool);classes=torch.zeros(len(batch),1,dtype=torch.long)
                    _,value,_=model.forward_batch(obs,actions,hidden.expand(len(batch),-1),mask,classes)
                for cell,value in zip(batch,value.tolist()):values[id(cell)]=float(np.clip(value,-1,1))
            for cell in cells:
                value=cell['terminal'] if cell['terminal'] is not None else values[id(cell)]
                matrix[cell['row'],cell['col']]+=value;counts[cell['row'],cell['col']]+=1
            matrix/=counts
            result=solve(matrix,iterations=4000);strategies.append(result['row_strategy'])
            summaries.append({'world':world['world'],'opponent_orders':[foe['choices'][i] for i in columns],
                              'payoffs':matrix.tolist(),**result})
        strategy=np.mean(strategies,axis=0)
        report={'checkpoint':str(checkpoint),'checkpoint_sha256':before,'checkpoint_decisions':saved['decisions'],
            'scope':'Offline first-turn search; not connected to the live client or PPO collection',
            'limitations':['Policy/value quality is unvalidated.','Fresh turn-one roots only; unsupported states fail closed.',
                'Averaging strategies across determinizations is approximate imperfect-information search, not a Nash solution of the full battle.',
                'Enemy sets/reserves are sampled from training-corpus species priors, not inferred with a calibrated posterior.'],
            'worlds':worlds,'chance_samples_per_cell':seed_count,'seconds':round(time.monotonic()-started,3),
            'candidates':[{'order':order,'policy_probability':float(probabilities[index]),'search_probability':float(p)} for index,order,p in zip(rows,orders,strategy)],
            'matrices':summaries,'weights_unchanged':hashlib.sha256(checkpoint.read_bytes()).hexdigest()==before}
        assert report['weights_unchanged'];atomic_json(out,report);return report
    finally:bridge.close()


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--checkpoint',type=Path,required=True);p.add_argument('--fixture',type=Path,default=ROOT/'research/stage4-feedback-fixtures.json');p.add_argument('--out',type=Path,default=ROOT/'research/stage4-search.json');p.add_argument('--worlds',type=int,default=4);p.add_argument('--seeds',type=int,default=4);p.add_argument('--width',type=int,default=6);a=p.parse_args()
    result=run(a.checkpoint,a.fixture,a.out,a.worlds,a.seeds,a.width)
    print(json.dumps({k:result[k] for k in ('scope','worlds','chance_samples_per_cell','seconds','candidates','weights_unchanged')},indent=2))
