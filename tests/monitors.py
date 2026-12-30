import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location('monitor_action', Path(__file__).parents[1] / 'plugin/monitor-action.py')
action = importlib.util.module_from_spec(spec)
spec.loader.exec_module(action)


class MonitorTests(unittest.TestCase):
    def test_last_monitor_stays_active(self):
        with self.assertRaisesRegex(ValueError, 'last active'):
            action.plan([{'name': 'DP-3'}], 'DP-3', False, {})

    def test_disconnected_and_invalid_targets_are_rejected(self):
        for name in ['DP-3', '\"}); os.execute("bad")']:
            with self.assertRaises(ValueError):
                action.plan([], name, False, {})

    def test_disabled_output_does_not_count_as_an_active_screen(self):
        with self.assertRaisesRegex(ValueError, 'last active'):
            action.plan([{'name': 'DP-3'}, {'name': 'HDMI-A-1', 'disabled': True}], 'DP-3', False, {})

    def test_enable_restores_saved_layout_for_same_hardware(self):
        mode = {'mode': '2560x1440@60', 'scale': 1, 'position': '0x0', 'transform': 0}
        _, rule = action.plan([{'name': 'DP-3', 'description': 'Acme View 27', 'disabled': True}], 'DP-3', True, {'Acme View 27': mode})
        self.assertEqual(rule, {'output': 'DP-3', 'disabled': False, **mode})
        self.assertIn('disabled = false', action.lua_rule(rule))


if __name__ == '__main__':
    unittest.main()
