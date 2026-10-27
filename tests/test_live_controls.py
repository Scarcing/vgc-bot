import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import vgc_pipeline.live as live


class LiveControlTests(unittest.TestCase):
    def test_exhausted_budget_never_prompts_or_connects(self):
        with tempfile.TemporaryDirectory() as directory:
            output=Path(directory)
            (output/'session.json').write_text(json.dumps({'maximum_challenges':3,'attempts':[{}, {}, {}]}))
            with patch.object(live,'OUT',output),patch.object(sys,'argv',['live','run','--password-prompt']),patch('getpass.getpass',side_effect=AssertionError('Must not request credentials')):
                with contextlib.redirect_stdout(io.StringIO()) as captured:
                    live.main()
            self.assertIn('No connection will be made',captured.getvalue())

    def test_known_block_requires_explicit_connection_recheck(self):
        with tempfile.TemporaryDirectory() as directory:
            output=Path(directory)
            (output/'session.json').write_text(json.dumps({'attempts':[{}],'service_blocked':{'reason':'Restricted'}}))
            with patch.object(live,'OUT',output),patch.object(sys,'argv',['live','run','--password-prompt']),patch('getpass.getpass',side_effect=AssertionError('Must not request credentials')):
                with contextlib.redirect_stdout(io.StringIO()) as captured:
                    live.main()
            self.assertIn('No retry',captured.getvalue())


if __name__=='__main__': unittest.main()
