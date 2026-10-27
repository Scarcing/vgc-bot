"""Local regression suite; no external games or credentials are used."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import unittest

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
temporary=ROOT/'artifacts/test-temp';temporary.mkdir(parents=True,exist_ok=True)
os.environ['TEMP']=os.environ['TMP']=str(temporary)
began=time.time();suite=unittest.defaultTestLoader.discover(str(ROOT/'tests'),'test_*.py');result=unittest.TextTestRunner(verbosity=1).run(suite)
config=json.loads((ROOT/'configs/stage4.json').read_text());node={}
for script in ['tests/test_bridge.cjs','tests/test_live_bridge.cjs','tests/test_features_v2.cjs','tests/test_live_v2.cjs','tests/test_tactics_v3.cjs','tests/test_ladder_stage3.cjs','tests/test_preview_v4.cjs','tests/test_features_v4.cjs','tests/test_search_v4.cjs','tests/test_challenge_stage3.cjs']:
    process=subprocess.run([config['node'],script],cwd=ROOT,capture_output=True,text=True)
    node[script]={'exit_code':process.returncode,'stdout':process.stdout.strip(),'stderr':process.stderr.strip()}
    print(process.stdout.strip(),flush=True)
    if process.returncode:print(process.stderr[:3000],file=sys.stderr)
success=result.wasSuccessful() and all(v['exit_code']==0 for v in node.values())
report={'checked_at_unix':time.time(),'seconds':round(time.time()-began,2),'python_tests':result.testsRun,
    'failures':len(result.failures),'errors':len(result.errors),'node_tests':node,'success':success}
(ROOT/'research/stage4-checks.json').write_text(json.dumps(report,indent=2));sys.stdout.flush();sys.stderr.flush();os._exit(0 if success else 1)
