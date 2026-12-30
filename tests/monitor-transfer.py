import json
import subprocess
import time


def run(*args):
    return subprocess.check_output(args, text=True).strip()


def hypr(kind):
    return json.loads(run('hyprctl', '-j', kind))


def overlay(*args):
    return run('omarchy-shell', 'super-d', *args)


def wait(fn):
    for _ in range(60):
        value = fn()
        if value:
            return value
        time.sleep(.1)
    raise AssertionError('Expected state did not arrive')


def dispatch(expression):
    assert run('hyprctl', 'dispatch', expression) == 'ok'


def main():
    monitors = hypr('monitors')
    assert len(monitors) >= 2, 'This test requires two active monitors'
    source = next(m for m in monitors if m['focused'])
    target = next(m for m in monitors if m['name'] != source['name'])
    previous = hypr('activewindow').get('address')
    subprocess.Popen(['ghostty', '--class=romarchy.transfer-test', '-e', 'sleep', '120'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    address = wait(lambda: next((w['address'] for w in hypr('clients') if w['class'] == 'romarchy.transfer-test'), None))
    def window():
        return next(w for w in hypr('clients') if w['address'] == address)
    try:
        dispatch('hl.dsp.window.move({workspace="%s",window="address:%s",follow=false})' % (source['activeWorkspace']['id'], address))
        run('omarchy-shell','shell','summon','romarchy.super-d','{}')
        wait(lambda: json.loads(overlay('status'))['loaded'])
        overlay('monitor', source['name'])
        overlay('select', address)
        overlay('moveToMonitor', target['name'])
        wait(lambda: window()['monitor'] == target['id'] and window()['workspace']['id'] == target['activeWorkspace']['id'])
        wait(lambda: any(w['address'] == address for g in json.loads(overlay('status'))['groups'] for w in g['windows']))
        overlay('select', address)
        overlay('moveToMonitor', source['name'])
        wait(lambda: window()['monitor'] == source['id'] and window()['workspace']['id'] == source['activeWorkspace']['id'])
        print('Monitor transfer reaches each destination active workspace in both directions')
    finally:
        run('omarchy-shell','shell','hide','romarchy.super-d')
        dispatch('hl.dsp.window.close({window="address:%s"})' % address)
        if previous:
            dispatch('hl.dsp.focus({window="address:%s"})' % previous)
        else:
            dispatch('hl.dsp.focus({monitor="%s"})' % source['name'])


if __name__ == '__main__':
    main()
