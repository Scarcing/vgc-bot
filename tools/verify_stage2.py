"""Run local checks, preserving their result across the installed CUDA exit bug."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
temp=ROOT/'artifacts/test-temp'
temp.mkdir(parents=True,exist_ok=True)
os.environ['TEMP']=os.environ['TMP']=str(temp)
began=time.time()
suite=unittest.defaultTestLoader.discover(str(ROOT/'tests'),'test_*.py')
result=unittest.TextTestRunner(verbosity=1).run(suite)
config=json.loads((ROOT/'configs/stage2.json').read_text())
node_results={}
for script in ['tests/test_bridge.cjs','tests/test_live_bridge.cjs','tests/test_features_v2.cjs']:
    process=subprocess.run([config['node'],script],cwd=ROOT,capture_output=True,text=True)
    node_results[script]={'exit_code':process.returncode,'stdout':process.stdout.strip(),'stderr':process.stderr.strip()}
    print(process.stdout.strip(),flush=True)
success=result.wasSuccessful() and all(v['exit_code']==0 for v in node_results.values())
report={'checked_at_unix':time.time(),'seconds':round(time.time()-began,2),'python_tests':result.testsRun,
    'failures':len(result.failures),'errors':len(result.errors),'node_tests':node_results,'success':success,
    'cuda_exit_workaround':'Explicit OS exit after test output/report flush, matching stage2 runner'}
(ROOT/'research/stage2-checks.json').write_text(json.dumps(report,indent=2))
sys.stdout.flush();sys.stderr.flush()
os._exit(0 if success else 1)
