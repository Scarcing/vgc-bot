import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import vgc_pipeline.live_stage2 as live


class Stage2LiveControls(unittest.TestCase):
    def test_busy_requests_do_not_count_as_completed_games(self):
        self.assertEqual(live.completed_games({'attempts':[{'result':'unaccepted_or_busy'},{'result':'loss'},
            {'result':'not_started_infrastructure'},{'result':'win'},{'result':'draw'}]}),3)

    def check_no_connection(self,session,expected):
        settings=json.loads((ROOT/'configs/stage2-live-evaluation.json').read_text())
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            (root/'configs').mkdir()
            (root/'configs/stage2-live-evaluation.json').write_text(json.dumps(settings))
            out=root/settings['run_directory'];out.mkdir(parents=True)
            (out/'session.json').write_text(json.dumps(session))
            with patch.object(live,'ROOT',root),patch.object(sys,'argv',['live_stage2','run','--password-prompt']),patch('getpass.getpass',side_effect=AssertionError('No password should be requested')):
                with contextlib.redirect_stdout(io.StringIO()) as captured:
                    live.main()
            self.assertIn(expected,captured.getvalue())

    def test_completed_session_never_prompts_or_connects(self):
        self.check_no_connection({'attempts':[{'result':'loss'}]*3},'All three games already completed')

    def test_service_block_never_retries_implicitly(self):
        self.check_no_connection({'attempts':[],'service_blocked':{'reason':'restricted'}},'No connection made')

    def test_retry_ceiling_does_not_create_another_batch(self):
        self.check_no_connection({'attempts':[{'result':'unaccepted_or_busy'}]*9},'retry allowance exhausted')


if __name__=='__main__':unittest.main()
