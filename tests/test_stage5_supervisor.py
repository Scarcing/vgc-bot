import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from vgc_pipeline import stage5_supervisor as supervisor


class WindowSupervisorTests(unittest.TestCase):
    def test_absolute_deadline_never_moves_on_restart(self):
        cfg={'window_end_unix':1000,'maximum_session_seconds':2000}
        self.assertEqual(supervisor.deadline_for(cfg,100),1000)
        self.assertEqual(supervisor.deadline_for(cfg,800),1000)
        with self.assertRaises(ValueError):supervisor.deadline_for({'window_end_unix':1000,'maximum_session_seconds':100},100)

    def exercise(self,codes,now=100,deadline=1000):
        with tempfile.TemporaryDirectory(dir=supervisor.ROOT/'artifacts') as directory:
            self.assertTrue(Path(directory).resolve().is_relative_to((supervisor.ROOT/'artifacts').resolve()))
            out=Path(directory)/'run';config=Path(directory)/'config.json';calls=[]
            config.write_text(json.dumps({'run_directory':str(out),'maximum_session_seconds':2000,'window_end_unix':deadline,
                'maximum_restarts':1,'window_controller_sha256':hashlib.sha256(Path(supervisor.__file__).read_bytes()).hexdigest()}))
            class Process:
                def __init__(self,args,**kwargs):
                    self.pid=90000+len(calls);self.returncode=codes[len(calls)];calls.append(args)
                    if self.returncode==0:
                        supervisor.atomic_json(out/'status.json',{'state':'stage_complete','reason':'test completed','updated_at_unix':now})
                def poll(self):return self.returncode
            clock=[now]
            def sleep(seconds):clock[0]+=seconds
            with patch.object(supervisor.subprocess,'Popen',Process),patch.object(supervisor.time,'time',lambda:clock[0]),patch.object(supervisor.time,'sleep',sleep),patch.object(supervisor.ctypes.windll.kernel32,'SetThreadExecutionState',lambda *_:1):
                supervisor.run(str(config))
            return calls,json.loads((out/'supervisor.json').read_text())

    def test_crash_recovers_with_identical_child_deadline(self):
        calls,status=self.exercise([1,0]);self.assertEqual(len(calls),2)
        self.assertEqual(calls[0][-1],calls[1][-1]);self.assertEqual(float(calls[0][-1]),1000)
        self.assertEqual(status['state'],'complete')

    def test_expired_window_does_not_launch_training(self):
        calls,status=self.exercise([],now=1000,deadline=900)
        self.assertFalse(calls);self.assertEqual(status['state'],'window_complete')

    def test_repeated_failures_are_bounded(self):
        calls,status=self.exercise([1,1]);self.assertEqual(len(calls),2);self.assertEqual(status['state'],'failed')

    def test_running_child_receives_stop_when_absolute_deadline_arrives(self):
        with tempfile.TemporaryDirectory(dir=supervisor.ROOT/'artifacts') as directory:
            self.assertTrue(Path(directory).resolve().is_relative_to((supervisor.ROOT/'artifacts').resolve()))
            out=Path(directory)/'run';config=Path(directory)/'config.json';clock=[100];calls=[]
            config.write_text(json.dumps({'run_directory':str(out),'maximum_session_seconds':2000,'window_end_unix':105,
                'maximum_restarts':1,'window_controller_sha256':hashlib.sha256(Path(supervisor.__file__).read_bytes()).hexdigest()}))
            class Process:
                def __init__(self,args,**kwargs):self.pid=90000;self.returncode=None;calls.append(args)
                def poll(self):return self.returncode
                def wait(self,timeout):self.returncode=0;return 0
            def sleep(seconds):clock[0]+=seconds
            with patch.object(supervisor.subprocess,'Popen',Process),patch.object(supervisor.time,'time',lambda:clock[0]),patch.object(supervisor.time,'sleep',sleep),patch.object(supervisor.ctypes.windll.kernel32,'SetThreadExecutionState',lambda *_:1):
                supervisor.run(str(config))
            self.assertEqual(len(calls),1)
            self.assertEqual(json.loads((out/'supervisor.json').read_text())['state'],'window_complete')
            self.assertEqual(json.loads((out/'control.json').read_text())['origin'],'window_deadline')


if __name__=='__main__':unittest.main()
