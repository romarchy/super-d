import importlib.util
from pathlib import Path
import unittest
import json
import tempfile
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('monitor_action', Path(__file__).parents[1] / 'plugin/monitor-action.py')
action = importlib.util.module_from_spec(spec)
spec.loader.exec_module(action)


class MonitorTests(unittest.TestCase):
    def test_last_monitor_stays_active(self):
        with self.assertRaisesRegex(ValueError, 'last active'):
            action.plan([{'name': 'DP-3'}], 'DP-3', False, {})

    def test_stream_is_not_a_backup_display(self):
        with self.assertRaisesRegex(ValueError, 'last active'):
            action.plan([{'name': 'DP-3'}, {'name': 'SD-1'}], 'DP-3', False, {})

    def test_identical_displays_keep_their_positions(self):
        self.check_positions(False)

    def test_identical_displays_connected_separately_keep_their_positions(self):
        self.check_positions(True)

    def check_positions(self, separate):
        monitors = [dict(name=name, description='Twin', x=x, y=0, width=1920, height=1080,
                         refreshRate=60, scale=1, transform=0) for name, x in [('DP-1', 0), ('DP-2', 1920)]]
        monitors.append({'name': 'eDP-1'})

        def hypr(*args):
            if args[0] != 'eval':
                return json.dumps([monitor, monitors[-1]] if separate else monitors)
            monitor['disabled'] = True
            return 'ok'

        with tempfile.TemporaryDirectory() as home, patch.dict(action.os.environ, XDG_STATE_HOME=home), \
                patch.object(action, 'hypr', hypr):
            path = Path(home) / 'super-d/monitors.json'
            for monitor in monitors[:2]:
                with patch('sys.argv', ['monitor', monitor['name'], 'disable']):
                    action.main()
            saved = json.loads(path.read_text())
            for monitor in monitors[:2]:
                _, rule = action.plan(monitors, monitor['name'], True, saved)
                self.assertEqual(rule['position'], str(monitor['x']) + 'x0')
            path.write_text('{')
            with patch('sys.argv', ['monitor', 'DP-1', 'enable']), self.assertRaises(ValueError):
                action.main()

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
