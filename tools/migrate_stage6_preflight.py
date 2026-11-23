"""Record preflight fixes explicitly, retaining the successful pilot optimizer state."""
import hashlib
import json
from pathlib import Path
import sys
import time
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from vgc_pipeline.storage import atomic_json

def main():
    out=ROOT/'artifacts/stage6-20261120'
    supervisor=json.loads((out/'supervisor.json').read_text())
    if supervisor['state']!='stopped':raise RuntimeError('Stop the supervisor before the preflight migration')
    before=json.loads((out/'implementation.json').read_text());after=json.loads(json.dumps(before))
    allowed={'vgc_pipeline/stage6.py','vgc_pipeline/stage6_supervisor.py','tools/stage6_bridge.cjs'}
    changed=[]
    for name,old in before['source_sha256'].items():
        new=hashlib.sha256((ROOT/name).read_bytes()).hexdigest()
        if new!=old:
            if name not in allowed:raise RuntimeError(f'Unexpected source change: {name}')
            after['source_sha256'][name]=new;changed.append(name)
    if not changed:raise RuntimeError('No preflight changes to migrate')
    suffix='' if not (out/'implementation-preflight.json').exists() else '-'+str(int(time.time()))
    atomic_json(out/f'implementation-preflight{suffix}.json',before)
    atomic_json(out/f'preflight-migration{suffix}.json',{'at_unix':time.time(),'changed':changed,
        'reason':'Standalone dependency/control handling and Windows venv descendant heartbeat ownership; preserve optimizer state and public speed evidence',
        'checkpoint_preserved':json.loads((out/'latest.json').read_text()),
        'encoding_and_tensor_shapes_changed':False,'optimizer_state_retained':True})
    atomic_json(out/'implementation.json',after)
    print(json.dumps({'migration':changed,'checkpoint_preserved':True}))

if __name__=='__main__':main()
