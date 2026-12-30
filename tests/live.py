#!/usr/bin/env python3
"""Open the installed overview in the running shell and check what it shows.

The test only reads state and moves the cursor; it does not focus, move,
or close any window.
"""
import json
import subprocess
import time

PLUGIN_ID = 'romarchy.super-d'


def shell(*args):
    result = subprocess.run(['omarchy-shell', *args], check=True, capture_output=True, text=True, timeout=10)
    return result.stdout.strip()


def status():
    return json.loads(shell('super-d', 'status'))


def wait(predicate, what, timeout=3.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        state = status()
        if predicate(state):
            return state
        time.sleep(0.05)
    raise AssertionError(f'timed out waiting for {what}')


def clients():
    out = subprocess.run(['hyprctl', '-j', 'clients'], check=True, capture_output=True, text=True).stdout
    return [c for c in json.loads(out) if c.get('mapped') and (c.get('class') or c.get('title'))]


def main():
    shell('shell', 'summon', PLUGIN_ID, '{}')
    try:
        state = wait(lambda s: s['opened'] and s['loaded'], 'the overview to load')
        live = clients()
        total = []
        for monitor in state['monitors']:
            shell('super-d', 'monitor', monitor['name'])
            selected = wait(lambda s: s['selectedMonitor'] == monitor['name'], 'monitor selection')
            shown = [w for g in selected['groups'] for w in g['windows']]
            expected = [] if monitor.get('disabled') else [c for c in live if c['monitor'] == monitor['id']]
            assert {w['address'] for w in shown} == {c['address'] for c in expected}, 'monitor window membership differs'
            total.extend(shown)
        assert len(total) == len(live), 'monitor selection lost windows'
        populated = next(m for m in state['monitors'] if any(c['monitor'] == m['id'] for c in live))
        shell('super-d', 'monitor', populated['name'])
        state = status()
        shown = [w for g in state['groups'] for w in g['windows']]
        print('Monitor selection shows every window on its own output')

        name = shown[0]['app']
        shell('super-d', 'filter', name)
        filtered = wait(lambda s: s['filter'] == name, 'the filter')
        hits = [w['address'] for g in filtered['groups'] for w in g['windows']]
        assert shown[0]['address'] in hits and filtered['cursor'] in hits, 'filter lost the matching window'

        shell('super-d', 'filter', '')
        before = wait(lambda s: s['filter'] == '', 'the cleared filter')['cursor']
        shell('super-d', 'move', 'next')
        assert len(shown) < 2 or status()['cursor'] != before, 'Tab did not move the cursor'

        link = wait(lambda s: s['link']['running'] and s['link']['local'], 'the device link')['link']['local']
        connected = [d for d in status()['devices'] if d['status'] == 'connected']
        print(f"device link on {link['ip']}:{link['port']}, listening {link['listening']}, "
              f"connected to {', '.join(d['host'] for d in connected) or 'no device'}")
        for d in connected:
            assert any(r['host'] for r in status()['remote']), f"{d['host']} is connected but not shown"
    finally:
        shell('shell', 'hide', PLUGIN_ID)
    wait(lambda s: not s['opened'], 'the overview to close')
    print('live test passed')


if __name__ == '__main__':
    main()
