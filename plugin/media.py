import json
import re
import subprocess
import sys

PREFIX = 'org.mpris.MediaPlayer2.'
PLAYER = re.compile(r'^org\.mpris\.MediaPlayer2\.[A-Za-z0-9_.-]{1,200}$')
STATES = ('Playing', 'Paused')
MAX_PLAYERS = 32
MAX_TITLE = 300
DEPTH = 8


def busctl(*args):
    try:
        out = subprocess.run(['busctl', '--user', '--json=short', '--timeout=1', *args],
                             capture_output=True, timeout=3, check=True).stdout
        return json.loads(out).get('data') or []
    except (OSError, ValueError, subprocess.SubprocessError, AttributeError):
        return []


def value(props, key, default=None):
    item = props.get(key) if isinstance(props, dict) else None
    return item.get('data', default) if isinstance(item, dict) else default


def ancestors(pid):
    chain = []
    while pid > 1 and len(chain) < DEPTH and pid not in chain:
        chain.append(pid)
        try:
            with open('/proc/%d/stat' % pid) as f:
                pid = int(f.read().rsplit(')', 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            break
    return chain


def player(name):
    pid = (busctl('call', 'org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus',
                  'GetConnectionUnixProcessID', 's', name) or [0])[0]
    props = (busctl('call', name, '/org/mpris/MediaPlayer2', 'org.freedesktop.DBus.Properties', 'GetAll', 's',
                    'org.mpris.MediaPlayer2.Player') or [{}])[0]
    status = value(props, 'PlaybackStatus')
    if not isinstance(pid, int) or pid <= 1 or status not in STATES:
        return None
    meta = value(props, 'Metadata', {})
    title = value(meta, 'xesam:title', '')
    artist = value(meta, 'xesam:artist', [])
    artist = ', '.join(a for a in artist if isinstance(a, str)) if isinstance(artist, list) else ''
    return {'player': name, 'pids': ancestors(pid), 'status': status,
            'title': title[:MAX_TITLE] if isinstance(title, str) else '', 'artist': artist[:MAX_TITLE],
            'control': value(props, 'CanPause', False) is True or value(props, 'CanPlay', False) is True}


def names():
    listed = (busctl('call', 'org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus',
                     'ListNames') or [[]])[0]
    return sorted(n for n in listed if isinstance(n, str) and n.startswith(PREFIX) and PLAYER.match(n))[:MAX_PLAYERS]


def collect():
    return [p for p in map(player, names()) if p]


def toggle(name):
    if not isinstance(name, str) or not PLAYER.match(name) or name not in names():
        raise ValueError('unknown player')
    subprocess.run(['busctl', '--user', '--timeout=2', 'call', name, '/org/mpris/MediaPlayer2',
                    'org.mpris.MediaPlayer2.Player', 'PlayPause'], capture_output=True, timeout=4, check=True)


def main(argv):
    if len(argv) == 3 and argv[1] == 'toggle':
        try:
            toggle(argv[2])
        except (ValueError, OSError, subprocess.SubprocessError) as error:
            print('media toggle: %s' % error, file=sys.stderr)
            return 1
        return 0
    if len(argv) != 1:
        print('usage: media.py [toggle PLAYER]', file=sys.stderr)
        return 2
    json.dump(collect(), sys.stdout, ensure_ascii=False, separators=(',', ':'))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
