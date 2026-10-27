import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from vgc_pipeline.live_reporting4 import finalize_interruption, observed_status, write_report
from vgc_pipeline.storage import atomic_json
from vgc_pipeline import live_window4


class ReportingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1] / 'artifacts')
        self.root = Path(self.temp.name)
        self.assertTrue(self.root.resolve().is_relative_to((Path(__file__).resolve().parents[1] / 'artifacts').resolve()))
        self.out = self.root / 'run'
        self.out.mkdir()
        self.cfg = {'run_directory': 'run', 'deadline_unix': 200, 'deadline_local': 'test deadline'}
        self.session = {'settings': self.cfg, 'games': [
            {'mode': 'challenge', 'result': 'win'},
            {'mode': 'challenge', 'result': 'pending', 'room': 'battle-test'}]}
        atomic_json(self.out / 'session.json', self.session)
        atomic_json(self.out / 'status.json', {'state': 'playing', 'updated_at_unix': 100, 'room': 'battle-test'})
        write_report(self.out, self.session, now=100)

    def tearDown(self):
        self.temp.cleanup()

    def test_stale_status_never_claims_confirmed_playing(self):
        status = observed_status(self.out, now=150)
        self.assertEqual(status['state'], 'stale_heartbeat')
        self.assertEqual(status['stored_state'], 'playing')
        self.assertEqual(json.loads((self.out / 'status.json').read_text())['state'], 'playing')

    def test_recovery_preserves_original_and_excludes_unknown_result(self):
        with self.assertRaises(ValueError):
            finalize_interruption(self.out, verified_process_absent=False, now=250)
        status = finalize_interruption(self.out, verified_process_absent=True, now=250)
        self.assertEqual(status['state'], 'interrupted_window_expired')
        self.assertEqual(status['last_runner_heartbeat_unix'], 100)
        self.assertIsNone(status['pid'])
        self.assertEqual(status['action'], 'stop')
        self.assertEqual(observed_status(self.out, now=260)['heartbeat_age_seconds'], 160)
        recovered = json.loads((self.out / 'session.json').read_text())
        self.assertEqual(recovered['games'][-1]['result'], 'interrupted_unverified')
        preserved = json.loads((Path(status['recovery_audit_directory']) / 'session.json').read_text())
        self.assertEqual(preserved['games'][-1]['result'], 'pending')
        report = (self.out / 'report.md').read_text()
        self.assertIn('1 wins, 0 losses, 0 draws', report)
        self.assertIn('interrupted_unverified', report)
        self.assertEqual(json.loads((self.out / 'control.json').read_text())['action'], 'stop')

    def test_owner_records_abrupt_child_exit(self):
        (self.root / 'config.json').write_text(json.dumps(self.cfg))
        child = Mock()
        child.pid = 123
        child.poll.side_effect = [None, 17]
        child.wait.return_value = 17
        with patch.object(live_window4, 'ROOT', self.root), patch('sys.argv', ['supervisor', '--config', 'config.json']), \
             patch.object(live_window4.subprocess, 'Popen', return_value=child), \
             patch.object(live_window4.time, 'time', return_value=110), patch.object(live_window4.time, 'sleep'):
            live_window4.main()
        session = json.loads((self.out / 'session.json').read_text())
        self.assertEqual(session['runner_exit_code'], 17)
        self.assertEqual(session['games'][-1]['result'], 'interrupted_unverified')

    def test_expired_window_never_launches_a_child(self):
        (self.root / 'config.json').write_text(json.dumps(self.cfg))
        with patch.object(live_window4, 'ROOT', self.root), patch('sys.argv', ['supervisor', '--config', 'config.json']), \
             patch.object(live_window4.subprocess, 'Popen') as launch, \
             patch.object(live_window4.time, 'time', return_value=250):
            with self.assertRaisesRegex(RuntimeError, 'deadline passed'):
                live_window4.main()
        launch.assert_not_called()


if __name__ == '__main__':
    unittest.main()
