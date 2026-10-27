from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import vgc_pipeline.__main__ as pipeline


class ResourceControlTests(unittest.TestCase):
    def test_resource_pressure_checkpoints_then_waits_for_recovery(self):
        events = []
        monitor = SimpleNamespace(reason='system RAM reserve')
        fake = SimpleNamespace(
            monitor=monitor,
            checkpoint=lambda: events.append('checkpoint'),
            torch=SimpleNamespace(cuda=SimpleNamespace(empty_cache=lambda: events.append('cache_release'))),
            status=lambda state, reason=None, **kwargs: events.append(state),
        )
        with patch.object(pipeline, 'read_control', return_value='run'), patch.object(
                pipeline.time, 'sleep', side_effect=lambda _: setattr(monitor, 'reason', None)):
            pipeline.Pipeline.controls(fake)
        self.assertEqual(events[:3], ['checkpoint', 'cache_release', 'paused_resource'])
        self.assertEqual(events[-1], 'training')

    def test_user_pause_remains_until_explicit_resume(self):
        events = []
        fake = SimpleNamespace(
            monitor=SimpleNamespace(reason=None),
            checkpoint=lambda: events.append('checkpoint'),
            torch=SimpleNamespace(cuda=SimpleNamespace(empty_cache=lambda: None)),
            status=lambda state, reason=None, **kwargs: events.append(state),
        )
        with patch.object(pipeline, 'read_control', side_effect=['pause','pause','run']), patch.object(pipeline.time, 'sleep'):
            pipeline.Pipeline.controls(fake)
        self.assertIn('paused', events)
        self.assertEqual(events[-1], 'training')

    def test_stop_does_not_continue_work(self):
        with patch.object(pipeline, 'read_control', return_value='stop'):
            with self.assertRaises(InterruptedError):
                pipeline.Pipeline.controls(SimpleNamespace())


if __name__ == '__main__': unittest.main()
