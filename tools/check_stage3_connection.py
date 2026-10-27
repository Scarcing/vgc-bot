"""Read-only local Showdown login/restriction check; never sends search/challenge."""
import json
import os
from pathlib import Path
import sys
import time

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from vgc_pipeline.bridge import Bridge
from vgc_pipeline.credential_store import read
from vgc_pipeline.storage import atomic_json

config=json.loads((ROOT/'configs/stage3.json').read_text())
env={**os.environ,'SHOWDOWN_PASSWORD':read()}
bridge=Bridge(config['node'],ROOT,ROOT/'artifacts/stage3-connection-check.log',script='tools/ladder_stage3.cjs',env=env)
env.pop('SHOWDOWN_PASSWORD',None)
result={'checked_at_unix':time.time(),'searches_sent':0,'challenges_sent':0,'transport':'Local Node direct HTTPS/WebSocket'}
try:
    bridge.send({'type':'connect','username':'babayagarte','mode':'rated-ladder','challengeLimit':3})
    deadline=time.monotonic()+50;logged=False
    while time.monotonic()<deadline:
        msg=bridge.receive(timeout=15)
        if msg['type'] in ['fatal','service_blocked','disconnected']:raise RuntimeError(msg.get('message',msg['type']))
        if msg['type']=='logged_in':logged=True;break
    if not logged:raise RuntimeError('Login not confirmed')
    bridge.send({'type':'query_account'});deadline=time.monotonic()+15
    while time.monotonic()<deadline:
        msg=bridge.receive(timeout=15)
        if msg['type']=='account_state':
            result['server_group']=msg.get('group');result['unrestricted']=msg.get('group') in [' ','+','%','@','*','&','~','#','§','☆','★'];break
    if not result.get('unrestricted'):raise RuntimeError('Unrestricted connection not confirmed')
finally:
    bridge.close();atomic_json(ROOT/'research/stage3-connection-check.json',result)
print(json.dumps(result,indent=2))
