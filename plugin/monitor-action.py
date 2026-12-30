import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time


def hypr(*args):
    result = subprocess.run(['hyprctl', *args], capture_output=True, text=True, timeout=10, check=True)
    return result.stdout.strip()


def clean(previous):
    if not isinstance(previous, dict):
        return {}
    number = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)
    checks = {
        'mode': lambda v: isinstance(v, str) and re.fullmatch(r'\d{1,5}x\d{1,5}@\d{1,4}(\.\d+)?', v),
        'position': lambda v: isinstance(v, str) and re.fullmatch(r'-?\d{1,6}x-?\d{1,6}', v),
        'scale': lambda v: number(v) and 0 < v <= 10,
        'transform': lambda v: number(v) and v in range(8)}
    return {key: previous[key] for key, valid in checks.items() if key in previous and valid(previous[key])}


def layout_key(monitor):
    name = monitor['name']
    return f"{monitor.get('description', name)} #{name}"


def plan(monitors, name, enabled, saved):
    if not re.fullmatch(r'[A-Za-z0-9_.-]+', name):
        raise ValueError('Invalid monitor connector')
    monitor = next((m for m in monitors if m['name'] == name), None)
    if monitor is None:
        raise ValueError('Monitor is not connected')
    active = [m for m in monitors if not m.get('disabled') and not re.fullmatch(r'SD-[0-9]{1,2}', m['name'])]
    if not enabled and not monitor.get('disabled', False) and len(active) <= 1:
        raise ValueError('Cannot disable the last active monitor')
    rule = {'output': name, 'disabled': not enabled}
    if enabled:
        previous = saved.get(layout_key(monitor), saved.get(monitor.get('description', name)))
        rule.update(clean(previous))
    return monitor, rule


def lua_rule(rule):
    return 'hl.monitor({' + ', '.join(k + ' = ' + json.dumps(v) for k, v in rule.items()) + '})'


def main():
    name, action = sys.argv[1:]
    if action not in ('enable', 'disable'):
        raise ValueError('Invalid monitor action')
    state = Path(os.environ.get('XDG_STATE_HOME', Path.home() / '.local/state')) / 'super-d'
    state.mkdir(parents=True, exist_ok=True)
    state.chmod(0o700)
    with (state / 'monitors.lock').open('w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        path = state / 'monitors.json'
        try:
            saved = json.loads(path.read_text())
        except FileNotFoundError:
            saved = {}
        if not isinstance(saved, dict):
            raise ValueError('Invalid monitor layouts')
        monitors = json.loads(hypr('-j', 'monitors', 'all'))
        monitor, rule = plan(monitors, name, action == 'enable', saved)
        if action == 'disable' and not monitor.get('disabled', False):
            saved[layout_key(monitor)] = {
                'mode': f"{monitor['width']}x{monitor['height']}@{monitor['refreshRate']}",
                'position': f"{monitor['x']}x{monitor['y']}",
                'scale': monitor['scale'], 'transform': monitor['transform']}
            temporary = path.with_suffix('.tmp')
            temporary.write_text(json.dumps(saved))
            temporary.replace(path)
        reply = hypr('eval', lua_rule(rule))
        if reply != 'ok':
            raise RuntimeError('Monitor change failed: ' + reply)
        for _ in range(30):
            current = json.loads(hypr('-j', 'monitors', 'all'))
            target = next((m for m in current if m['name'] == name), None)
            if target is not None and bool(target.get('disabled', False)) == (action == 'disable'):
                return
            time.sleep(0.1)
        raise RuntimeError('Monitor state did not change')


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)
