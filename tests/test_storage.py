import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from vgc_pipeline import storage
from vgc_pipeline.__main__ import Pipeline


class StorageTests(unittest.TestCase):
    def test_transient_windows_lock_retries_without_losing_old_status(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'status.json'
            path.write_text('{"decisions": 26506}')
            real_replace = storage.os.replace
            attempts = []
            def locked_twice(source, destination):
                attempts.append(1)
                self.assertEqual(json.loads(path.read_text())['decisions'], 26506)
                if len(attempts) <= 2: raise PermissionError('Simulated WinError 5')
                return real_replace(source, destination)
            with patch.object(storage.os, 'replace', side_effect=locked_twice):
                storage.atomic_json(path, {'decisions': 26507})
            self.assertEqual(len(attempts), 3)
            self.assertEqual(json.loads(path.read_text())['decisions'], 26507)
            self.assertEqual(list(Path(directory).glob('*.tmp')), [])

    def test_persistent_lock_preserves_previous_document(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'latest.json'
            path.write_text('{"path":"good-checkpoint.pt"}')
            with patch.object(storage.os, 'replace', side_effect=PermissionError('Locked')):
                with self.assertRaises(PermissionError):
                    storage.atomic_json(path, {'path':'new-checkpoint.pt'}, timeout=0)
            self.assertEqual(json.loads(path.read_text())['path'], 'good-checkpoint.pt')

    def test_status_failure_uses_fallback_and_does_not_abort_training(self):
        import vgc_pipeline.__main__ as pipeline
        with tempfile.TemporaryDirectory() as directory:
            primary = Path(directory) / 'status.json'
            storage.atomic_json(primary, {'updated_at_unix':1,'training_decisions':26506})
            fake = SimpleNamespace(telemetry_write_errors=0, last_telemetry_warning=float('inf'))
            real_atomic = storage.atomic_json
            def block_primary(path, value, **kwargs):
                if path == primary: raise PermissionError('Progress viewer holds primary')
                return real_atomic(path, value, **kwargs)
            with patch.object(pipeline, 'STATUS', primary), patch.object(pipeline, 'atomic_json', side_effect=block_primary):
                Pipeline.publish_status(fake, {'updated_at_unix':2,'training_decisions':26507})
            self.assertEqual(storage.latest_status(primary)['training_decisions'], 26507)
            self.assertEqual(fake.telemetry_write_errors, 1)

    def test_both_status_copies_blocked_still_does_not_abort(self):
        fake = SimpleNamespace(telemetry_write_errors=0, last_telemetry_warning=float('inf'))
        with patch('vgc_pipeline.__main__.atomic_json', side_effect=PermissionError('Locked')):
            Pipeline.publish_status(fake, {'updated_at_unix':2})
        self.assertEqual(fake.telemetry_write_errors, 1)


if __name__ == '__main__': unittest.main()
