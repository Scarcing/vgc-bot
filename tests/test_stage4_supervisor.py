import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from vgc_pipeline import stage4_supervisor as supervisor


class SupervisorRecoveryTests(unittest.TestCase):
    def exercise(self,codes):
        with tempfile.TemporaryDirectory(dir=supervisor.ROOT/'artifacts') as directory:
            self.assertTrue(Path(directory).resolve().is_relative_to((supervisor.ROOT/'artifacts').resolve()))
            out=Path(directory)/'run';config=Path(directory)/'config.json'
            config.write_text(json.dumps({'run_directory':str(out),'maximum_session_seconds':120}))
            calls=[]
            class Process:
                def __init__(self,args,**kwargs):
                    self.pid=90000+len(calls);self.returncode=codes[len(calls)];calls.append(args)
                def poll(self):return self.returncode
            with patch.object(supervisor.subprocess,'Popen',Process),patch.object(supervisor.time,'sleep',lambda _:None):
                supervisor.run(str(config))
            return calls,json.loads((out/'supervisor.json').read_text())

    def test_one_crash_recovers_with_the_same_absolute_deadline(self):
        calls,status=self.exercise([1,0])
        self.assertEqual(len(calls),2)
        self.assertEqual(calls[0][-1],calls[1][-1])
        self.assertEqual([a['exit_code'] for a in status['attempts']],[1,0])

    def test_repeated_crashes_do_not_create_an_infinite_restart_loop(self):
        calls,status=self.exercise([1,1,1])
        self.assertEqual(len(calls),3)
        self.assertEqual(status['state'],'failed')


if __name__=='__main__':unittest.main()
