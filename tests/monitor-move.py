import json
import os
from pathlib import Path
import subprocess
import time


def run(*args):
    return subprocess.check_output(args, text=True).strip()


def hypr(kind):
    return json.loads(run('hyprctl', '-j', kind))


def dispatch(expr):
    reply = run('hyprctl', 'dispatch', expr)
    assert reply == 'ok', reply


def wait(fn):
    for _ in range(60):
        result = fn()
        if result:
            return result
        time.sleep(.1)
    raise AssertionError('Expected state did not arrive')


monitors = hypr('monitors')
assert len(monitors) >= 2, 'This test requires two active monitors'
source, other = monitors[:2]
block_file = Path(os.environ.get('XDG_STATE_HOME', Path.home() / '.local/state')) / 'omarchy/monitors/workspaces'
base = next(int(line.split('\t')[0]) * 10 for line in block_file.read_text().splitlines()
            if line.split('\t')[1] == source['name'])
previous = hypr('activewindow').get('address')
previous_monitor = next(m['name'] for m in monitors if m['focused'])
original_workspaces = {w['id'] for w in hypr('workspaces')}
slot = next(n for n in range(1, 10) if base+n not in original_workspaces)
subprocess.Popen(['ghostty', '--class=romarchy.monitorrepro', '-e', 'sleep', '120'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
address = wait(lambda: next((w['address'] for w in hypr('clients') if w['class'] == 'romarchy.monitorrepro'), None))
def window():
    return next(w for w in hypr('clients') if w['address'] == address)
try:
    dispatch('hl.dsp.window.move({workspace="%s", window="address:%s", follow=false})' % (source['activeWorkspace']['id'], address))
    wait(lambda: window()['monitor'] == source['id'])
    dispatch('hl.dsp.focus({monitor="%s"})' % other['name'])
    run('omarchy-shell', 'shell', 'summon', 'romarchy.super-d', '{}')
    wait(lambda: json.loads(run('omarchy-shell','super-d','status'))['loaded'])
    run('omarchy-shell', 'super-d', 'monitor', source['name'])
    run('omarchy-shell', 'super-d', 'moveTo', address, str(slot))
    wait(lambda: window()['workspace']['id'] == base+slot)
    time.sleep(.5)
    result = window()
    print('Target workspace:', result['workspace']['id'], 'actual monitor:', result['monitor'], 'expected monitor:', source['id'])
    assert result['monitor'] == source['id'], 'New workspace was created on the focused monitor instead of the selected monitor'
    wait(lambda: any(w['address'] == address for g in json.loads(run('omarchy-shell','super-d','status'))['groups'] for w in g['windows']))
    slots = json.loads(run('omarchy-shell','super-d','slots'))
    assert str(slot) + '*' in [cell for row in slots[:4] for cell in row], 'Window escaped the selected monitor keypad' 
finally:
    run('omarchy-shell','shell','hide','romarchy.super-d')
    dispatch('hl.dsp.window.close({window="address:%s"})' % address)
    if previous:
        dispatch('hl.dsp.focus({window="address:%s"})' % previous)
    else:
        dispatch('hl.dsp.focus({monitor="%s"})' % previous_monitor)
