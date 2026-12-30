#!/usr/bin/env python3
"""Exercise jump, bring here, and close on a throwaway Ghostty window.

The test opens its own window, parks it on another workspace, and drives the
installed overlay through its IPC target. It switches workspaces briefly and
returns focus to the window that was active before it started.
"""
import json
import os
from pathlib import Path
import subprocess
import time

PLUGIN_ID = 'romarchy.super-d'
TEST_CLASS = 'romarchy.overviewtest'


def run(*args):
    return subprocess.run(args, check=True, capture_output=True, text=True, timeout=10).stdout.strip()


def hypr(what):
    return json.loads(run('hyprctl', '-j', what))


def dispatch(expr):
    run('hyprctl', 'dispatch', expr)


def wait(predicate, what, timeout=4.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(0.05)
    raise AssertionError(f'timed out waiting for {what}')


def test_window(address=None):
    return next((c for c in hypr('clients') if c['class'] == TEST_CLASS
                 and (address is None or c['address'] == address)), None)


def overlay(method, *args):
    return run('omarchy-shell', 'super-d', method, *args)


def summon_on(address):
    run('omarchy-shell', 'shell', 'summon', PLUGIN_ID, '{}')
    wait(lambda: json.loads(overlay('status'))['loaded'], 'the overlay to load')
    overlay('select', address)
    wait(lambda: json.loads(overlay('status'))['cursor'] == address, 'the cursor on the test window')


def active_address():
    return hypr('activewindow').get('address', '')


def main():
    before = active_address()
    home = hypr('activeworkspace')
    block_file = Path(os.environ.get('XDG_STATE_HOME', Path.home() / '.local/state')) / 'omarchy/monitors/workspaces'
    base = next(int(line.split('\t')[0]) * 10 for line in block_file.read_text().splitlines()
                if line.split('\t')[1] == home['monitor'])
    parking = str(base + (9 if home['id'] != base + 9 else 8))
    subprocess.Popen(['setsid', '-f', 'ghostty', f'--class={TEST_CLASS}', '-e', 'sleep', '300'],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    address = wait(test_window, 'the test window')['address']
    try:
        dispatch(f'hl.dsp.window.move({{ workspace = "{parking}", follow = false, window = "address:{address}" }})')
        dispatch(f'hl.dsp.focus({{ window = "address:{before}" }})')
        wait(lambda: active_address() == before, 'focus back on the starting window')

        summon_on(address)
        overlay('activate', 'jump')
        wait(lambda: active_address() == address, 'jump to focus the test window')
        assert str(hypr('activeworkspace')['id']) == parking, 'jump did not switch to the parked workspace'
        assert not json.loads(overlay('status'))['opened'], 'overlay stayed open after jump'
        print('jump: ok')

        dispatch(f'hl.dsp.focus({{ window = "address:{before}" }})')
        wait(lambda: active_address() == before, 'focus back on the starting window')
        summon_on(address)
        current = json.loads(overlay('status'))['current']
        assert current['id'] == home['id'], f'overlay sees workspace {current}, expected {home["id"]}'
        overlay('activate', 'bring')
        wait(lambda: active_address() == address, 'bring to focus the test window')
        where = test_window(address)['workspace']['id']
        assert where == home['id'], f'bring left the window on workspace {where}, expected {home["id"]}'
        print('bring here: ok')

        summon_on(address)
        slots = [c for row in json.loads(overlay('slots')) for c in row]
        empty = [c for c in slots if c.isdigit()]
        assert len(empty) >= 2, 'need two empty numbered slots'
        first, second = empty[0], empty[1]
        ident = lambda slot: base + (10 if slot == '0' else int(slot))
        overlay('moveTo', address, first)
        wait(lambda: test_window(address)['workspace']['id'] == ident(first), 'moveTo an empty slot')
        state = wait(lambda: (s := json.loads(overlay('status'))) and any(
            g['badge'] == str(ident(first)) and any(w['address'] == address for w in g['windows']) for g in s['groups']) and s,
            'the overlay to show the moved window')
        assert state['opened'] and state['cursor'] == address, 'move closed the overlay or lost the cursor'
        assert active_address() != '', 'focus lost'
        print('move to empty slot: ok')

        overlay('moveTo', address, first)
        time.sleep(0.4)
        assert test_window(address)['workspace']['id'] == ident(first), 'move to the same slot changed the window'
        print('move to same slot refused: ok')

        overlay('select', address)
        assert json.loads(overlay('status'))['cursor'] == address, 'cursor left the test window'
        run('wtype', '-M', 'alt', second, '-m', 'alt')
        wait(lambda: test_window(address)['workspace']['id'] == ident(second), 'Alt+digit to move the window')
        print('Alt+digit: ok')

        overlay('moveTo', address, 'S')
        wait(lambda: test_window(address)['workspace']['name'] == 'special:scratchpad', 'move to the scratchpad')
        wait(lambda: any(g['key'] == 'special:scratchpad' and any(w['address'] == address for w in g['windows'])
                         for g in json.loads(overlay('status'))['groups']), 'the overlay to show the scratchpad')
        assert json.loads(overlay('status'))['cursor'] == address, 'cursor lost after the move to the scratchpad'
        overlay('moveTo', address, first)
        wait(lambda: test_window(address)['workspace']['id'] == ident(first), 'move out of the scratchpad')
        print('scratchpad round trip: ok')

        dispatch(f'hl.dsp.window.move({{ workspace = "special:minimized", follow = false, window = "address:{address}" }})')
        wait(lambda: test_window(address)['workspace']['name'] == 'special:minimized', 'the minimize')
        wait(lambda: any(w['address'] == address and g['key'] == 'special:minimized'
                         for g in json.loads(overlay('status'))['groups'] for w in g['windows']), 'the minimized tile')
        overlay('activate', 'jump')
        wait(lambda: active_address() == address, 'jump to restore the minimized window')
        assert test_window(address)['workspace']['id'] == home['id'], 'minimized window did not come to the current workspace'
        assert not next(m for m in hypr('monitors') if m['focused'])['specialWorkspace']['name'], 'jump opened a special workspace'
        print('restore minimized: ok')

        summon_on(address)
        overlay('activate', 'close')
        wait(lambda: test_window(address) is None, 'close to remove the test window')
        state = wait(lambda: (s := json.loads(overlay('status')))['opened'] and all(
            w['address'] != address for g in s['groups'] for w in g['windows']) and s, 'the list to drop the window')
        assert state['cursor'], 'cursor lost after closing'
        print('close: ok')
    finally:
        run('omarchy-shell', 'shell', 'hide', PLUGIN_ID)
        if test_window(address):
            dispatch(f'hl.dsp.window.close({{ window = "address:{address}" }})')
        if before:
            dispatch(f'hl.dsp.focus({{ window = "address:{before}" }})')
    print('actions test passed')


if __name__ == '__main__':
    main()
