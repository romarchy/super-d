import asyncio
import glob
import json
import os
import queue
import socket
import socketserver
import sqlite3
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.join(HERE, '..', 'plugin')
sys.dont_write_bytecode = True
sys.path.insert(0, PLUGIN)
import link  # noqa: E402
import apps  # noqa: E402


def status(ip, user, host, peers):
    return {'Self': {'TailscaleIPs': [ip, 'fd7a::1'], 'UserID': user, 'HostName': host},
            'Peer': {str(i): {'TailscaleIPs': [p[0]], 'UserID': p[1], 'HostName': p[2], 'Online': p[3], 'OS': p[4]}
                     for i, p in enumerate(peers)}}


class Pure(unittest.TestCase):
    def test_status_keeps_ipv4_and_identity(self):
        parsed = link.parse_status(status('100.1.1.1', 7, 'me', [('100.1.1.2', 7, 'pc', True, 'linux')]))
        self.assertEqual(parsed['ip'], '100.1.1.1')
        self.assertEqual(parsed['user'], 7)
        self.assertEqual(parsed['peers']['100.1.1.2']['host'], 'pc')

    def test_candidates_need_same_user_online_linux(self):
        identity = link.parse_status(status('100.1.1.1', 7, 'me', [
            ('100.1.1.2', 7, 'pc', True, 'linux'),
            ('100.1.1.3', 8, 'friend', True, 'linux'),
            ('100.1.1.4', 7, 'off', False, 'linux'),
            ('100.1.1.5', 7, 'phone', True, 'android'),
        ]))
        self.assertEqual(list(link.candidates(identity)), ['100.1.1.2'])

    def test_trust_rejects_self_strangers_and_unknown(self):
        identity = link.parse_status(status('100.1.1.1', 7, 'me', [
            ('100.1.1.2', 7, 'pc', False, 'linux'), ('100.1.1.3', 8, 'friend', True, 'linux')]))
        self.assertTrue(link.trusted(identity, '100.1.1.2'))
        self.assertFalse(link.trusted(identity, '100.1.1.3'))
        self.assertFalse(link.trusted(identity, '100.1.1.9'))
        self.assertFalse(link.trusted(identity, '100.1.1.1'))
        self.assertFalse(link.trusted({'ip': None, 'user': None, 'peers': {}}, '100.1.1.2'))

    def test_icon_ids_never_carry_paths(self):
        self.assertEqual(link.icon_id('/c/0123456789abcdef0123.png'), '0123456789abcdef0123')
        self.assertEqual(link.icon_id('/c/../../etc/passwd'), '')
        self.assertEqual(link.icon_id(''), '')
        self.assertEqual(link.safe_name('../x y'), '.._x_y')

    def test_state_drops_unmapped_and_unknown_fields(self):
        state = link.build_state('pc', [
            {'address': '0x1', 'mapped': True, 'class': 'kitty', 'title': 't', 'pid': 9,
             'workspace': {'id': 1, 'name': '1'}, 'monitor': 0},
            {'address': '0x2', 'mapped': False, 'workspace': {'id': 1, 'name': '1'}},
        ], [{'id': 0, 'name': 'DP-1', 'activeWorkspace': {'id': 1, 'name': '1'}, 'availableModes': ['x']}], [], [])
        self.assertEqual([c['address'] for c in state['clients']], ['0x1'])
        self.assertNotIn('pid', state['clients'][0])
        self.assertEqual(state['media'], [])
        self.assertNotIn('availableModes', state['monitors'][0])

    def test_media_goes_to_the_windows_of_the_nearest_process(self):
        clients = [{'address': '0x1', 'mapped': True, 'pid': 10}, {'address': '0x2', 'mapped': True, 'pid': 10},
                   {'address': '0x3', 'mapped': True, 'pid': 20}]
        media = [{'player': 'org.mpris.MediaPlayer2.a', 'pids': [99, 10, 20], 'status': 'Paused', 'title': 't',
                  'control': True},
                 {'player': 'org.mpris.MediaPlayer2.b', 'pids': [77], 'status': 'Playing', 'title': 'u'}]
        self.assertEqual(link.media_owners(clients, media), [
            {'player': 'org.mpris.MediaPlayer2.a', 'status': 'Paused', 'title': 't', 'artist': '', 'control': True,
             'addresses': ['0x1', '0x2']}])


STATE = {
    'clients': [
        {'address': '0xa1', 'workspace': {'id': 3, 'name': '3'}},
        {'address': '0xa2', 'workspace': {'id': -98, 'name': 'special:scratchpad'}},
        {'address': '0xa3', 'workspace': {'id': -1337, 'name': 'notes'}},
    ],
    'monitors': [
        {'name': 'DP-1', 'focused': True, 'specialWorkspace': {'name': ''}},
        {'name': 'HDMI-A-1', 'focused': False, 'specialWorkspace': {'name': ''}},
        {'name': 'OFF', 'disabled': True},
    ],
    'workspaces': [{'id': 3, 'name': '3', 'monitor': 'DP-1'}, {'id': 7, 'name': '7', 'monitor': 'HDMI-A-1'},
                   {'id': -1337, 'name': 'notes', 'monitor': 'HDMI-A-1'}],
}


class Actions(unittest.TestCase):
    def plan(self, **message):
        return link.plan_action(STATE, message)

    def refuse(self, reason, **message):
        with self.assertRaises(ValueError) as caught:
            self.plan(**message)
        self.assertEqual(str(caught.exception), reason)

    def test_focus_opens_hidden_special_workspaces(self):
        self.assertEqual(self.plan(op='focus', address='0xa1'), ['focus', '0xa1'])
        self.assertEqual(self.plan(op='focus', address='0xa2'), ['focus', '0xa2', 'scratchpad'])

    def test_fullscreen_focuses_the_window_first(self):
        self.assertEqual(self.plan(op='fullscreen', address='0xa1', action='set'), ['focus-fullscreen', '0xa1', 'set'])
        self.assertEqual(self.plan(op='fullscreen', address='0xa2', action='unset'),
                         ['focus-fullscreen', '0xa2', 'unset', 'scratchpad'])
        self.refuse('unknown action', op='fullscreen', address='0xa1', action='toggle')
        self.refuse('unknown action', op='fullscreen', address='0xa1')

    def test_monitor_actions(self):
        self.assertEqual(self.plan(op='monitor', monitor='OFF', action='enable'), ['monitor', 'OFF', 'enable'])
        self.assertEqual(self.plan(op='monitor', monitor='DP-1', action='disable'), ['monitor', 'DP-1', 'disable'])
        self.assertEqual(self.plan(op='monitor-workspace', monitor='HDMI-A-1', slot=10),
                         ['monitor-workspace', 'HDMI-A-1', '10'])
        single = dict(STATE, monitors=[STATE['monitors'][0], STATE['monitors'][2], {'name': 'SD-1'}])
        with self.assertRaises(ValueError):
            link.plan_action(single, {'op': 'monitor', 'monitor': 'DP-1', 'action': 'disable'})

    def test_move_finds_the_monitor_of_the_target(self):
        self.assertEqual(self.plan(op='move', address='0xa1', target='7'), ['move', '0xa1', '7', 'HDMI-A-1'])
        self.assertEqual(self.plan(op='move', address='0xa1', target='9'), ['move', '0xa1', '9', 'DP-1'])
        self.assertEqual(self.plan(op='move', address='0xa1', target='name:notes'), ['move', '0xa1', 'name:notes', 'HDMI-A-1'])
        self.assertEqual(self.plan(op='move', address='0xa3', target='special:scratchpad'),
                         ['move', '0xa3', 'special:scratchpad', 'DP-1'])
        self.assertEqual(self.plan(op='move', address='0xa1', target='7', monitor='DP-1'), ['move', '0xa1', '7', 'DP-1'])

    def test_unsafe_input_is_refused(self):
        self.refuse('unknown window', op='close', address='0xdead')
        self.refuse('unknown window', op='close', address='0xa1"); os.exit()')
        self.refuse('invalid workspace', op='move', address='0xa1', target='-1')
        self.refuse('invalid workspace', op='move', address='0xa1', target='0')
        self.refuse('invalid workspace', op='move', address='0xa1', target='name:a"b')
        self.refuse('invalid workspace', op='workspace', target='special:scratchpad')
        self.refuse('already there', op='move', address='0xa1', target='3')
        self.refuse('unknown monitor', op='move', address='0xa1', target='7', monitor='OFF')
        self.refuse('unknown monitor', op='move', address='0xa1', target='7', monitor='x"y')
        self.refuse('invalid tab', op='tab', address='0xa1', index=3, count=3)
        self.refuse('unknown action', op='exec', address='0xa1')
        self.refuse('unknown monitor', op='monitor', monitor='DP-9', action='disable')
        self.refuse('unknown action', op='monitor', monitor='DP-1', action='rm')
        self.refuse('invalid workspace', op='monitor-workspace', monitor='DP-1', slot=11)
        self.refuse('invalid workspace', op='monitor-workspace', monitor='DP-1', slot=True)
        self.refuse('unknown monitor', op='monitor-workspace', monitor='OFF', slot=1)
        with self.assertRaises(ValueError):
            link.plan_action(None, {'op': 'close', 'address': '0xa1'})

    def test_close_waits_for_the_window_to_go(self):
        def requester(answers):
            async def request(command):
                self.assertEqual(command, 'j/clients')
                return answers.pop(0) if len(answers) > 1 else answers[0]
            return request

        gone = requester([[{'address': '0xa1'}], [{'address': '0xb2'}]])
        self.assertTrue(asyncio.run(link.wait_closed(gone, '0xa1', timeout=1, step=0.01)))
        stays = requester([[{'address': '0xa1'}]])
        self.assertFalse(asyncio.run(link.wait_closed(stays, '0xa1', timeout=0.05, step=0.01)))


class Launch(unittest.TestCase):
    STATE = {'monitors': [{'name': 'DP-1'}, {'name': 'OFF', 'disabled': True}]}
    APPS = [{'id': 'org.gnome.Calculator', 'name': 'Calculator', 'icon': 'calc',
             'classes': ['org.gnome.calculator', 'calculator']}]

    def plan(self, **message):
        return link.plan_launch(self.STATE, message, self.APPS)

    def refuse(self, reason, **message):
        with self.assertRaises(ValueError) as caught:
            self.plan(**message)
        self.assertEqual(str(caught.exception), reason)

    def test_launch_needs_a_listed_app_a_workspace_and_an_active_monitor(self):
        self.assertEqual(self.plan(app='org.gnome.Calculator', target='4', monitor='DP-1'),
                         ['launch', 'org.gnome.Calculator', '4', 'DP-1', 'silent', 'org.gnome.calculator,calculator'])
        self.assertEqual(self.plan(app='org.gnome.Calculator', target='special:scratchpad', monitor='DP-1')[2],
                         'special:scratchpad')
        self.refuse('unknown app', app='rm -rf', target='4', monitor='DP-1')
        self.refuse('unknown app', app='firefox', target='4', monitor='DP-1')
        self.refuse('unknown app', target='4', monitor='DP-1')
        self.refuse('invalid workspace', app='org.gnome.Calculator', target='-1', monitor='DP-1')
        self.refuse('invalid workspace', app='org.gnome.Calculator', target='name:a"b', monitor='DP-1')
        self.refuse('unknown monitor', app='org.gnome.Calculator', target='4', monitor='OFF')
        with self.assertRaises(ValueError):
            link.plan_launch(None, {'app': 'org.gnome.Calculator', 'target': '4', 'monitor': 'DP-1'}, self.APPS)

    def test_public_apps_keep_only_safe_fields(self):
        listed = link.public_apps([dict(self.APPS[0], extra='x'), {'id': 'bad id'}, 'junk', {'name': 'no id'}])
        self.assertEqual(listed, [{'id': 'org.gnome.Calculator', 'name': 'Calculator', 'generic': '', 'keywords': '',
                                   'icon': 'calc'}])
        self.assertEqual(link.public_apps(None), [])


class Apps(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def entry(self, where, name, body):
        path = os.path.join(self.home, where, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as f:
            f.write('[Desktop Entry]\nType=Application\n' + body)

    def test_lists_visible_apps_once_with_localized_names(self):
        self.entry('user/applications', 'calc.desktop', 'Name=Calculator\nName[de]=Rechner\nExec=/usr/bin/gnome-calculator %U\n'
                   'Icon=calc\nKeywords=math;sum;\nStartupWMClass=Org.Gnome.Calculator\n[Desktop Action new]\nName=New\n')
        self.entry('system/applications', 'calc.desktop', 'Name=Old\nExec=old\n')
        self.entry('system/applications', 'kde/dolphin.desktop', 'Name=Dolphin\nExec=env A=1 dolphin\n')
        self.entry('system/applications', 'hidden.desktop', 'Name=Hidden\nExec=x\nNoDisplay=true\n')
        self.entry('system/applications', 'gnome-only.desktop', 'Name=Gnome\nExec=x\nOnlyShowIn=GNOME;\n')
        self.entry('system/applications', 'not-here.desktop', 'Name=Not here\nExec=x\nNotShowIn=Hyprland;\n')
        self.entry('system/applications', 'link.desktop', 'Name=Link\nType=Link\nURL=x\n')
        self.entry('system/applications', 'blocked.desktop', 'Name=Blocked\nExec=x\n')
        self.entry('system/applications', 'with space.desktop', 'Name=Space\nExec=x\n')
        self.entry('system/applications', 'noexec.desktop', 'Name=No exec\n')
        with open(os.path.join(self.home, 'hides'), 'w') as f:
            f.write('blocked.desktop\n')
        dirs = [os.path.join(self.home, d, 'applications') for d in ('user', 'system', 'missing')]
        found = apps.scan(dirs, ['Hyprland'], {'blocked'}, ['de_DE', 'de'])
        self.assertEqual([a['id'] for a in found], ['kde-dolphin', 'calc'])
        self.assertEqual(found[1], {'id': 'calc', 'name': 'Rechner', 'generic': '', 'keywords': 'math sum',
                                    'icon': 'calc', 'classes': ['org.gnome.calculator', 'calc', 'gnome-calculator']})
        self.assertEqual(found[0]['classes'], ['kde-dolphin', 'dolphin'])

    def test_environment_decides_dirs_desktop_language_and_hides(self):
        os.makedirs(os.path.join(self.home, 'omarchy', 'default', 'omarchy'))
        with open(os.path.join(self.home, 'omarchy', 'default', 'omarchy', 'launcher.hides'), 'w') as f:
            f.write('btop\n\nfoot.desktop\n')
        env = {'HOME': self.home, 'XDG_DATA_DIRS': '/a:/b', 'XDG_CURRENT_DESKTOP': 'Hyprland:wlroots',
               'LANG': 'de_DE.UTF-8', 'OMARCHY_PATH': os.path.join(self.home, 'omarchy')}
        self.assertEqual(apps.data_dirs(env), [os.path.join(self.home, '.local/share/applications'), '/a/applications',
                                               '/b/applications', os.path.join(self.home, '.nix-profile/share/applications')])
        self.assertEqual(apps.desktop_names(env), ['Hyprland', 'wlroots'])
        self.assertEqual(apps.locales(env), ['de_DE', 'de'])
        self.assertEqual(apps.locales({'LANG': 'C.UTF-8'}), [])
        self.assertEqual(apps.hidden_ids(env), {'btop', 'foot'})


class Streams(unittest.TestCase):
    STATE = {
        'clients': [{'address': '0xa1', 'workspace': {'id': 3, 'name': '3'}, 'monitor': 0},
                    {'address': '0xa2', 'workspace': {'id': 71, 'name': '71'}, 'monitor': 2}],
        'monitors': [{'id': 0, 'name': 'DP-1', 'focused': True}, {'id': 1, 'name': 'HDMI-A-1'},
                     {'id': 2, 'name': 'SD-1', 'activeWorkspace': {'id': 71, 'name': '71'}}],
    }
    REQUEST = {'address': '0xa1', 'port': 40000, 'token': 'ab' * 16, 'width': 2400, 'height': 1500, 'scale': 1.5}

    def test_origin_remembers_workspace_and_monitors(self):
        self.assertEqual(link.stream_origin(self.STATE, '0xa1'),
                         {'target': '3', 'monitor': 'DP-1', 'focused': 'DP-1', 'parent': None})

    def test_window_on_a_stream_screen_inherits_the_origin_of_that_stream(self):
        streams = {'0xa9': {'output': 'SD-1', 'target': '12', 'monitor': 'HDMI-A-1', 'focused': 'DP-1'}}
        self.assertEqual(link.stream_origin(self.STATE, '0xa2', streams),
                         {'target': '12', 'monitor': 'HDMI-A-1', 'focused': 'DP-1', 'parent': '0xa9'})
        with self.assertRaises(ValueError):
            link.stream_origin(self.STATE, '0xa2', {'0xa2': dict(streams['0xa9'])})
        with self.assertRaises(ValueError):
            link.stream_origin(self.STATE, '0xa2', {'0xa9': dict(streams['0xa9'], closing=True)})

    def test_followers_are_new_windows_on_the_screen_of_a_shown_window(self):
        owner = self.STATE['clients'][1]
        state = dict(self.STATE, clients=self.STATE['clients'] + [
            dict(owner, address='0xa3'), dict(owner, address='x; rm')])
        self.assertEqual(link.followers(state, {'0xa2'}), [('0xa3', '0xa2')])
        self.assertEqual(link.followers(state, {'0xa2', '0xa3'}), [])
        self.assertEqual(link.followers(state, {'0xa1'}), [])
        self.assertEqual(link.followers(None, {'0xa2'}), [])

    def test_another_workspace_on_the_same_output_is_independent(self):
        other = dict(address='0xa3', monitor=2, workspace={'id': 5}, fullscreen=1)
        state = dict(self.STATE, clients=self.STATE['clients'] + [other])
        streams = {'0xa2': dict(output='SD-1', workspace='71', target='4', monitor='FALLBACK', focused='FALLBACK')}
        self.assertEqual(link.followers(state, {'0xa2'}), [])
        origin = link.stream_origin(state, '0xa3', streams)
        self.assertIsNone(origin['parent'])
        self.assertEqual(origin['target'], '5')

    def test_origin_refuses_unknown_and_already_shown_windows(self):
        for address, reason in (('0xdead', 'unknown window'), ('0xa2', 'already shown'), ('x', 'unknown window')):
            with self.assertRaises(ValueError) as caught:
                link.stream_origin(self.STATE, address)
            self.assertEqual(str(caught.exception), reason)

    def test_request_keeps_the_scale_exact(self):
        request = link.stream_request(self.STATE, self.REQUEST, {})
        self.assertEqual((request['width'], request['height'], request['scale']), (2400, 1500, 1.5))
        self.assertEqual(link.stream_size(1281, 801, 1.5), (1272, 792))
        self.assertEqual(link.stream_size(1280, 800, 1), (1280, 800))

    def test_request_refuses_bad_input(self):
        for change, reason in (({'port': 80}, 'invalid port'), ({'port': '4000'}, 'invalid port'),
                               ({'token': 'x' * 32}, 'invalid token'), ({'width': 99999}, 'invalid size'),
                               ({'scale': 9}, 'invalid size'), ({'scale': True}, 'invalid size')):
            with self.assertRaises(ValueError) as caught:
                link.stream_request(self.STATE, dict(self.REQUEST, **change), {})
            self.assertEqual(str(caught.exception), reason)
        with self.assertRaises(ValueError):
            link.stream_request(self.STATE, self.REQUEST, {'0xa1': {}})

    def test_free_output_skips_used_names(self):
        self.assertEqual(link.free_output(self.STATE, {}), 'SD-2')
        self.assertEqual(link.free_output(self.STATE, {'x': {'output': 'SD-2'}}), 'SD-3')
        self.assertEqual(link.output_position('SD-3'), (60000, 30000))

    def test_home_monitor_skips_stream_outputs_and_missing_monitors(self):
        monitors = [{'name': 'SD-1', 'focused': True}, {'name': 'DP-1'}, {'name': 'HDMI-A-1', 'disabled': True}]
        self.assertEqual(link.home_monitor(monitors, ('HDMI-A-1', 'FALLBACK')), 'DP-1')
        self.assertEqual(link.home_monitor(monitors + [{'name': 'DP-2', 'focused': True}], ('gone',)), 'DP-2')
        self.assertEqual(link.home_monitor(monitors, ('DP-1',)), 'DP-1')
        self.assertIsNone(link.home_monitor([{'name': 'SD-1', 'focused': True}], ('FALLBACK', None)))

    def test_fit_window_keeps_inside_the_screen(self):
        self.assertEqual(link.fit_window((1000, 600), (2560, 1440), 1.5), (1000, 600, 1500, 900))
        width, height, pw, ph = link.fit_window((4000, 2000), (2560, 1440), 1.0)
        self.assertLessEqual(width, 2560 * 0.85)
        self.assertEqual((pw, ph), (width // 2 * 2, height // 2 * 2))


class Returns(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        home = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(unittest.mock.patch.object(asyncio, 'to_thread', return_value=home))
        self.enterContext(unittest.mock.patch.object(link, 'OUTPUT_WAIT', 0.02))
        self.hub = link.Hub(unittest.mock.Mock(state=home, cache=home, control=True))
        self.hub.journal_ready = True
        self.hub.run_action = self.action
        self.hub.local.request = self.request
        self.home = {'name': 'FALLBACK', 'id': 0, 'focused': True, 'activeWorkspace': {'id': 3}}
        self.monitors, self.clients, self.calls = [], {}, []
        self.failure = None

    def stream(self, n, mode):
        address, output = '0xa%d' % n, 'SD-%d' % n
        self.monitors.append({'id': n, 'name': output})
        self.clients[address] = dict(address=address, monitor=n, workspace={'id': 70 + n}, fullscreen=2)
        stream = dict(address=address, output=output, output_id=n, target=str(n + 3), monitor=self.home['name'],
                      focused=self.home['name'], touched=True, moved=True, released=False, fullscreen=mode,
                      workspace=str(70 + n), settled=True, closing=False)
        self.hub.streams[address] = stream
        self.assertTrue(self.hub.save_journal())
        return stream

    def journal(self):
        with open(self.hub.journal_path()) as f:
            return json.load(f)

    async def request(self, command):
        if command == 'j/clients':
            return list(self.clients.values())
        self.assertEqual(command, 'j/monitors all')
        return self.monitors or [self.home]

    async def action(self, argv):
        self.assertTrue(self.hub.action_lock.locked())
        self.calls.append(argv)
        op, address, *args = argv
        if argv == self.failure:
            return False, 'failed'
        if op == 'output-remove':
            self.monitors = [m for m in self.monitors if m['name'] != address]
        elif op == 'move':
            self.assertIn(self.home, await self.request('j/monitors all'))
            self.clients[address].update(monitor=0, workspace={'id': int(args[0])})
        elif op == 'fullscreen':
            self.clients[address]['fullscreen'] = {'unset': 0, 'maximize': 1, 'set': 2}[args[0]]
        return True, ''

    def returned(self, n, mode):
        client = self.clients['0xa%d' % n]
        self.assertEqual((client['monitor'], client['workspace']['id'], client['fullscreen']), (0, n + 3, mode))

    async def restart(self):
        self.hub.streams.clear()
        self.hub.journal_ready = False
        await self.hub.recover()

    async def test_leftovers_use_their_saved_or_focused_workspace(self):
        self.home['name'] = 'DP-1'
        self.monitors = [self.home]
        self.stream(1, 1)
        self.monitors.append({'id': 2, 'name': 'SD-2', 'activeWorkspace': {'id': 72}})
        self.clients['0xa2'] = dict(address='0xa2', monitor=2, workspace={'id': 72}, fullscreen=2)
        self.clients['0xa3'] = dict(address='0xa3', monitor=0, workspace={'id': 3}, fullscreen=0)
        self.clients['invalid'] = dict(address='invalid', monitor=2)
        await self.restart()
        self.returned(1, 1)
        self.assertEqual(self.clients['0xa2']['workspace']['id'], 3)
        self.assertEqual(self.monitors, [self.home])
        self.assertFalse(any(c[1] in ('0xa3', 'invalid') for c in self.calls))
        self.assertEqual(self.journal(), {})

    async def test_leftovers_ignore_bad_targets(self):
        self.home['name'] = 'DP-1'
        self.monitors = [self.home]
        self.stream(1, 0)
        with open(self.hub.journal_path(), 'w') as f:
            json.dump({'0xa1': {'target': '-1', 'monitor': 'gone'}}, f)
        await self.restart()
        self.assertIn(['move', '0xa1', '3', 'DP-1'], self.calls)
        self.assertEqual(self.journal(), {})

    async def test_one_failed_move_is_retried(self):
        async def fail_once(argv):
            if argv[0] == 'move':
                self.hub.run_action = self.action
                return False, 'failed'
            return await self.action(argv)

        self.hub.run_action = fail_once
        await self.hub.teardown(self.stream(1, 2))
        self.returned(1, 2)
        self.assertEqual(self.journal(), {})

    async def test_headless_recovery_only_returns_stream_workspace_windows(self):
        self.stream(1, 0)
        self.clients['0xa2'] = dict(address='0xa2', monitor=1, workspace={'id': 5}, fullscreen=1)
        self.clients['0xa3'] = dict(address='0xa3', monitor=1, workspace={'id': 71}, fullscreen=2)
        await self.restart()
        self.returned(1, 0)
        self.assertEqual(self.clients['0xa3']['workspace']['id'], 4)
        self.assertFalse(any(call[1] == '0xa2' for call in self.calls))
        self.assertEqual(self.clients['0xa2']['workspace']['id'], 5)
        self.assertEqual(self.clients['0xa2']['fullscreen'], 1)

    async def test_unchanged_return_only_writes_to_clear_and_retries_once(self):
        stream = self.stream(1, 1)
        writes = []
        replace = os.replace

        def fail_once(src, dst):
            with open(src) as f:
                writes.append(json.load(f))
            if len(writes) == 1:
                raise OSError('busy')
            replace(src, dst)

        with unittest.mock.patch.object(os, 'replace', fail_once):
            await self.hub.teardown(stream)
        self.returned(1, 1)
        self.assertEqual(self.monitors, [])
        self.assertEqual(writes, [{}, {}])
        self.assertEqual(self.journal(), {})

    async def test_failed_journal_writes_do_not_stop_cleanup(self):
        stream = self.stream(1, 2)
        self.clients['0xa2'] = dict(address='0xa2', monitor=1, workspace={'id': 71}, fullscreen=2)
        with unittest.mock.patch.object(os, 'replace', side_effect=OSError('full')):
            await self.hub.teardown(stream)
        self.returned(1, 2)
        self.assertEqual(self.clients['0xa2']['workspace']['id'], 4)
        self.assertEqual(self.monitors, [])
        self.assertFalse(self.hub.journal_ready)
        await self.restart()
        self.assertEqual(self.journal(), {})

    async def test_restart_after_release_keeps_the_chosen_workspace(self):
        self.home['name'] = 'DP-1'
        self.monitors.append(self.home)
        self.stream(1, 1)
        self.clients['0xa1'].update(monitor=0, workspace={'id': 7})
        self.hub.local.state = dict(clients=list(self.clients.values()), monitors=self.monitors)
        self.hub.check_streams()
        await self.restart()
        self.assertEqual(self.clients['0xa1']['workspace']['id'], 7)
        self.assertEqual(self.clients['0xa1']['fullscreen'], 1)
        self.assertEqual(self.journal(), {})

    async def test_invalid_journal_blocks_the_next_stream_without_replacement(self):
        with open(self.hub.journal_path(), 'w') as f:
            f.write('{')
        await self.restart()
        sub = unittest.mock.Mock(host='viewer', ip='viewer')
        await self.hub.serve_stream(sub, Streams.REQUEST)
        self.assertFalse(json.loads(sub.push.call_args.args[0])['ok'])
        with open(self.hub.journal_path()) as f:
            self.assertEqual(f.read(), '{')

    async def test_two_headless_returns_wait_for_the_last_output(self):
        first, second = self.stream(1, 2), self.stream(2, 1)
        with unittest.mock.patch.object(asyncio, 'sleep') as sleep:
            await self.hub.teardown(first)
            sleep.assert_not_awaited()
        self.assertEqual(set(self.journal()), {'0xa1', '0xa2'})
        self.assertEqual(self.monitors, [{'id': 2, 'name': 'SD-2'}])
        await self.hub.teardown(second)
        self.returned(1, 2)
        self.returned(2, 1)
        self.assertEqual(self.journal(), {})

    async def test_restart_returns_a_headless_window_after_output_removal(self):
        self.stream(1, 2)
        delayed = True

        async def request(command):
            nonlocal delayed
            if command == 'j/monitors all' and not self.monitors and delayed:
                delayed = False
                return []
            return await self.request(command)

        self.hub.local.request = request
        await self.restart()
        self.assertFalse(delayed)
        self.returned(1, 2)
        self.assertEqual(self.journal(), {})

    async def test_failed_return_survives_until_verified(self):
        for command in (['move', '0xa1', '4', 'DP-1'], ['fullscreen', '0xa1', 'maximize']):
            with self.subTest(command=command):
                self.home['name'] = 'DP-1'
                self.monitors = [self.home]
                self.failure = command
                await self.hub.teardown(self.stream(1, 1))
                self.assertIn('0xa1', self.journal())
                self.failure = None
                await self.restart()
                self.returned(1, 1)
                self.assertEqual(self.journal(), {})

    async def test_success_without_a_move_or_mode_change_keeps_the_record(self):
        for ignored in ('move', 'maximize'):
            with self.subTest(ignored=ignored):
                async def ignore_command(argv):
                    if ignored in argv:
                        return True, ''
                    return await self.action(argv)

                self.hub.run_action = ignore_command
                await self.hub.teardown(self.stream(1, 1))
                self.assertIn('0xa1', self.journal())
                self.hub.run_action = self.action
                await self.restart()
                self.returned(1, 1)

    async def test_next_request_retries_a_startup_timeout(self):
        self.hub.local.request = unittest.mock.AsyncMock(side_effect=TimeoutError)
        await self.restart()
        self.assertFalse(self.hub.journal_ready)
        self.hub.local.request = self.request
        self.hub.local.state = Streams.STATE
        self.clients['0xa1'] = dict(Streams.STATE['clients'][0], fullscreen=0)

        async def prepare(stream, ip):
            if not self.hub.save_journal():
                raise ValueError('stream setup failed')

        self.hub.prepare = prepare
        sub = unittest.mock.Mock(host='viewer', ip='viewer')
        await self.hub.serve_stream(sub, Streams.REQUEST)
        self.assertTrue(json.loads(sub.push.call_args.args[0])['ok'])


FAKE_HELPER = r"""
import json, os, sys
path = os.environ['FAKE_HYPR_STATE']
state = json.load(open(path)) if os.path.exists(path) else {'outputs': {}, 'moves': {}}
op = sys.argv[1]
if op == 'output-create':
    state['outputs'][sys.argv[2]] = {'width': 1920, 'height': 1080}
elif op == 'output-mode':
    state['outputs'][sys.argv[2]] = {'width': int(sys.argv[3]), 'height': int(sys.argv[4])}
elif op == 'output-remove':
    state['outputs'].pop(sys.argv[2], None)
elif op == 'move':
    state['moves'][sys.argv[2]] = [sys.argv[3], sys.argv[4]]
elif op == 'fullscreen':
    state.setdefault('modes', {})[sys.argv[2]] = {'unset': 0, 'maximize': 1, 'set': 2}[sys.argv[3]]
elif op == 'launch':
    address = '0xc%d' % (len(state.get('launched', [])) + 1)
    state.setdefault('launched', []).append([address, sys.argv[2], sys.argv[3]])
    print(address)
json.dump(state, open(path, 'w'))
"""

FAKE_BUSCTL = r"""#!/usr/bin/env python3
import json, os, sys
args = [a for a in sys.argv[1:] if not a.startswith('--')]
name = 'org.mpris.MediaPlayer2.fake'
home = os.environ['HOME']
if 'ListNames' in args:
    print(json.dumps({'type': 'as', 'data': [[name] if os.path.exists(os.path.join(home, 'player')) else []]}))
elif 'GetConnectionUnixProcessID' in args:
    print(json.dumps({'type': 'u', 'data': [4242]}))
elif 'GetAll' in args:
    print(json.dumps({'type': 'a{sv}', 'data': [{
        'PlaybackStatus': {'type': 's', 'data': 'Playing'}, 'CanPause': {'type': 'b', 'data': True},
        'Metadata': {'type': 'a{sv}', 'data': {'xesam:title': {'type': 's', 'data': 'Song'}}}}]}))
elif 'PlayPause' in args:
    with open(os.path.join(home, 'toggled'), 'a') as f:
        f.write(args[1] + '\n')
"""

FAKE_STREAMER = r"""#!/usr/bin/env python3
import json, os, signal, socket, struct, sys, time
mode = sys.argv[1]
args = dict(zip(sys.argv[2::2], sys.argv[3::2]))
log = open(os.environ['FAKE_STREAM_LOG'], 'a')
if mode == 'view':
    s = socket.socket(); s.bind((args['--bind'], 0)); s.listen(1)
    print(json.dumps({'event': 'port', 'port': s.getsockname()[1]}), flush=True)
    s.settimeout(10)
    c, addr = s.accept()
    kind, size = struct.unpack('<cI', c.recv(5))
    token = c.recv(size).decode()
    log.write('viewer accepted %s %s\n' % (addr[0], 'token ok' if token == args['--token'] else 'bad token')); log.flush()
    while not os.path.exists(os.environ['FAKE_STREAM_CLOSE']):
        time.sleep(0.05)
    log.write('viewer closed\n')
else:
    c = socket.create_connection((args['--host'], int(args['--port'])), source_address=(args['--source'], 0))
    payload = args['--token'].encode()
    c.sendall(struct.pack('<cI', b'H', len(payload)) + payload)
    log.write('sender %s %s\n' % (args['--address'], args['--output'])); log.flush()
    print(json.dumps({'event': 'stats', 'frames': 60}), flush=True)
    c.settimeout(None)

    def done(*_):
        log.write('sender done\n'); log.flush()
        os._exit(0)
    signal.signal(signal.SIGTERM, done)
    c.recv(1)
    done()
"""


class NativeBuild(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.join(self.tmp.name, 'native')
        self.cache = os.path.join(self.tmp.name, 'cache')
        os.makedirs(os.path.join(self.root, 'src'))
        self.write('src/main.c', 'one')
        self.write('Makefile', 'OUT ?= build\n$(OUT)/sd-stream:\n\tmkdir -p $(OUT)\n\tprintf "#!/bin/sh\\n" > $@\n\tchmod +x $@\n')

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name, text):
        with open(os.path.join(self.root, name), 'w') as f:
            f.write(text)

    def ready(self):
        return asyncio.run(link.Streamer('', self.root, self.cache).ready())

    def test_builds_once_per_source_and_drops_old_builds(self):
        first = self.ready()
        self.assertTrue(os.access(first, os.X_OK))
        self.assertTrue(first.startswith(os.path.join(self.cache, 'native')))
        self.assertEqual(self.ready(), first)
        self.write('src/main.c', 'two')
        second = self.ready()
        self.assertNotEqual(second, first)
        self.assertFalse(os.path.exists(os.path.dirname(first)))
        self.assertEqual(os.listdir(os.path.join(self.cache, 'native')), [os.path.basename(os.path.dirname(second))])

    def test_build_dirs_inside_the_source_are_ignored(self):
        first = self.ready()
        os.makedirs(os.path.join(self.root, 'build'))
        self.write('build/leftover.o', 'x')
        self.assertEqual(self.ready(), first)

    def test_failed_build_is_reported(self):
        self.write('Makefile', 'all:\n\tfalse\n')
        with self.assertRaisesRegex(ValueError, 'stream build failed'):
            self.ready()
        self.assertFalse(glob.glob(os.path.join(self.cache, 'native', '*')))

    def test_override_skips_the_build(self):
        self.assertEqual(asyncio.run(link.Streamer('/bin/true', self.root, self.cache).ready()), '/bin/true')
        self.assertFalse(os.path.exists(self.cache))


class Hypr:
    def __init__(self, runtime, signature, clients):
        self.dir = os.path.join(runtime, 'hypr', signature)
        os.makedirs(self.dir)
        self.data = {'j/clients': clients, 'j/monitors all': [
            {'id': 0, 'name': 'DP-1', 'width': 2560, 'height': 1440, 'x': 0, 'y': 0, 'focused': True,
             'activeWorkspace': {'id': 1, 'name': '1'}, 'specialWorkspace': {'id': 0, 'name': ''}}],
            'j/workspaces': [{'id': 1, 'name': '1', 'monitor': 'DP-1', 'monitorID': 0, 'windows': len(clients)}]}
        self.listeners = []
        hypr = self
        self.state_file = os.path.join(runtime, 'fake-hypr.json')

        class Request(socketserver.BaseRequestHandler):
            def handle(self):
                command = self.request.recv(4096).decode()
                if command:
                    self.request.sendall(json.dumps(hypr.answer(command)).encode())

        class Events(socketserver.BaseRequestHandler):
            def handle(self):
                hypr.listeners.append(self.request)
                while not hypr.closed:
                    time.sleep(0.05)

        self.closed = False
        self.servers = [socketserver.ThreadingUnixStreamServer(os.path.join(self.dir, '.socket.sock'), Request),
                        socketserver.ThreadingUnixStreamServer(os.path.join(self.dir, '.socket2.sock'), Events)]
        for server in self.servers:
            server.daemon_threads = True
            threading.Thread(target=server.serve_forever, daemon=True).start()

    def answer(self, command):
        data = json.loads(json.dumps(self.data.get(command, [])))
        try:
            with open(self.state_file) as f:
                extra = json.load(f)
        except (OSError, ValueError):
            return data
        if command == 'j/monitors all':
            if extra['outputs']:
                data = [m for m in data if m['name'] != 'FALLBACK']
            for n, (name, mode) in enumerate(sorted(extra['outputs'].items())):
                data.append({'id': 10 + n, 'name': name, 'width': mode['width'], 'height': mode['height'],
                             'activeWorkspace': {'id': 71 + n, 'name': str(71 + n)},
                             'specialWorkspace': {'id': 0, 'name': ''}})
        if command == 'j/clients':
            names = {m['name']: m['id'] for m in self.answer('j/monitors all')}
            for address, app, target in extra.get('launched', []):
                data.append({'address': address, 'mapped': True, 'class': app, 'title': app, 'monitor': 0, 'fullscreen': 0,
                             'workspace': {'id': int(target), 'name': target}, 'at': [0, 0], 'size': [800, 600]})
            for client in data:
                client['fullscreen'] = extra.get('modes', {}).get(client['address'], client.get('fullscreen'))
                move = extra['moves'].get(client['address'])
                if move:
                    client['workspace'] = {'id': int(move[0]), 'name': move[0]}
                    client['monitor'] = names.get(move[1], 0)
        return data

    def emit(self, event):
        for s in list(self.listeners):
            try:
                s.sendall(event.encode() + b'\n')
            except OSError:
                pass

    def close(self):
        self.closed = True
        for server in self.servers:
            server.shutdown()
            server.server_close()


def pickle_string(text):
    raw = text.encode()
    return struct.pack('<i', len(raw)) + raw + b'\0' * (-len(raw) % 4)


def pickle_string16(text):
    raw = text.encode('utf-16-le')
    return struct.pack('<i', len(text)) + raw + b'\0' * (-len(raw) % 4)


def browser_profile(home, url, title, icon):
    profile = os.path.join(home, '.config', 'BraveSoftware', 'Brave-Browser', 'Default')
    os.makedirs(os.path.join(profile, 'Sessions'))
    records = [bytes([0]) + struct.pack('<ii', 1, 1),
               bytes([6]) + struct.pack('<iii', 0, 1, 0) + pickle_string(url) + pickle_string16(title)]
    with open(os.path.join(profile, 'Sessions', 'Session_1'), 'wb') as f:
        f.write(b'SNSS' + struct.pack('<i', 3))
        for r in records:
            f.write(struct.pack('<H', len(r)) + r)
    db = sqlite3.connect(os.path.join(profile, 'Favicons'))
    db.execute('CREATE TABLE icon_mapping (page_url TEXT, icon_id INTEGER)')
    db.execute('CREATE TABLE favicon_bitmaps (icon_id INTEGER, image_data BLOB, width INTEGER)')
    db.execute('INSERT INTO icon_mapping VALUES (?, 1)', (url,))
    db.execute('INSERT INTO favicon_bitmaps VALUES (1, ?, 16)', (icon,))
    db.commit()
    db.close()


class Daemon:
    def __init__(self, root, name, ip, port, peer_ip, extra_peers=(), control=True):
        self.home = os.path.join(root, name)
        self.runtime = os.path.join(self.home, 'run')
        os.makedirs(self.runtime)
        bin_dir = os.path.join(root, 'bin')
        self.status_file = os.path.join(self.home, 'status.json')
        with open(self.status_file, 'w') as f:
            json.dump(status(ip, 1, name, [(peer_ip, 1, 'peer', True, 'linux'), *extra_peers]), f)
        env = dict(os.environ, HOME=self.home, XDG_RUNTIME_DIR=self.runtime, HYPRLAND_INSTANCE_SIGNATURE='sig',
                   XDG_CACHE_HOME=os.path.join(self.home, 'cache'), XDG_CONFIG_HOME=os.path.join(self.home, '.config'),
                   PATH=bin_dir + os.pathsep + os.environ['PATH'], FAKE_TAILSCALE=self.status_file,
                   FAKE_HYPR_STATE=os.path.join(self.runtime, 'fake-hypr.json'),
                   FAKE_STREAM_LOG=os.path.join(root, 'stream.log'), FAKE_STREAM_CLOSE=os.path.join(root, 'close'),
                   XDG_DATA_HOME=os.path.join(self.home, 'share'), XDG_DATA_DIRS=os.path.join(self.home, 'none'),
                   OMARCHY_PATH=os.path.join(self.home, 'omarchy'))
        os.makedirs(os.path.join(self.home, 'share', 'applications'))
        with open(os.path.join(self.home, 'share', 'applications', 'calc.desktop'), 'w') as f:
            f.write('[Desktop Entry]\nType=Application\nName=Calculator %s\nExec=calc\nIcon=calc\n' % name)
        self.env = env
        self.port = port
        self.control = control
        self.actions = os.path.join(self.home, 'actions.txt')
        self.action_script = os.path.join(self.home, 'action.sh')
        with open(self.action_script, 'w') as f:
            f.write('printf "%%s\\n" "$*" >> %s\n[ "$1" != close ] || [ "$2" != 0xb2 ] || { echo "dispatch failed: busy" >&2; exit 1; }\n'
                    'exec %s %s "$@"\n' % (self.actions, sys.executable, os.path.join(root, 'fake_helper.py')))
        self.proc = None
        self.lines = queue.Queue()

    def start(self):
        self.log = open(os.path.join(self.home, 'link.log'), 'w')
        self.proc = subprocess.Popen([sys.executable, os.path.join(PLUGIN, 'link.py'), '--port', str(self.port),
                                      '--action', self.action_script, '--state', os.path.join(self.home, 'state'),
                                      '--streamer', os.path.join(os.path.dirname(self.home), 'fake_streamer.py'),
                                      '--control' if self.control else '--no-control'],
                                     env=self.env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=self.log)
        threading.Thread(target=self.read, daemon=True).start()
        self.proc.stdin.write(b'visible 1\n')
        self.proc.stdin.flush()

    def read(self):
        for line in self.proc.stdout:
            self.lines.put(json.loads(line))

    def wait(self, predicate, timeout=8.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                view = self.lines.get(timeout=max(0.01, deadline - time.monotonic()))
            except queue.Empty:
                break
            if predicate(view):
                return view
        raise AssertionError('timed out; log: ' + open(os.path.join(self.home, 'link.log')).read())

    def send(self, line):
        self.proc.stdin.write(line.encode() + b'\n')
        self.proc.stdin.flush()

    def act(self, **message):
        self.send('act ' + json.dumps(message))
        return self.wait(lambda v: v.get('t') == 'result' and v.get('id') == message['id'])

    def ran(self):
        try:
            with open(self.actions) as f:
                return f.read().split('\n')[:-1]
        except FileNotFoundError:
            return []

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
        if self.proc:
            for stream in (self.proc.stdin, self.proc.stdout, self.log):
                try:
                    stream.close()
                except (OSError, ValueError):
                    pass


def peer(view, ip):
    return next((p for p in view.get('peers', []) if p['ip'] == ip), None)


def titles(p):
    return [c['title'] for c in (p or {}).get('state', {}).get('clients', [])] if p and p.get('state') else []


class Mesh(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = self.tmp.name
        os.makedirs(os.path.join(root, 'bin'))
        self.root = root
        for name, body in (('fake_helper.py', FAKE_HELPER), ('fake_streamer.py', FAKE_STREAMER)):
            with open(os.path.join(root, name), 'w') as f:
                f.write(body)
            os.chmod(os.path.join(root, name), 0o755)
        with open(os.path.join(root, 'bin', 'busctl'), 'w') as f:
            f.write(FAKE_BUSCTL)
        os.chmod(os.path.join(root, 'bin', 'busctl'), 0o755)
        for name, body in (('tailscale', 'exec cat "$FAKE_TAILSCALE"'),):
            fake = os.path.join(root, 'bin', name)
            with open(fake, 'w') as f:
                f.write('#!/bin/sh\n' + body + '\n')
            os.chmod(fake, 0o755)
        with socket.socket() as s:
            s.bind(('127.0.0.1', 0))
            port = s.getsockname()[1]
        client = {'address': '0xb1', 'mapped': True, 'class': 'kitty', 'title': 'B-one', 'fullscreen': 0,
                  'workspace': {'id': 1, 'name': '1'}, 'monitor': 0, 'at': [0, 0], 'focusHistoryID': 0}
        browser = dict(client, address='0xb2', pid=4242, **{'class': 'brave-browser', 'title': 'Docs - Brave'})
        self.a = Daemon(root, 'a', '127.0.0.1', port, '127.0.0.2', [('127.0.0.3', 2, 'stranger', True, 'linux')])
        self.b = Daemon(root, 'b', '127.0.0.2', port, '127.0.0.1')
        self.hypr_a = Hypr(self.a.runtime, 'sig', [dict(client, address='0xa1', title='A-one')])
        self.hypr_b = Hypr(self.b.runtime, 'sig', [client, browser])
        self.icon = b'\x89PNG fake icon bytes'
        browser_profile(self.b.home, 'https://docs.example/', 'Docs', self.icon)

    def tearDown(self):
        self.a.stop()
        self.b.stop()
        self.hypr_a.close()
        self.hypr_b.close()
        self.tmp.cleanup()

    def test_devices_see_each_other_live(self):
        self.a.start()
        self.b.start()
        view = self.a.wait(lambda v: 'B-one' in titles(peer(v, '127.0.0.2')))
        self.assertEqual(peer(view, '127.0.0.2')['status'], 'connected')
        self.b.wait(lambda v: 'A-one' in titles(peer(v, '127.0.0.1')))

        self.hypr_b.data['j/clients'][0]['title'] = 'B-two'
        start = time.monotonic()
        self.hypr_b.emit('windowtitlev2>>b1,B-two')
        self.a.wait(lambda v: 'B-two' in titles(peer(v, '127.0.0.2')), timeout=2)
        self.assertLess(time.monotonic() - start, 1.0)

        def icon_ready(v):
            p = peer(v, '127.0.0.2')
            tabs = [t for s in (p['state'] or {}).get('tabs', []) for t in s['tabs']] if p and p['state'] else []
            return bool(tabs) and bool(tabs[0]['icon'])
        view = self.a.wait(icon_ready)
        tab = peer(view, '127.0.0.2')['state']['tabs'][0]['tabs'][0]
        self.assertEqual(tab['title'], 'Docs')
        with open(tab['icon'], 'rb') as f:
            self.assertEqual(f.read(), self.icon)

        view = self.a.wait(lambda v: peer(v, '127.0.0.2')['rtt'] is not None, timeout=5)
        self.assertLess(peer(view, '127.0.0.2')['rtt'], 200)
        self.assertEqual(view['local']['watchers'], ['peer'])

        self.b.proc.stdin.close()
        self.b.proc.wait(timeout=5)
        view = self.a.wait(lambda v: peer(v, '127.0.0.2')['status'] != 'connected', timeout=10)
        self.assertTrue(peer(view, '127.0.0.2')['stale'])

    def test_actions_run_only_validated_commands(self):
        self.a.start()
        self.b.start()
        self.a.wait(lambda v: 'B-one' in titles(peer(v, '127.0.0.2')))
        self.assertTrue(peer(self.a.wait(lambda v: 't' in v and v['t'] == 'peers'), '127.0.0.2')['control'])
        result = self.a.act(device='127.0.0.2', id=1, op='move', address='0xb1', target='4')
        self.assertTrue(result['ok'], result)
        result = self.a.act(device='127.0.0.2', id=2, op='close', address='0xdead')
        self.assertEqual((result['ok'], result['error']), (False, 'unknown window'))
        result = self.a.act(device='127.0.0.2', id=3, op='close', address='0xb2')
        self.assertEqual((result['ok'], result['error']), (False, 'dispatch failed: busy'))
        result = self.a.act(device='127.0.0.9', id=4, op='close', address='0xb1')
        self.assertEqual((result['ok'], result['error']), (False, 'unknown device'))
        self.assertEqual(self.b.ran(), ['move 0xb1 4 DP-1', 'close 0xb2'])
        view = self.b.wait(lambda v: v.get('t') == 'peers' and v['local']['actionsRefused'] == 2)
        self.assertEqual(view['local']['actionsServed'], 1)

    def test_media_reaches_the_other_device_and_plays_or_pauses_there(self):
        open(os.path.join(self.b.home, 'player'), 'w').close()
        self.a.start()
        self.b.start()
        view = self.a.wait(lambda v: bool(((peer(v, '127.0.0.2') or {}).get('state') or {}).get('media')))
        self.assertEqual(peer(view, '127.0.0.2')['state']['media'], [
            {'player': 'org.mpris.MediaPlayer2.fake', 'status': 'Playing', 'title': 'Song', 'artist': '', 'control': True,
             'addresses': ['0xb2']}])
        self.assertNotIn('pid', peer(view, '127.0.0.2')['state']['clients'][1])
        result = self.a.act(device='127.0.0.2', id=1, op='media', player='org.mpris.MediaPlayer2.other')
        self.assertEqual((result['ok'], result['error']), (False, 'unknown player'))
        result = self.a.act(device='127.0.0.2', id=2, op='media', player='org.mpris.MediaPlayer2.fake')
        self.assertTrue(result['ok'], result)
        with open(os.path.join(self.b.home, 'toggled')) as f:
            self.assertEqual(f.read(), 'org.mpris.MediaPlayer2.fake\n')

    def test_apps_of_the_other_device_arrive_and_launch_there(self):
        self.a.start()
        self.b.start()
        listed = self.a.wait(lambda v: v.get('t') == 'apps' and v.get('device') == '127.0.0.2')
        self.assertEqual(listed['apps'], [{'id': 'calc', 'name': 'Calculator b', 'generic': '', 'keywords': '',
                                           'icon': 'calc'}])
        self.a.wait(lambda v: 'B-one' in titles(peer(v, '127.0.0.2')))
        self.a.send('launch ' + json.dumps({'device': '127.0.0.2', 'id': 5, 'app': 'calc', 'target': '4',
                                            'monitor': 'DP-1'}))
        result = self.a.wait(lambda v: v.get('t') == 'result' and v.get('id') == 5)
        self.assertTrue(result['ok'], result)
        self.a.send('launch ' + json.dumps({'device': '127.0.0.2', 'id': 6, 'app': 'evil;rm', 'target': '4',
                                            'monitor': 'DP-1'}))
        result = self.a.wait(lambda v: v.get('t') == 'result' and v.get('id') == 6)
        self.assertEqual((result['ok'], result['error']), (False, 'unknown app'))
        self.assertEqual(self.b.ran(), ['launch calc 4 DP-1 silent calc'])
        self.a.wait(lambda v: 'calc' in titles(peer(v, '127.0.0.2')))

    def test_launch_and_show_streams_the_new_window(self):
        self.a.start()
        self.b.start()
        self.a.wait(lambda v: 'B-one' in titles(peer(v, '127.0.0.2')))
        self.a.send('launch ' + json.dumps({'device': '127.0.0.2', 'id': 8, 'app': 'calc', 'target': '4',
                                            'monitor': 'DP-1', 'show': True}))
        result = self.a.wait(lambda v: v.get('t') == 'result' and v.get('id') == 8)
        self.assertTrue(result['ok'], result)
        self.until(lambda: 'sender 0xc1 SD-1' in self.stream_log())
        self.assertEqual(self.b.ran()[:2], ['launch calc 4 DP-1 silent calc', 'output-create SD-1'])
        open(os.path.join(self.root, 'close'), 'w').close()
        self.until(lambda: 'output-remove SD-1' in self.b.ran())

    def stream_log(self):
        try:
            with open(os.path.join(self.root, 'stream.log')) as f:
                return f.read().split('\n')[:-1]
        except FileNotFoundError:
            return []

    def until(self, predicate, timeout=8.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return True
            time.sleep(0.05)
        raise AssertionError('timed out: %s %s' % (self.b.ran(), self.stream_log()))

    def test_show_here_streams_and_restores_the_window(self):
        self.a.start()
        self.b.start()
        self.a.wait(lambda v: 'B-one' in titles(peer(v, '127.0.0.2')))
        self.a.send('show ' + json.dumps({'device': '127.0.0.2', 'id': 7, 'address': '0xb1'}))
        result = self.a.wait(lambda v: v.get('t') == 'result' and v.get('id') == 7)
        self.assertTrue(result['ok'], result)
        self.assertEqual(self.b.ran(), ['output-create SD-1', 'output-mode SD-1 1280 800 1 40000 30000',
                                        'move 0xb1 71 SD-1', 'fullscreen 0xb1 set', 'focus-monitor DP-1'])
        self.until(lambda: 'sender 0xb1 SD-1' in self.stream_log())
        self.assertIn('viewer accepted 127.0.0.2 token ok', self.stream_log())
        open(os.path.join(self.root, 'close'), 'w').close()
        self.until(lambda: len(self.b.ran()) >= 9)
        self.assertEqual(self.b.ran()[5:], ['fullscreen 0xb1 unset', 'move 0xb1 1 DP-1', 'output-remove SD-1',
                                            'focus-monitor DP-1'])
        self.until(lambda: 'sender done' in self.stream_log())

    def test_show_here_restores_the_window_on_a_device_without_monitor(self):
        self.hypr_b.data['j/clients'][0]['fullscreen'] = 2
        self.hypr_b.data['j/monitors all'][0]['name'] = 'FALLBACK'
        self.hypr_b.data['j/workspaces'][0]['monitor'] = 'FALLBACK'
        self.a.start()
        self.b.start()
        self.a.wait(lambda v: 'B-one' in titles(peer(v, '127.0.0.2')))
        self.a.send('show ' + json.dumps({'device': '127.0.0.2', 'id': 7, 'address': '0xb1'}))
        self.assertTrue(self.a.wait(lambda v: v.get('t') == 'result' and v.get('id') == 7)['ok'])
        self.assertEqual(self.b.ran(), ['output-create SD-1', 'output-mode SD-1 1280 800 1 40000 30000',
                                        'move 0xb1 71 SD-1', 'fullscreen 0xb1 set'])
        self.until(lambda: 'sender 0xb1 SD-1' in self.stream_log())
        open(os.path.join(self.root, 'close'), 'w').close()
        self.until(lambda: len(self.b.ran()) >= 9)
        self.assertEqual(self.b.ran()[4:], ['output-remove SD-1', 'fullscreen 0xb1 unset', 'move 0xb1 1 FALLBACK', 'fullscreen 0xb1 set',
                                            'focus-monitor FALLBACK'])

    def test_windows_opened_inside_a_stream_follow_it(self):
        self.a.start()
        self.b.start()
        self.a.wait(lambda v: 'B-one' in titles(peer(v, '127.0.0.2')))
        self.a.send('show ' + json.dumps({'device': '127.0.0.2', 'id': 7, 'address': '0xb1'}))
        self.assertTrue(self.a.wait(lambda v: v.get('t') == 'result' and v.get('id') == 7)['ok'])
        self.until(lambda: 'sender 0xb1 SD-1' in self.stream_log())
        dialog = dict(self.hypr_b.data['j/clients'][0], address='0xb3', title='Settings', monitor=10,
                      workspace={'id': 71, 'name': '71'}, size=[900, 600])
        self.hypr_b.data['j/clients'].append(dialog)
        self.hypr_b.emit('openwindow>>b3,71,kitty,Settings')
        self.until(lambda: 'sender 0xb3 SD-2' in self.stream_log())
        self.assertEqual(self.b.ran()[5:], ['output-create SD-2', 'output-mode SD-2 896 600 1 50000 30000',
                                            'move 0xb3 72 SD-2', 'fullscreen 0xb3 set', 'fullscreen 0xb1 set',
                                            'focus-monitor DP-1'])
        view = self.a.wait(lambda v: v.get('t') == 'peers' and len(v['local']['showing']) == 2)
        self.assertEqual(len({s['host'] for s in view['local']['showing']}), 1)
        open(os.path.join(self.root, 'close'), 'w').close()
        self.until(lambda: self.b.ran().count('output-remove SD-1') and self.b.ran().count('output-remove SD-2'))
        tail = self.b.ran()[11:]
        self.assertIn('move 0xb1 1 DP-1', tail)
        self.assertIn('move 0xb3 1 DP-1', tail)

    def test_windows_left_on_a_stream_screen_go_back_with_it(self):
        self.a.start()
        self.b.start()
        self.a.wait(lambda v: 'B-one' in titles(peer(v, '127.0.0.2')))
        self.a.send('show ' + json.dumps({'device': '127.0.0.2', 'id': 7, 'address': '0xb1'}))
        self.assertTrue(self.a.wait(lambda v: v.get('t') == 'result' and v.get('id') == 7)['ok'])
        self.until(lambda: 'sender 0xb1 SD-1' in self.stream_log())
        self.hypr_b.data['j/clients'].append(dict(self.hypr_b.data['j/clients'][0], address='0xb4', monitor=10,
                                                  workspace={'id': 71, 'name': '71'}))
        open(os.path.join(self.root, 'close'), 'w').close()
        self.until(lambda: len(self.b.ran()) >= 11)
        self.assertEqual(self.b.ran()[5:], ['fullscreen 0xb1 unset', 'move 0xb1 1 DP-1', 'fullscreen 0xb4 unset',
                                            'move 0xb4 1 DP-1', 'output-remove SD-1', 'focus-monitor DP-1'])

    def test_leftover_streams_are_restored_on_start(self):
        self.hypr_b.data['j/monitors all'].append(
            {'id': 7, 'name': 'SD-1', 'width': 1280, 'height': 800, 'x': 40000, 'y': 30000, 'focused': False,
             'activeWorkspace': {'id': 71, 'name': '71'}, 'specialWorkspace': {'id': 0, 'name': ''}})
        self.hypr_b.data['j/clients'][0].update(monitor=7, workspace={'id': 71, 'name': '71'})
        os.makedirs(os.path.join(self.b.home, 'state'))
        with open(os.path.join(self.b.home, 'state', 'streams.json'), 'w') as f:
            json.dump({'0xb1': {'output': 'SD-1', 'target': '4', 'monitor': 'DP-1', 'focused': 'DP-1'}}, f)
        self.b.start()
        self.until(lambda: 'focus-monitor DP-1' in self.b.ran())
        self.assertEqual(self.b.ran()[:4], ['fullscreen 0xb1 unset', 'move 0xb1 4 DP-1', 'output-remove SD-1',
                                            'focus-monitor DP-1'])
        journal = os.path.join(self.b.home, 'state', 'streams.json')
        def empty():
            with open(journal) as f:
                return json.load(f) == {}
        self.until(empty)

    def test_stream_requests_are_validated(self):
        self.a.start()
        self.b.start()
        self.a.wait(lambda v: 'B-one' in titles(peer(v, '127.0.0.2')))
        result = self.a.act(device='127.0.0.2', id=9, op='stream', address='0xb1', port=80, token='ab' * 16,
                            width=1280, height=800, scale=1)
        self.assertEqual((result['ok'], result['error']), (False, 'invalid port'))
        self.assertEqual(self.b.ran(), [])

    def test_control_off_refuses_every_action(self):
        self.b.control = False
        self.a.start()
        self.b.start()
        self.a.wait(lambda v: 'B-one' in titles(peer(v, '127.0.0.2')))
        result = self.a.act(device='127.0.0.2', id=1, op='close', address='0xb1')
        self.assertEqual((result['ok'], result['error']), (False, 'control off'))
        self.assertEqual(self.b.ran(), [])

    def test_strangers_get_no_data(self):
        self.a.start()
        self.a.wait(lambda v: v['local']['listening'])
        with socket.socket() as s:
            s.bind(('127.0.0.3', 0))
            s.settimeout(3)
            s.connect(('127.0.0.1', self.a.port))
            self.assertEqual(s.recv(100), b'')


class Hardening(unittest.TestCase):
    def hub(self, ip):
        class Writer:
            closed = False

            def __init__(self):
                self.transport = self

            def abort(self):
                self.closed = True

        class Sub:
            def __init__(self):
                self.ip, self.writer = '100.1.1.2', Writer()
        hub = object.__new__(link.Hub)
        hub.identity_ready = asyncio.Event()
        sub = Sub()
        hub.subscribers = {sub}
        hub.shown = {}
        hub.streams = {'0x1': {'settled': True, 'viewer_ip': '100.1.1.2'}}
        hub.torn = []

        async def teardown(stream):
            hub.torn.append(stream['viewer_ip'])
        hub.teardown = teardown
        return hub, sub

    def identity(self, ip, user):
        return {'ip': ip, 'user': 7, 'host': 'me', 'peers': {'100.1.1.2': {'host': 'b', 'user': user, 'online': True, 'os': 'linux'}}}

    def test_lost_address_or_changed_owner_drops_open_connections(self):
        for ip, user, kept in (('100.1.1.1', 7, True), ('100.1.1.1', 8, False), (None, 7, False)):
            hub, sub = self.hub(ip)
            hub.identity_ready.set()

            async def change():
                hub.use_identity(self.identity(ip, user))
                await asyncio.sleep(0)
            asyncio.run(change())
            self.assertEqual(hub.torn, [] if kept else ['100.1.1.2'])
            self.assertEqual((sub in hub.subscribers, sub.writer.closed), (kept, not kept))
            self.assertEqual(hub.identity_ready.is_set(), ip is not None)

    def test_bad_tabs_of_a_peer_are_dropped(self):
        self.assertEqual(link.plain_sessions([1, {'tabs': 2}, {'tabs': [3, {'icon': 4}]}]), [{'tabs': []}, {'tabs': [{'icon': 4}]}])
        self.assertEqual(link.plain_sessions('x'), [])

    def test_all_icons_are_asked_for_in_batches(self):
        peer = object.__new__(link.Peer)
        peer.asked, peer.icon_dir, peer.icon_queue = set(), '/nonexistent', []
        idents = ['%020x' % n for n in range(link.MAX_ICON_REQUEST + 1)]
        peer.state = {'tabs': [{'tabs': [{'icon': i} for i in idents]}]}
        sent = []

        class Writer:
            def write(self, data):
                sent.append(json.loads(data)['ids'])
        peer.queue_icons()
        for _ in range(3):
            peer.request_icons(Writer())
        peer.queue_icons()
        self.assertEqual(peer.icon_queue, [])
        self.assertEqual([len(s) for s in sent], [link.MAX_ICON_REQUEST, 1])

    def test_saved_monitor_values_are_checked(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location('monitor_action', os.path.join(os.path.dirname(link.__file__), 'monitor-action.py'))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        good = {'mode': '2560x1440@59.95', 'position': '-10x0', 'scale': 1.25, 'transform': 0}
        self.assertEqual(module.clean(dict(good, **{'[os.exit()]': 1})), good)
        self.assertEqual(module.clean({'mode': 'x', 'position': '1', 'scale': True, 'transform': 9}), {})

    def test_web_app_never_claims_an_existing_browser(self):
        with open(os.path.join(PLUGIN, 'window-action.sh')) as f:
            text = f.read()
        body = text[text.index('class_match='):text.index('launch_app() {')]
        script = """hyprctl() { printf '%s' "$clients"; }
        clients=$1
        """ + body + """launched '["0x2"]' "$2" yes"""
        clients = [{'mapped': True, 'address': '0x2', 'class': 'Chromium'},
                   {'mapped': True, 'address': '0x3', 'class': 'unmatched'}]

        def found(command='chromium --app=https://notes.example/', wm_class='Chromium'):
            fields = {'Exec': command, 'StartupWMClass': wm_class}
            names = ','.join(apps.classes('notes', fields))
            return subprocess.check_output(['bash', '-c', script, 'bash', json.dumps(clients), names], text=True).strip()

        self.assertEqual(found(), '')
        self.assertEqual(found('chromium --app-id=notes'), '')
        self.assertEqual(found('wrapper chromium --app-id=notes'), '')
        self.assertEqual(found('omarchy-launch-webapp'), '')
        self.assertEqual(found('chromium'), '0x2')
        for url in ('HTTPS://notes.example/mail', '%u', 'file:///mail'):
            with self.subTest(url=url):
                self.assertEqual(found('chromium --app=' + url), '')
        clients[0]['class'] = 'chrome-notes.example__calendar-Default'
        clients[1]['class'] = 'Chromium'
        self.assertEqual(found('chromium --app=https://notes.example/mail', 'chrome-notes.example__mail-Default'), '')
        self.assertEqual(found(), '')
        clients[1]['class'] = 'chrome-notes.example__mail-Default'
        self.assertEqual(found('chromium --app=HTTPS://notes.example/mail?view=1'), '0x3')
        self.assertEqual(found('chromium --app=https://notes.example/mai'), '')
        clients[1]['class'] = 'chrome-notes.example__-Default'
        self.assertEqual(found(), '0x3')

    def test_launch_never_takes_a_foreign_window(self):
        with open(os.path.join(os.path.dirname(link.__file__), 'window-action.sh')) as f:
            text = f.read()
        body = text[text.index("class_match="):text.index('launch_app() {')]
        clients = '[{"mapped":true,"address":"0x2","class":"other","focusHistoryID":0}]'

        def found(mode, clients=clients, names='wanted'):
            script = "hyprctl() { printf '%s' '" + clients + "'; }\n" + body + '\nlaunched "[]" "' + names + '" no ' + mode
            return subprocess.run(['bash', '-c', script], capture_output=True, text=True, check=True).stdout.strip()
        self.assertEqual((found('silent'), found('follow')), ('', ''))
        both = clients[:-1] + ',{"mapped":true,"address":"0x3","class":"wanted"}]'
        self.assertEqual(found('follow', both), '0x3')
        web = clients.replace('other', 'chrome-discord.com__channels_@me-Default')
        self.assertEqual((found('silent', web, '*-discord.com__channels_@me'), found('silent', web, '*-discord.com__')), ('0x2', ''))
        other = clients.replace('other', 'chrome-other-example.com__-Default')
        self.assertEqual(found('silent', other, '*-example.com__'), '')

    def test_failing_checks_end_trust_after_a_while(self):
        hub, sub = self.hub('100.1.1.1')
        hub.identity_lock, hub.shown, hub.identity_end = asyncio.Lock(), {}, None

        async def good():
            return self.identity('100.1.1.1', 7)

        async def broken():
            raise TimeoutError

        async def run():
            hub.tailscale = good
            await hub.refresh_identity()
            await asyncio.sleep(0.12)
            await hub.refresh_identity()
            hub.tailscale = broken
            await hub.refresh_identity()
            await asyncio.sleep(0.12)
            held = sub in hub.subscribers
            await asyncio.sleep(0.15)
            return held, sub in hub.subscribers
        with unittest.mock.patch.object(link, 'TRUST_HOLD', 0.2):
            self.assertEqual(asyncio.run(run()), (True, False))

    def test_a_cancelled_stream_is_not_continued(self):
        hub, sub = self.hub('100.1.1.1')
        hub.shown = {}
        hub.use_identity(self.identity('100.1.1.1', 7))
        stream = {'address': '0x5', 'viewer_ip': sub.ip}
        hub.streams = {'0x5': stream}
        hub.require_stream(stream)
        for change in (lambda: stream.update(closing=True), hub.streams.clear):
            stream.pop('closing', None)
            change()
            with self.assertRaisesRegex(ValueError, 'not trusted'):
                hub.require_stream(stream)

    def test_lost_trust_ends_a_stream_in_setup_for_good(self):
        hub, sub = self.hub('100.1.1.1')
        hub.shown = {}
        stream = {'address': '0x5', 'viewer_ip': sub.ip}
        hub.streams = {'0x5': stream}
        for user in (7, 8, 7):
            hub.use_identity(self.identity('100.1.1.1', user))
        self.assertEqual(hub.torn, [])
        with self.assertRaisesRegex(ValueError, 'not trusted'):
            hub.require_stream(stream)

    def test_an_untouched_window_is_left_alone(self):
        hub = object.__new__(link.Hub)
        stream = {'address': '0x5', 'output': 'SD-1'}
        hub.streams, calls = {'0x5': stream}, []
        hub.save_journal = hub.ui_changed = lambda: None

        async def run_action(argv, *rest):
            calls.append(argv)
            return True, ''
        hub.run_action = run_action
        asyncio.run(hub.teardown(stream))
        self.assertEqual((hub.streams, calls), ({}, []))

    def test_a_queued_action_of_a_dropped_device_does_not_run(self):
        hub, sub = self.hub('100.1.1.1')
        hub.shown = {}
        hub.use_identity(self.identity('100.1.1.1', 7))
        hub.require(sub)
        hub.subscribers.clear()
        with self.assertRaisesRegex(ValueError, 'not trusted'):
            hub.require(sub)

    def test_the_launcher_accepts_the_classes_of_web_apps(self):
        with open(os.path.join(os.path.dirname(link.__file__), 'window-action.sh')) as f:
            line = next(row for row in f if row.startswith('class_list() {'))

        def accepted(value):
            return subprocess.run(['bash', '-c', 'usage() { exit 64; }\n' + line + 'class_list "$1"', 'bash', value],
                                  capture_output=True, text=True).stdout
        value = ','.join(apps.classes('Discord', {'Exec': 'omarchy-launch-webapp https://discord.com/channels/@me'}))
        self.assertEqual((accepted(value), accepted('a"b')), (value, ''))

    def test_classes_of_web_apps_and_terminal_tools(self):
        self.assertIn('*-discord.com__channels_@me', apps.classes('Discord', {'Exec': 'omarchy-launch-webapp "https://discord.com/channels/@me"'}))
        self.assertIn('tui.float', apps.classes('Disk Usage', {'Exec': 'xdg-terminal-exec --app-id=TUI.float -e dua'}))


class StreamOwner(unittest.TestCase):
    class Sub:
        def __init__(self, ip):
            self.ip = ip
            self.sent = []

        def push(self, data):
            self.sent.append(json.loads(data))

    def hub(self):
        hub = object.__new__(link.Hub)
        hub.streams = {'0xb1': {'address': '0xb1', 'settled': True, 'closing': False, 'viewer_ip': '100.1.1.2',
                                'scale': 1.0, 'width': 1280, 'height': 800, 'output': 'SD-1'}}
        hub.torn = []

        async def teardown(stream):
            hub.torn.append(stream['address'])
        hub.teardown = teardown
        return hub

    def test_keys_need_current_confirmed_focus(self):
        hub = self.hub()
        hub.action_lock = asyncio.Lock()
        hub.identity = Hardening().identity('100.1.1.1', 7)
        stream = hub.streams['0xb1']
        proc = stream['sender'] = unittest.mock.Mock(returncode=None)
        proc.stdin.is_closing.return_value = False
        hub.local = unittest.mock.Mock()

        async def check(success, active, late=False):
            focus = stream['focus'] = {'on': True}
            hub.run_action = unittest.mock.AsyncMock(return_value=(success, ''))

            async def read(command):
                self.assertEqual(command, 'j/activewindow')
                if late:
                    stream['focus'] = {'on': False}
                if active is None:
                    raise OSError()
                return {'address': active}

            hub.local.request = read
            await asyncio.gather(hub.stream_focus(stream, focus), hub.confirm_keys(stream, focus, 7))
            return proc.stdin.write.call_args.args[0]

        for ok, active, late in [(False, '0xb1', False), (True, '0xb2', False), (True, None, False), (True, '0xb1', True)]:
            self.assertEqual(asyncio.run(check(ok, active, late)), struct.pack('<IB', 7, 0))
        self.assertEqual(asyncio.run(check(True, '0xb1')), struct.pack('<IB', 7, 1))

    def test_only_the_viewer_ends_or_resizes_its_stream(self):
        hub = self.hub()
        other = self.Sub('100.1.1.3')
        asyncio.run(hub.unstream(other, {'id': 1, 'address': '0xb1'}))
        asyncio.run(hub.resize_stream(other, {'id': 2, 'address': '0xb1', 'width': 640, 'height': 400}))
        self.assertEqual(hub.torn, [])
        self.assertEqual([(m['ok'], m['error']) for m in other.sent], [(False, 'not shown'), (False, 'not shown')])
        viewer = self.Sub('100.1.1.2')
        asyncio.run(hub.unstream(viewer, {'id': 3, 'address': '0xb1'}))
        self.assertEqual(hub.torn, ['0xb1'])
        self.assertEqual(viewer.sent[-1]['ok'], True)


if __name__ == '__main__':
    unittest.main()
