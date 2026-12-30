#!/usr/bin/env python3
import argparse
import asyncio
import base64
import collections
import glob
import hashlib
import importlib.util
import json
import os
import re
import secrets
import shutil
import signal
import socket
import sys
import time

sys.dont_write_bytecode = True

PROTOCOL = 1
PORT = 47070
MAX_LINE = 32 * 1024 * 1024
MAX_BUFFER = 64 * 1024 * 1024
PING_EVERY = 2.0
DEAD_AFTER = 7.0
DISCOVER_EVERY = 5.0
TRUST_HOLD = 30.0
MAX_WAITING = 8
SAFETY_REFRESH = 20.0
SETTLE = 0.03
MEDIA_POLL = 2.0
UI_TICK = 1.0
UI_THROTTLE = 0.05
STALE_KEEP = 10.0
MAX_ICON = 256 * 1024
MAX_ICON_REQUEST = 256
ICON_ID = re.compile(r'^[0-9a-f]{20}$')
EVENTS = re.compile(r'^(openwindow|closewindow|movewindow|windowtitle|workspace|renameworkspace|activespecial|'
                    r'activewindow|monitor|moveworkspace|createworkspace|destroyworkspace|focusedmon|'
                    r'changefloatingmode|fullscreen|minimized|togglegroup|moveintogroup|moveoutofgroup)')
CLIENT_KEYS = ('address', 'mapped', 'class', 'initialClass', 'title', 'monitor', 'focusHistoryID', 'at', 'size',
               'floating', 'fullscreen', 'grouped', 'visible')
MONITOR_KEYS = ('id', 'name', 'description', 'make', 'model', 'width', 'height', 'refreshRate', 'scale', 'x', 'y',
                'focused', 'disabled', 'transform')
WORKSPACE_KEYS = ('id', 'name', 'monitor', 'monitorID', 'windows')
ADDRESS = re.compile(r'^0x[0-9a-fA-F]{1,16}$')
SELECTOR = re.compile(r'^([1-9][0-9]{0,8}|name:[A-Za-z0-9_.-]{1,64})$')
DESTINATION = re.compile(r'^([1-9][0-9]{0,8}|name:[A-Za-z0-9_.-]{1,64}|special:[A-Za-z0-9_.-]{1,64})$')
NAME = re.compile(r'^[A-Za-z0-9_.-]{1,64}$')
PLAYER = re.compile(r'^org\.mpris\.MediaPlayer2\.[A-Za-z0-9_.-]{1,200}$')
ACTION_TIMEOUT = 8.0
CLOSE_WAIT = 1.5
STREAM_WAIT = 20.0
PLACE_ATTEMPTS = 8
PLACE_SETTLE = 0.3
OUTPUT_WAIT = 4.0
RETURN_FIELDS = ('output', 'workspace', 'target', 'monitor', 'focused', 'fullscreen')
STREAM_OUTPUT = re.compile(r'^SD-[0-9]{1,2}$')
TOKEN = re.compile(r'^[0-9a-f]{32}$')
MIN_SIZE = (320, 240)
MAX_SIZE = (7680, 4320)
MAX_TABS = 500
APP_ID = re.compile(r'^[A-Za-z0-9_.+-]{1,128}$')
APP_FIELDS = ('id', 'name', 'generic', 'keywords', 'icon')
MAX_APPS = 2000
LAUNCH_TIMEOUT = 25.0
LAUNCH_WAIT = 30.0


def log(message):
    print(time.strftime('%Y-%m-%d %H:%M:%S'), message, file=sys.stderr, flush=True)


def pick(source, keys):
    return {k: source[k] for k in keys if k in source}


def trim_client(c):
    out = pick(c, CLIENT_KEYS)
    ws = c.get('workspace') or {}
    out['workspace'] = {'id': ws.get('id'), 'name': ws.get('name')}
    return out


def trim_monitor(m):
    out = pick(m, MONITOR_KEYS)
    active = m.get('activeWorkspace') or {}
    special = m.get('specialWorkspace') or {}
    out['activeWorkspace'] = {'id': active.get('id'), 'name': active.get('name')}
    out['specialWorkspace'] = {'id': special.get('id'), 'name': special.get('name')}
    return out


def icon_id(path):
    name = os.path.basename(path or '')
    name = name[:-4] if name.endswith('.png') else ''
    return name if ICON_ID.match(name) else ''


def trim_tabs(sessions):
    out = []
    for s in sessions or []:
        tabs = [{'title': str(t.get('title') or ''), 'url': str(t.get('url') or ''), 'pinned': bool(t.get('pinned')),
                 'icon': icon_id(t.get('icon'))} for t in s.get('tabs') or []]
        out.append({'browser': str(s.get('browser') or ''), 'selected': int(s.get('selected') or 0), 'tabs': tabs})
    return out


def blocks_path():
    return os.path.join(os.environ.get('XDG_STATE_HOME') or os.path.expanduser('~/.local/state'),
                        'omarchy', 'monitors', 'workspaces')


def read_blocks():
    try:
        with open(blocks_path(), encoding='utf-8', errors='replace') as f:
            return f.read(65536)
    except OSError:
        return ''


def media_owners(clients, media):
    by_pid = {}
    for c in clients or []:
        if c.get('mapped') and isinstance(c.get('pid'), int):
            by_pid.setdefault(c['pid'], []).append(c.get('address'))
    out = []
    for m in media or []:
        owners = next((by_pid[p] for p in m.get('pids') or [] if p in by_pid), [])
        if owners:
            out.append({'player': m.get('player'), 'status': m.get('status'), 'title': m.get('title') or '',
                        'artist': m.get('artist') or '',
                        'control': bool(m.get('control')), 'addresses': owners})
    return out


def build_state(host, clients, monitors, workspaces, tabs, blocks='', media=None):
    return {
        'host': host,
        'blocks': blocks,
        'clients': [trim_client(c) for c in clients or [] if c.get('mapped')],
        'monitors': [trim_monitor(m) for m in monitors or []],
        'workspaces': [pick(w, WORKSPACE_KEYS) for w in workspaces or []],
        'tabs': trim_tabs(tabs),
        'media': media_owners(clients, media),
    }


def first_ipv4(addresses):
    for a in addresses or []:
        if re.match(r'^\d+\.\d+\.\d+\.\d+$', str(a)):
            return str(a)
    return None


def parse_status(data):
    me = data.get('Self') or {}
    peers = {}
    for p in (data.get('Peer') or {}).values():
        ip = first_ipv4(p.get('TailscaleIPs'))
        if not ip:
            continue
        host = p.get('HostName') or str(p.get('DNSName') or '').split('.')[0] or ip
        peers[ip] = {'host': host, 'user': p.get('UserID'), 'online': bool(p.get('Online')), 'os': p.get('OS') or ''}
    return {'ip': first_ipv4(me.get('TailscaleIPs')), 'user': me.get('UserID'), 'host': me.get('HostName') or '',
            'peers': peers}


def candidates(identity):
    if not identity.get('ip') or identity.get('user') is None:
        return {}
    return {ip: p for ip, p in identity['peers'].items()
            if p['user'] == identity['user'] and p['online'] and p['os'] == 'linux' and ip != identity['ip']}


def trusted(identity, ip):
    p = identity.get('peers', {}).get(ip)
    return bool(p) and bool(identity.get('ip')) and ip != identity['ip'] and identity.get('user') is not None and p['user'] == identity['user']


def where(workspace):
    ws = workspace or {}
    name = str(ws.get('name') or '')
    if name.startswith('special:'):
        return name
    if isinstance(ws.get('id'), int) and ws['id'] > 0:
        return str(ws['id'])
    return 'name:' + name


async def wait_closed(request, address, timeout=CLOSE_WAIT, step=0.15):
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while True:
        clients = await request('j/clients')
        if not any(isinstance(c, dict) and c.get('address') == address for c in clients or []):
            return True
        if loop.time() >= deadline:
            return False
        await asyncio.sleep(step)


def plan_action(state, message):
    if not isinstance(state, dict):
        raise ValueError('no state yet')
    op = message.get('op')
    clients = {c.get('address'): c for c in state.get('clients') or []}
    connected = state.get('monitors') or []
    monitors = [m for m in connected if not m.get('disabled')]

    def window():
        address = message.get('address')
        if not isinstance(address, str) or not ADDRESS.match(address) or address not in clients:
            raise ValueError('unknown window')
        return address, clients[address]

    def hidden_special(client):
        name = str((client.get('workspace') or {}).get('name') or '')
        if not name.startswith('special:') or any((m.get('specialWorkspace') or {}).get('name') == name for m in monitors):
            return []
        bare = name[len('special:'):]
        return [bare] if NAME.match(bare) else []

    if op == 'focus':
        address, client = window()
        return ['focus', address] + hidden_special(client)
    if op == 'close':
        address, _ = window()
        return ['close', address]
    if op == 'fullscreen':
        address, client = window()
        if message.get('action') not in ('set', 'unset'):
            raise ValueError('unknown action')
        return ['focus-fullscreen', address, message['action']] + hidden_special(client)
    if op == 'tab':
        address, client = window()
        index, count = message.get('index'), message.get('count')
        if not (type(index) is int and type(count) is int and 0 <= index < count <= MAX_TABS):
            raise ValueError('invalid tab')
        return ['tab', address, str(index), str(count)] + hidden_special(client)
    if op == 'monitor':
        name, action = message.get('monitor'), message.get('action')
        output = next((m for m in connected if m.get('name') == name), None)
        if not isinstance(name, str) or not NAME.match(name) or output is None:
            raise ValueError('unknown monitor')
        if action not in ('enable', 'disable'):
            raise ValueError('unknown action')
        visible = [m for m in monitors if m.get('name') and not STREAM_OUTPUT.match(m['name'])]
        if action == 'disable' and not output.get('disabled') and len(visible) <= 1:
            raise ValueError('last monitor')
        return ['monitor', name, action]
    if op == 'monitor-workspace':
        name, slot = message.get('monitor'), message.get('slot')
        if not isinstance(name, str) or name not in {m.get('name') for m in monitors} or not NAME.match(name):
            raise ValueError('unknown monitor')
        if not isinstance(slot, int) or isinstance(slot, bool) or not 1 <= slot <= 10:
            raise ValueError('invalid workspace')
        return ['monitor-workspace', name, str(slot)]
    if op == 'workspace':
        target = message.get('target')
        if not isinstance(target, str) or not SELECTOR.match(target):
            raise ValueError('invalid workspace')
        return ['workspace', target]
    if op == 'media':
        name = message.get('player')
        if not isinstance(name, str) or not PLAYER.match(name) \
                or not any(m.get('player') == name and m.get('control') for m in state.get('media') or []):
            raise ValueError('unknown player')
        return ['media', name]
    if op == 'move':
        address, client = window()
        target = message.get('target')
        if not isinstance(target, str) or not DESTINATION.match(target):
            raise ValueError('invalid workspace')
        if target == where(client.get('workspace')):
            raise ValueError('already there')
        names = {m.get('name') for m in monitors}
        monitor = message.get('monitor')
        if monitor is None:
            plain = target[len('name:'):] if target.startswith('name:') else target
            owner = next((w.get('monitor') for w in state.get('workspaces') or []
                          if str(w.get('id')) == plain or w.get('name') == plain), None)
            focused = next((m.get('name') for m in monitors if m.get('focused')), None)
            monitor = owner if owner in names else focused
        if not isinstance(monitor, str) or not NAME.match(monitor) or monitor not in names:
            raise ValueError('unknown monitor')
        return ['move', address, target, monitor]
    raise ValueError('unknown action')


def plan_launch(state, message, apps):
    if not isinstance(state, dict):
        raise ValueError('no state yet')
    app_id = message.get('app')
    app = next((a for a in apps if a.get('id') == app_id), None) if isinstance(app_id, str) else None
    if app is None or not APP_ID.match(app_id):
        raise ValueError('unknown app')
    target = message.get('target')
    if not isinstance(target, str) or not DESTINATION.match(target):
        raise ValueError('invalid workspace')
    names = {m.get('name') for m in state.get('monitors') or [] if not m.get('disabled')}
    monitor = message.get('monitor')
    if not isinstance(monitor, str) or not NAME.match(monitor) or monitor not in names:
        raise ValueError('unknown monitor')
    return ['launch', app_id, target, monitor, 'silent', ','.join(app.get('classes') or [])]


def public_apps(apps):
    out = []
    for app in apps if isinstance(apps, list) else []:
        if isinstance(app, dict) and isinstance(app.get('id'), str) and APP_ID.match(app['id']):
            out.append({k: str(app.get(k) or '')[:240] for k in APP_FIELDS})
        if len(out) >= MAX_APPS:
            break
    return out


def stream_origin(state, address, streams=None):
    if not isinstance(state, dict) or not isinstance(address, str) or not ADDRESS.match(address):
        raise ValueError('unknown window')
    client = next((c for c in state.get('clients') or [] if c.get('address') == address), None)
    if client is None:
        raise ValueError('unknown window')
    monitors = state.get('monitors') or []
    home = next((m for m in monitors if m.get('id') == client.get('monitor')), None)
    target = where(client.get('workspace'))
    if not DESTINATION.match(target):
        raise ValueError('invalid workspace')
    if home is not None and STREAM_OUTPUT.match(str(home.get('name') or '')):
        parent = next((a for a, st in (streams or {}).items()
                       if st.get('output') == home.get('name') and a != address and not st.get('closing')), None)
        if parent is None:
            raise ValueError('already shown')
        origin = streams[parent]
        if target == (origin.get('workspace') or where(home.get('activeWorkspace'))):
            return {'target': origin['target'], 'monitor': origin['monitor'], 'focused': origin['focused'], 'parent': parent}
        home = None
    return {
        'target': target,
        'monitor': home.get('name') if home is not None else None,
        'focused': next((m.get('name') for m in monitors if m.get('focused') and not m.get('disabled')), None),
        'parent': None,
    }


def followers(state, shown):
    """Windows sharing a stream workspace with a window shown here."""
    if not isinstance(state, dict):
        return []
    screens = {m.get('id') for m in state.get('monitors') or [] if STREAM_OUTPUT.match(str(m.get('name') or ''))}
    owners = {}
    for address in shown:
        client = client_of(state, address)
        if client and client.get('monitor') in screens and DESTINATION.fullmatch(where(client.get('workspace'))):
            owners[(client['monitor'], where(client['workspace']))] = address
    return [(c['address'], owner) for c in state.get('clients') or []
            if (owner := owners.get((c.get('monitor'), where(c.get('workspace')))))
            and isinstance(c.get('address'), str) and ADDRESS.match(c['address'])
            and c['address'] not in shown]


def home_monitor(monitors, preferred):
    real = [m.get('name') for m in monitors or []
            if not m.get('disabled') and not STREAM_OUTPUT.match(str(m.get('name') or ''))]
    focused = next((m.get('name') for m in monitors or [] if m.get('focused') and m.get('name') in real), None)
    return next((n for n in list(preferred) + [focused] + real if n in real), None)


def restore_mode(address, mode):
    return ['fullscreen', address, 'maximize' if mode == 1 else 'set']


def at_destination(client, monitors, target, home):
    if where(client.get('workspace')) != target:
        return False
    return target.startswith('special:') or any(m['id'] == client.get('monitor') and m['name'] == home for m in monitors)


def valid_scale(value):
    return type(value) in (int, float) and 0.5 <= value <= 4 and abs(value * 10000 - round(value * 10000)) < 1e-6


def stream_size(width, height, scale):
    if not all(type(v) is int for v in (width, height)) or not valid_scale(scale):
        raise ValueError('invalid size')
    if not (MIN_SIZE[0] <= width <= MAX_SIZE[0] and MIN_SIZE[1] <= height <= MAX_SIZE[1]):
        raise ValueError('invalid size')
    logical_w, logical_h = max(8, int(width / scale) // 8 * 8), max(8, int(height / scale) // 8 * 8)
    return round(logical_w * scale), round(logical_h * scale)


def stream_request(state, message, streams):
    address = message.get('address')
    if address in streams:
        raise ValueError('already shown')
    origin = stream_origin(state, address, streams)
    port, token, scale = message.get('port'), message.get('token'), message.get('scale')
    if type(port) is not int or not 1024 <= port <= 65535:
        raise ValueError('invalid port')
    if not isinstance(token, str) or not TOKEN.match(token):
        raise ValueError('invalid token')
    width, height = stream_size(message.get('width'), message.get('height'), scale)
    return dict(origin, address=address, port=port, token=token, width=width, height=height, scale=scale)


def free_output(state, streams):
    taken = {m.get('name') for m in (state or {}).get('monitors') or []} | {s.get('output') for s in streams.values()}
    for n in range(1, 10):
        if 'SD-%d' % n not in taken:
            return 'SD-%d' % n
    raise ValueError('too many streams')


def output_position(name):
    return 30000 + int(name.split('-')[1]) * 10000, 30000


def fit_window(window, screen, scale, share=0.85):
    width, height = window
    max_w, max_h = screen[0] * share, screen[1] * share
    factor = min(1.0, max_w / max(1, width), max_h / max(1, height))
    width, height = max(MIN_SIZE[0], int(width * factor)), max(MIN_SIZE[1], int(height * factor))
    return width, height, round(width * scale) // 2 * 2, round(height * scale) // 2 * 2


def client_of(state, address):
    return next((c for c in (state or {}).get('clients') or [] if c.get('address') == address), None)


def safe_name(text):
    return re.sub(r'[^A-Za-z0-9_.-]', '_', str(text))[:64] or '_'


def encode(message):
    return (json.dumps(message, separators=(',', ':'), ensure_ascii=False) + '\n').encode()


def runtime_dir():
    return os.environ.get('XDG_RUNTIME_DIR') or '/run/user/%d' % os.getuid()


def hypr_dir():
    base = os.path.join(runtime_dir(), 'hypr')
    sig = os.environ.get('HYPRLAND_INSTANCE_SIGNATURE')
    dirs = [os.path.join(base, sig)] if sig else []
    def age(path):
        try:
            return os.path.getmtime(path)
        except OSError:
            return 0

    try:
        found = sorted((os.path.join(base, d) for d in os.listdir(base)), key=age, reverse=True)
    except OSError:
        found = []
    for d in dirs + [d for d in found if d not in dirs]:
        probe = socket.socket(socket.AF_UNIX)
        probe.settimeout(0.5)
        try:
            probe.connect(os.path.join(d, '.socket.sock'))
            return d
        except OSError:
            continue
        finally:
            probe.close()
    return None


def load_module(name, file):
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), file)
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_tabs():
    return load_module('browser_tabs', 'browser-tabs.py')


def load_media():
    return load_module('media', 'media.py')


class Local:
    def __init__(self, hub):
        self.hub = hub
        self.host = socket.gethostname()
        self.tabs = load_tabs()
        self.tab_key = None
        self.tab_cache = []
        self.tab_task = None
        self.media = load_media()
        self.media_cache = []
        self.dir = None
        self.body = None
        self.state = None
        self.seq = 0
        self.line = b''
        self.dirty = asyncio.Event()
        self.events = 0
        self.snapshots = 0
        self.changes = 0
        self.snapshot_ms = collections.deque(maxlen=50)

    def icon_path(self, ident):
        return os.path.join(self.tabs.cache_dir(), ident + '.png')

    async def request(self, command):
        reader, writer = await asyncio.open_unix_connection(os.path.join(self.dir, '.socket.sock'), limit=MAX_LINE)
        try:
            writer.write(command.encode())
            await writer.drain()
            data = await asyncio.wait_for(reader.read(), 3)
        finally:
            writer.close()
        return json.loads(data)

    def tab_files(self):
        files = []
        for root in self.tabs.BROWSERS.values():
            for path in glob.glob(os.path.join(os.path.expanduser(root), '*', 'Sessions', 'Session_*')):
                try:
                    files.append((path, os.path.getmtime(path)))
                except OSError:
                    pass
        return tuple(sorted(files))

    def collect_tabs(self):
        try:
            return trim_tabs(self.tabs.collect())
        except Exception as error:
            log('tabs: %r' % error)
            return None

    async def refresh_tabs(self, key):
        tabs = await asyncio.to_thread(self.collect_tabs)
        self.tab_task = None
        if tabs is not None:
            self.tab_key = key
            self.tab_cache = tabs
            self.dirty.set()

    def current_tabs(self):
        key = self.tab_files()
        if key != self.tab_key and self.tab_task is None:
            self.tab_task = asyncio.create_task(self.refresh_tabs(key))
        return self.tab_cache

    async def watch_media(self):
        while True:
            if not self.hub.subscribers:
                self.hub.watched.clear()
                if self.media_cache:
                    self.media_cache = []
                    self.dirty.set()
                await self.hub.watched.wait()
            try:
                found = await asyncio.to_thread(self.media.collect)
            except Exception as error:
                log('media: %r' % error)
                found = self.media_cache
            if found != self.media_cache:
                self.media_cache = found
                self.dirty.set()
            await asyncio.sleep(MEDIA_POLL)

    async def snapshot(self):
        start = time.perf_counter()
        clients, monitors, workspaces = await asyncio.gather(
            self.request('j/clients'), self.request('j/monitors all'), self.request('j/workspaces'))
        state = build_state(self.host, clients, monitors, workspaces, [], read_blocks(), self.media_cache)
        state['tabs'] = self.current_tabs()
        body = json.dumps(state, separators=(',', ':'), ensure_ascii=False)
        self.snapshots += 1
        self.snapshot_ms.append((time.perf_counter() - start) * 1000)
        if body == self.body:
            return
        self.body = body
        self.state = state
        self.seq += 1
        self.changes += 1
        self.line = ('{"t":"state","seq":%d,"state":%s}\n' % (self.seq, body)).encode()
        self.hub.local_changed()

    async def pump(self):
        while True:
            try:
                await asyncio.wait_for(self.dirty.wait(), SAFETY_REFRESH)
            except TimeoutError:
                pass
            await asyncio.sleep(SETTLE)
            self.dirty.clear()
            try:
                await self.snapshot()
            except (OSError, ValueError, TimeoutError) as error:
                log('snapshot: %r' % error)
                await asyncio.sleep(0.5)

    async def run(self):
        while True:
            self.dir = await asyncio.to_thread(hypr_dir)
            if not self.dir:
                await asyncio.sleep(2)
                continue
            try:
                reader, writer = await asyncio.open_unix_connection(os.path.join(self.dir, '.socket2.sock'),
                                                                    limit=MAX_LINE)
            except OSError:
                await asyncio.sleep(1)
                continue
            self.dirty.set()
            pump = asyncio.create_task(self.pump())
            media = asyncio.create_task(self.watch_media())
            try:
                while line := await reader.readline():
                    if line.startswith(b'activewindowv2>>'):
                        address = line.split(b'>>', 1)[1].strip().decode(errors='replace').removeprefix('0x')
                        for stream in self.hub.streams.values():
                            focus = stream.get('focus')
                            if focus and focus.get('ok') and address != stream['address'][2:]:
                                focus['ok'] = False
                    if EVENTS.match(line.split(b'>>', 1)[0].decode(errors='replace')):
                        self.events += 1
                        self.dirty.set()
            except (OSError, ValueError) as error:
                log('events: %r' % error)
            finally:
                pump.cancel()
                media.cancel()
                writer.close()
            await asyncio.sleep(0.5)


class Subscriber:
    def __init__(self, writer, host, ip=''):
        self.writer = writer
        self.host = host
        self.ip = ip
        self.sent = 0

    def push(self, data):
        if self.writer.is_closing():
            return
        if self.writer.transport.get_write_buffer_size() > MAX_BUFFER:
            log('dropping slow subscriber %s' % self.host)
            self.writer.close()
            return
        self.writer.write(data)
        self.sent += len(data)


class Peer:
    def __init__(self, hub, ip, host):
        self.hub = hub
        self.ip = ip
        self.host = host
        self.status = 'connecting'
        self.state = None
        self.seq = 0
        self.lost_at = None
        self.since = None
        self.last_update = None
        self.updates = 0
        self.rev = 0
        self.received = 0
        self.reconnects = 0
        self.connections = 0
        self.rtt = collections.deque(maxlen=30)
        self.pending = {}
        self.ping_id = 0
        self.asked = set()
        self.icon_queue = []
        self.writer = None
        self.control = False
        self.act_id = 0
        self.acts = {}
        self.apps = None
        self.icon_dir = os.path.join(hub.cache, 'peers', safe_name(ip))
        self.wakeup = asyncio.Event()
        self.task = asyncio.create_task(self.run())

    def stop(self):
        self.task.cancel()

    def wake(self):
        if self.status != 'connected':
            self.wakeup.set()

    async def pause(self, delay):
        self.wakeup.clear()
        try:
            await asyncio.wait_for(self.wakeup.wait(), delay)
        except TimeoutError:
            pass

    async def run(self):
        delay = 1.0
        while True:
            try:
                reader, writer = await asyncio.wait_for(asyncio.open_connection(
                    self.ip, self.hub.port, limit=MAX_LINE, local_addr=(self.hub.identity['ip'], 0)), 2.5)
            except ConnectionRefusedError:
                self.status = 'missing'
                delay = min(delay * 2, 30.0)
            except (OSError, TimeoutError):
                self.status = 'retrying'
                delay = min(delay * 2, 30.0)
            else:
                if self.connections:
                    self.reconnects += 1
                self.connections += 1
                delay = 1.0
                await self.session(reader, writer)
            if self.state is not None and self.lost_at is None:
                self.lost_at = time.monotonic()
            self.hub.ui_changed()
            await self.pause(delay)

    async def session(self, reader, writer):
        pinger = None
        try:
            hello = json.loads(await asyncio.wait_for(reader.readline(), 3) or b'null')
            if not isinstance(hello, dict) or hello.get('t') != 'hello':
                self.status = 'retrying'
                return
            if hello.get('v') != PROTOCOL:
                self.status = 'incompatible'
                return
            self.host = str(hello.get('host') or self.host)[:64]
            self.control = hello.get('control') is True
            self.writer = writer
            self.status = 'connected'
            self.since = time.time()
            self.asked.clear()
            self.hub.ui_changed()
            pinger = asyncio.create_task(self.ping(writer))
            self.ask_apps()
            while line := await asyncio.wait_for(reader.readline(), DEAD_AFTER):
                self.received += len(line)
                message = json.loads(line)
                kind = message.get('t')
                if kind == 'state' and isinstance(message.get('state'), dict):
                    self.state = message['state']
                    self.seq = message.get('seq', 0)
                    self.lost_at = None
                    self.updates += 1
                    self.rev += 1
                    self.last_update = time.time()
                    self.queue_icons()
                    self.request_icons(writer)
                    self.hub.follow(self)
                    self.hub.ui_changed()
                elif kind == 'pong':
                    sent = self.pending.pop(message.get('id'), None)
                    if sent is not None:
                        self.rtt.append((time.perf_counter() - sent) * 1000)
                    self.request_icons(writer)
                elif kind == 'apps':
                    self.apps = public_apps(message.get('apps'))
                    self.hub.apps_changed(self)
                elif kind == 'done':
                    ui_id = self.acts.pop(message.get('id'), None)
                    ok, error = message.get('ok') is True, str(message.get('error') or '')[:200]
                    address = message.get('address') if isinstance(message.get('address'), str) \
                        and ADDRESS.match(message['address']) else None
                    if isinstance(ui_id, asyncio.Future):
                        if not ui_id.done():
                            ui_id.set_result((ok, error, address))
                    elif ui_id is not None:
                        self.hub.result(self.ip, ui_id, ok, error)
                elif kind == 'icon':
                    if self.store_icon(message.get('id'), message.get('data')):
                        self.rev += 1
                        self.hub.ui_changed()
            self.status = 'retrying'
        except (OSError, ValueError, TimeoutError, AttributeError) as error:
            self.status = 'retrying'
            log('%s: %r' % (self.host, error))
        finally:
            if pinger:
                pinger.cancel()
            self.pending.clear()
            self.writer = None
            for ui_id in self.acts.values():
                if isinstance(ui_id, asyncio.Future):
                    if not ui_id.done():
                        ui_id.set_result((False, 'connection lost', None))
                else:
                    self.hub.result(self.ip, ui_id, False, 'connection lost')
            self.acts.clear()
            writer.close()

    async def ping(self, writer):
        try:
            while not writer.is_closing():
                self.ping_id += 1
                self.pending = {k: v for k, v in self.pending.items() if k > self.ping_id - 5}
                self.pending[self.ping_id] = time.perf_counter()
                writer.write(encode({'t': 'ping', 'id': self.ping_id}))
                await writer.drain()
                await asyncio.sleep(PING_EVERY)
        except OSError:
            writer.close()

    def ask_apps(self):
        if self.writer is not None and not self.writer.is_closing():
            self.writer.write(encode({'t': 'apps'}))

    def request(self, message, reply):
        if self.writer is None or self.writer.is_closing():
            reply.set_result((False, 'not connected', None))
            return
        self.act_id += 1
        self.acts[self.act_id] = reply
        self.writer.write(encode(dict(message, t='act', id=self.act_id)))

    def act(self, ui_id, message):
        if self.writer is None or self.writer.is_closing() or self.status != 'connected':
            self.hub.result(self.ip, ui_id, False, 'not connected')
            return
        if not self.control:
            self.hub.result(self.ip, ui_id, False, 'control off')
            return
        self.act_id += 1
        self.acts[self.act_id] = ui_id
        request = {k: message[k] for k in ('op', 'address', 'target', 'monitor', 'index', 'count', 'slot', 'action',
                                           'player')
                   if k in message}
        request.update(t='act', id=self.act_id)
        self.writer.write(encode(request))

    def icon_file(self, ident):
        return os.path.join(self.icon_dir, ident + '.png')

    def queue_icons(self):
        wanted, seen, queued = [], set(), set(self.icon_queue)
        for session in plain_sessions(self.state.get('tabs')):
            for tab in session['tabs']:
                ident = tab.get('icon')
                if not isinstance(ident, str) or not ICON_ID.match(ident) or ident in self.asked or ident in seen:
                    continue
                seen.add(ident)
                if ident in queued or not os.path.exists(self.icon_file(ident)):
                    wanted.append(ident)
        self.icon_queue = wanted

    def request_icons(self, writer):
        wanted, self.icon_queue = self.icon_queue[:MAX_ICON_REQUEST], self.icon_queue[MAX_ICON_REQUEST:]
        if wanted:
            self.asked.update(wanted)
            writer.write(encode({'t': 'icons', 'ids': wanted}))

    def store_icon(self, ident, data):
        if not isinstance(ident, str) or not ICON_ID.match(ident) or not isinstance(data, str):
            return False
        try:
            raw = base64.b64decode(data, validate=True)
        except ValueError:
            return False
        if not raw or len(raw) > MAX_ICON:
            return False
        os.makedirs(self.icon_dir, exist_ok=True)
        target = self.icon_file(ident)
        with open(target + '.tmp', 'wb') as f:
            f.write(raw)
        os.replace(target + '.tmp', target)
        return True

    def resolved(self):
        state = dict(self.state)
        sessions = []
        for session in plain_sessions(state.get('tabs')):
            tabs = []
            for tab in session['tabs']:
                ident = tab.get('icon')
                path = self.icon_file(ident) if isinstance(ident, str) and ICON_ID.match(ident) else ''
                tabs.append(dict(tab, icon=path if path and os.path.exists(path) else ''))
            sessions.append(dict(session, tabs=tabs))
        state['tabs'] = sessions
        return state

    def view(self):
        stale = self.lost_at is not None
        keep = self.state is not None and (not stale or time.monotonic() - self.lost_at < STALE_KEEP)
        if self.state is not None and not keep:
            self.state = None
        samples = list(self.rtt)
        return {
            'ip': self.ip, 'host': self.host, 'status': self.status, 'stale': stale and keep, 'rev': self.rev,
            'control': self.control,
            'rtt': round(samples[-1], 2) if samples else None,
            'rttAvg': round(sum(samples) / len(samples), 2) if samples else None,
            'updates': self.updates, 'received': self.received, 'reconnects': self.reconnects,
            'since': self.since, 'lastUpdate': self.last_update,
            'state': self.resolved() if keep else None,
        }


def plain_sessions(value):
    sessions = [s for s in value if isinstance(s, dict)] if isinstance(value, list) else []
    return [dict(s, tabs=[t for t in s['tabs'] if isinstance(t, dict)] if isinstance(s.get('tabs'), list) else [])
            for s in sessions]


def native_digest(root):
    digest = hashlib.sha256()
    for folder, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d != 'build')
        for name in sorted(files):
            path = os.path.join(folder, name)
            digest.update(os.path.relpath(path, root).encode() + b'\0')
            with open(path, 'rb') as f:
                digest.update(f.read())
    return digest.hexdigest()[:16]


class Streamer:
    def __init__(self, override, root, cache):
        self.path = override
        self.root = root
        self.cache = os.path.join(cache, 'native')
        self.task = None

    async def ready(self):
        if self.path:
            return self.path
        if self.task is None:
            self.task = asyncio.create_task(self.build())
        await asyncio.shield(self.task)
        if not self.path:
            raise ValueError('stream build failed')
        return self.path

    async def warm(self):
        try:
            await self.ready()
        except ValueError:
            pass

    async def build(self):
        try:
            digest = native_digest(self.root)
        except OSError as reason:
            log('stream build: %r' % reason)
            return
        out = os.path.join(self.cache, digest)
        binary = os.path.join(out, 'sd-stream')
        if not os.access(binary, os.X_OK):
            temp = '%s.%d' % (out, os.getpid())
            shutil.rmtree(temp, ignore_errors=True)
            proc = await asyncio.create_subprocess_exec(
                'make', '-s', '-j4', '-C', self.root, 'OUT=' + temp, stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
            _, err = await proc.communicate()
            if proc.returncode != 0 or not os.access(os.path.join(temp, 'sd-stream'), os.X_OK):
                log('stream build failed: %s' % err.decode(errors='replace')[-2000:])
                shutil.rmtree(temp, ignore_errors=True)
                return
            try:
                os.rename(temp, out)
            except OSError:
                shutil.rmtree(temp, ignore_errors=True)
            if not os.access(binary, os.X_OK):
                return
            log('built %s' % binary)
        for old in glob.glob(os.path.join(self.cache, '*')):
            if os.path.basename(old) != digest and not old.endswith('.%d' % os.getpid()):
                shutil.rmtree(old, ignore_errors=True)
        self.path = binary


class Hub:
    def __init__(self, args):
        self.port = args.port
        self.share = args.share
        self.show = args.show
        self.control = args.control
        self.cache = args.cache
        self.state_dir = args.state
        self.action = args.action
        self.monitor_action = args.monitor_action
        self.streamer = Streamer(args.streamer, args.native, args.cache)
        self.action_lock = asyncio.Lock()
        self.served = 0
        self.refused = 0
        self.streams = {}
        self.journal_ready = False
        self.saved_returns = None
        self.pending_returns = {}
        self.viewers = set()
        self.shown = {}
        self.followed = set()
        self.identity = {'ip': None, 'user': None, 'host': '', 'peers': {}}
        self.local = Local(self)
        self.apps = load_module('sd_apps', 'apps.py')
        self.subscribers = set()
        self.peers = {}
        self.visible = False
        self.ui_dirty = asyncio.Event()
        self.bound = None
        self.identity_ready = asyncio.Event()
        self.identity_asked = float('-inf')
        self.identity_end = None
        self.identity_lock = asyncio.Lock()
        self.waiting = 0
        self.watched = asyncio.Event()

    def ui_changed(self):
        self.ui_dirty.set()

    def emit(self, message):
        sys.stdout.write(json.dumps(message, separators=(',', ':'), ensure_ascii=False) + '\n')
        sys.stdout.flush()

    def apps_changed(self, peer):
        self.emit({'t': 'apps', 'device': peer.ip, 'apps': peer.apps or []})

    async def installed_apps(self):
        try:
            return await asyncio.to_thread(self.apps.installed)
        except (OSError, ValueError) as reason:
            log('apps: %r' % reason)
            return []

    async def send_apps(self, sub):
        sub.push(encode({'t': 'apps', 'apps': public_apps(await self.installed_apps())}))

    async def serve_launch(self, sub, message):
        ok, error, address = False, '', None
        try:
            if not self.control:
                raise ValueError('control off')
            argv = plan_launch(self.local.state, message, await self.installed_apps())
            self.require(sub)
            out = []
            ok, error = await self.run_action(argv, LAUNCH_TIMEOUT, out)
            found = (out[0].split() or [''])[-1] if out else ''
            address = found if ADDRESS.match(found) else None
            log('%s ran %s: %s' % (sub.host, ' '.join(argv[:5]), address if ok else error))
        except ValueError as reason:
            error = str(reason)
        except OSError as reason:
            error = 'cannot run action: %s' % reason.strerror
        self.served += ok
        self.refused += not ok
        sub.push(encode({'t': 'done', 'id': message.get('id'), 'ok': ok, 'error': error, 'address': address}))
        self.local.dirty.set()
        self.ui_changed()

    async def launch_remote(self, peer, ui_id, message):
        if peer.status != 'connected' or not peer.control:
            self.result(peer.ip, ui_id, False, 'control off' if peer.status == 'connected' else 'not connected')
            return
        reply = asyncio.get_running_loop().create_future()
        peer.request({k: message.get(k) for k in ('app', 'target', 'monitor')} | {'op': 'launch'}, reply)
        try:
            ok, error, address = await asyncio.wait_for(reply, LAUNCH_WAIT)
        except TimeoutError:
            ok, error, address = False, 'timed out', None
        if not ok or not message.get('show') or address is None:
            self.result(peer.ip, ui_id, ok, error)
            return
        deadline = time.monotonic() + 3
        while client_of(peer.state, address) is None and time.monotonic() < deadline:
            await asyncio.sleep(0.05)
        await self.show_here(peer, ui_id, address)

    def local_changed(self):
        for sub in list(self.subscribers):
            sub.push(self.local.line)
        self.check_streams()
        self.ui_changed()

    def require(self, sub):
        if sub not in self.subscribers or not trusted(self.identity, sub.ip):
            raise ValueError('not trusted')

    def require_stream(self, stream):
        if stream.get('closing') or stream.get('revoked') or self.streams.get(stream['address']) is not stream \
                or not trusted(self.identity, stream['viewer_ip']):
            raise ValueError('not trusted')

    async def must(self, argv):
        ok, error = await self.run_action(argv)
        if not ok:
            raise ValueError(error or 'failed')

    async def find_output(self, name, size=None):
        deadline = time.monotonic() + OUTPUT_WAIT
        while time.monotonic() < deadline:
            try:
                monitors = await self.local.request('j/monitors all')
            except (OSError, ValueError, TimeoutError):
                monitors = []
            found = next((m for m in monitors if m.get('name') == name), None)
            if found and (size is None or (found.get('width'), found.get('height')) == size):
                return found
            await asyncio.sleep(0.1)
        raise ValueError('stream screen did not appear')

    def journal_path(self):
        return os.path.join(self.state_dir, 'streams.json')

    def save_journal(self):
        if not self.journal_ready:
            return False
        entries = self.pending_returns | {a: pick(st, RETURN_FIELDS) for a, st in self.streams.items() if 'fullscreen' in st}
        if entries == self.saved_returns:
            return True
        for attempt in range(2):
            try:
                os.makedirs(self.state_dir, exist_ok=True)
                temp = self.journal_path() + '.tmp'
                with open(temp, 'w') as f:
                    json.dump(entries, f)
                os.replace(temp, self.journal_path())
                self.saved_returns = entries
                return True
            except OSError as reason:
                log('stream journal: %r' % reason)
        return False

    async def recover(self, attempts=1):
        async with self.action_lock:
            if self.streams or self.journal_ready:
                return
            for attempt in range(attempts):
                self.local.dir = await asyncio.to_thread(hypr_dir)
                if self.local.dir:
                    break
                await asyncio.sleep(1)
            else:
                return
            await self.return_windows()

    def read_journal(self):
        try:
            with open(self.journal_path()) as f:
                journal = json.load(f)
            if not isinstance(journal, dict) or not all(isinstance(v, dict) for v in journal.values()):
                raise ValueError('invalid stream journal')
            return journal
        except FileNotFoundError:
            return {}

    async def stream_state(self):
        monitors = await self.local.request('j/monitors all')
        clients = await self.local.request('j/clients')
        if (not isinstance(monitors, list) or not monitors or not isinstance(clients, list)
                or any(not isinstance(m, dict) or not isinstance(m.get('name'), str) or 'id' not in m for m in monitors)
                or any(not isinstance(c, dict) or not isinstance(c.get('address'), str) for c in clients)):
            raise ValueError('invalid stream state')
        return monitors, {c['address']: c for c in clients if ADDRESS.fullmatch(c['address'])}

    async def return_window(self, address, entry, monitors, client):
        home = home_monitor(monitors, (entry.get('monitor'), entry.get('focused')))
        if home is None:
            return False
        target = entry.get('target')
        if not isinstance(target, str) or not DESTINATION.fullmatch(target):
            monitor = next(m for m in monitors if m['name'] == home)
            target = where(monitor.get('activeWorkspace'))
        mode = entry.get('fullscreen', 0)
        if not DESTINATION.fullmatch(target) or mode not in (0, 1, 2, 3):
            return False
        placed = at_destination(client, monitors, target, home)
        if placed and client.get('fullscreen') == mode:
            return True
        for attempt in range(2):
            try:
                if not placed or client.get('fullscreen'):
                    await self.must(['fullscreen', address, 'unset'])
                if not placed:
                    await self.must(['move', address, target, home])
                if mode:
                    await self.must(restore_mode(address, mode))
            except ValueError as reason:
                log('return %s: %s' % (address, reason))
            monitors, clients = await self.stream_state()
            client = clients.get(address)
            if client is None:
                return True
            placed = at_destination(client, monitors, target, home)
            if placed and client.get('fullscreen') == mode:
                return True
        log('unverified return %s to %s on %s' % (address, target, home))
        return False

    async def return_windows(self, stream=None):
        try:
            if stream is None:
                self.pending_returns = self.read_journal()
                self.saved_returns = self.pending_returns.copy()
            monitors, clients = await self.stream_state()
            self.journal_ready = True
            active = {s['output'] for s in self.streams.values()}
            outputs = {m['id']: m['name'] for m in monitors
                       if STREAM_OUTPUT.fullmatch(m['name']) and m['name'] not in active}
            pending = self.pending_returns
            if stream and stream.get('released') and stream['address'] in clients:
                address = stream['address']
                client = clients[address]
                monitor = next((m['name'] for m in monitors if m['id'] == client.get('monitor')), None)
                pending[address] = dict(pending[address], target=where(client.get('workspace')), monitor=monitor)
            for address, client in clients.items():
                output = outputs.get(client.get('monitor'))
                if output and address not in self.streams and address not in pending:
                    entry = next((e for e in pending.values() if e.get('output') == output), {})
                    screen = next(m for m in monitors if m['name'] == output)
                    workspace = entry.get('workspace') or where(screen.get('activeWorkspace'))
                    if where(client.get('workspace')) != workspace or not DESTINATION.fullmatch(workspace):
                        continue
                    pending[address] = dict(pick(entry, ('target', 'monitor', 'focused')), output=output)
            saved = self.save_journal()
            if not pending and not outputs:
                self.journal_ready = saved
                return
            if not home_monitor(monitors, ()):
                for name in sorted(outputs.values()):
                    await self.must(['output-remove', name])
                outputs.clear()
                if any(m['name'] in active for m in monitors):
                    self.journal_ready = saved
                    return
                deadline = time.monotonic() + OUTPUT_WAIT
                while not home_monitor(await self.local.request('j/monitors all'), ()):
                    if time.monotonic() >= deadline:
                        raise ValueError('no return monitor')
                    await asyncio.sleep(0.1)
                monitors, clients = await self.stream_state()
            focus = home_monitor(monitors, ((stream or {}).get('focused'),))
            for address, entry in list(pending.items()):
                if address not in clients or await self.return_window(address, entry, monitors, clients[address]):
                    del pending[address]
            for name in sorted(outputs.values()):
                await self.must(['output-remove', name])
            if focus:
                await self.run_action(['focus-monitor', focus])
            self.journal_ready = self.save_journal() and not pending
        except (OSError, ValueError, TimeoutError) as reason:
            log('return windows: %r' % reason)
            self.journal_ready = False

    async def serve_stream(self, sub, message):
        ok, error, stream = False, '', None
        try:
            if not self.control:
                raise ValueError('control off')
            retry = not self.journal_ready and not self.streams
            if retry:
                await self.recover()
            async with self.action_lock:
                if not self.journal_ready or message.get('address') in self.pending_returns:
                    raise ValueError('stream setup failed')
                state = self.local.state
                if retry:
                    monitors, clients = await self.stream_state()
                    state = {'monitors': monitors, 'clients': list(clients.values())}
                stream = stream_request(state, message, self.streams)
                stream.update(output=free_output(state, self.streams), output_id=None, workspace=None,
                              released=False, moved=False, settled=False, closing=False, sender=None,
                              viewer=sub.host, viewer_ip=sub.ip, stats={})
                self.streams[stream['address']] = stream
            await self.prepare(stream, sub.ip)
            ok = True
        except ValueError as reason:
            error = str(reason)
        except (OSError, TimeoutError) as reason:
            error = 'stream setup failed'
            log('stream setup: %r' % reason)
        if not ok and stream is not None and self.streams.get(stream['address']) is stream:
            await self.teardown(stream)
        self.served += ok
        self.refused += not ok
        sub.push(encode({'t': 'done', 'id': message.get('id'), 'ok': ok, 'error': error}))
        self.ui_changed()

    async def prepare(self, stream, viewer_ip):
        binary = await self.streamer.ready()
        name, address = stream['output'], stream['address']
        x, y = output_position(name)
        async with self.action_lock:
            self.require_stream(stream)
            clients = await self.local.request('j/clients')
            if not isinstance(clients, list):
                raise ValueError('stream setup failed')
            client = next((c for c in clients if isinstance(c, dict) and c.get('address') == address), None)
            if client is None or client.get('fullscreen') not in (0, 1, 2, 3):
                raise ValueError('stream setup failed')
            stream['fullscreen'] = client['fullscreen']
            if not self.save_journal():
                raise ValueError('stream setup failed')
            self.require_stream(stream)
            stream['touched'] = True
            await self.must(['output-create', name])
            await self.find_output(name)
            self.require_stream(stream)
            await self.must(['output-mode', name, str(stream['width']), str(stream['height']),
                             ('%.4f' % stream['scale']).rstrip('0').rstrip('.'), str(x), str(y)])
            output = await self.find_output(name, (stream['width'], stream['height']))
            stream['output_id'] = output.get('id')
            stream['workspace'] = where(output.get('activeWorkspace'))
            if not self.save_journal():
                raise ValueError('stream setup failed')
            error = ''
            for attempt in range(PLACE_ATTEMPTS):
                self.require_stream(stream)
                stream['moved'] = True
                ok, error = await self.run_action(['move', address, stream['workspace'], name])
                if ok:
                    break
                await asyncio.sleep(PLACE_SETTLE)
            else:
                raise ValueError(error or 'move failed')
            self.require_stream(stream)
            await self.must(['fullscreen', address, 'set'])
            parent = self.streams.get(stream.get('parent'))
            if parent is not None and parent.get('settled') and not parent.get('closing'):
                await self.run_action(['fullscreen', stream['parent'], 'set'])
            if stream['focused'] and home_monitor(await self.local.request('j/monitors all'), (stream['focused'],)) == stream['focused']:
                await self.run_action(['focus-monitor', stream['focused']])
        self.require_stream(stream)
        stream['sender'] = await asyncio.create_subprocess_exec(
            binary, 'send', '--address', address, '--host', viewer_ip, '--source', self.identity['ip'] or '',
            '--port', str(stream['port']), '--token', stream['token'], '--output', name,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=sys.stderr)
        stream['settled'] = True
        try:
            self.require_stream(stream)
        except ValueError:
            if stream['sender'].returncode is None:
                stream['sender'].kill()
            await stream['sender'].wait()
            raise
        log('streaming %s on %s to %s' % (address, name, viewer_ip))
        asyncio.create_task(self.watch_sender(stream))

    async def watch_sender(self, stream):
        proc = stream['sender']
        while line := await proc.stdout.readline():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if event.get('event') == 'stats':
                stream['stats'] = event
                self.ui_changed()
            elif event.get('event') in ('ended', 'error'):
                log('stream %s: %s' % (stream['address'], event.get('reason') or event.get('message')))
            elif event.get('event') == 'configured':
                stream['encoder'] = event.get('encoder')
            elif event.get('event') == 'focus':
                stream['focus'] = event
                asyncio.create_task(self.stream_focus(stream, event))
            elif event.get('event') == 'keys':
                asyncio.create_task(self.confirm_keys(stream, stream.get('focus'), event['id']))
        await proc.wait()
        await self.teardown(stream)

    async def stream_focus(self, stream, event):
        async with self.action_lock:
            if stream.get('focus') is not event or stream.get('closing') or stream.get('revoked'):
                return
            if event.get('on'):
                event['ok'], _ = await self.run_action(['focus', stream['address']])
            elif stream['focused'] and stream['focused'] != stream['output']:
                await self.run_action(['focus-monitor', stream['focused']])

    async def confirm_keys(self, stream, focus, serial):
        async with self.action_lock:
            ok = False
            try:
                if focus and focus is stream.get('focus') and focus.get('ok'):
                    active = await asyncio.wait_for(self.local.request('j/activewindow'), 0.25)
                    self.require_stream(stream)
                    ok = (focus is stream.get('focus') and focus['ok'] and isinstance(active, dict)
                          and active.get('address') == stream['address'])
            except (OSError, ValueError, TimeoutError, TypeError):
                pass
            proc = stream['sender']
            if not stream['closing'] and proc.returncode is None and not proc.stdin.is_closing():
                proc.stdin.write(serial.to_bytes(4, 'little') + bytes([ok]))

    async def teardown(self, stream):
        if stream.get('closing'):
            return
        stream['closing'] = True
        proc = stream.get('sender')
        if proc is not None and proc.returncode is None:
            proc.terminate()
            try:
                await asyncio.wait_for(proc.wait(), 3)
            except TimeoutError:
                proc.kill()
        address = stream['address']
        if not stream.get('touched'):
            if self.streams.get(address) is stream:
                self.streams.pop(address, None)
            self.ui_changed()
            return
        async with self.action_lock:
            self.streams.pop(address, None)
            if stream.get('moved', True):
                self.pending_returns[address] = pick(stream, RETURN_FIELDS)
            await self.return_windows(stream)
        self.local.dirty.set()
        self.ui_changed()

    async def resize_stream(self, sub, message):
        ok, error = False, ''
        try:
            stream = self.streams.get(message.get('address'))
            if stream is None or not stream['settled'] or stream['closing'] or stream.get('viewer_ip') != sub.ip:
                raise ValueError('not shown')
            width, height = stream_size(message.get('width'), message.get('height'), stream['scale'])
            if (width, height) != (stream['width'], stream['height']):
                x, y = output_position(stream['output'])
                async with self.action_lock:
                    self.require_stream(stream)
                    await self.must(['output-mode', stream['output'], str(width), str(height),
                                     ('%.4f' % stream['scale']).rstrip('0').rstrip('.'), str(x), str(y)])
                stream['width'], stream['height'] = width, height
            ok = True
        except ValueError as reason:
            error = str(reason)
        sub.push(encode({'t': 'done', 'id': message.get('id'), 'ok': ok, 'error': error}))

    async def unstream(self, sub, message):
        stream = self.streams.get(message.get('address'))
        mine = stream is not None and stream.get('viewer_ip') == sub.ip
        if mine:
            await self.teardown(stream)
        sub.push(encode({'t': 'done', 'id': message.get('id'), 'ok': mine or stream is None,
                         'error': '' if mine or stream is None else 'not shown'}))

    def check_streams(self):
        state = self.local.state
        if not state:
            return
        names = {m.get('name') for m in state.get('monitors') or [] if not m.get('disabled')}
        for address, stream in list(self.streams.items()):
            if not stream['settled'] or stream['closing']:
                continue
            client = client_of(state, address)
            if client is None or stream['output'] not in names:
                asyncio.create_task(self.teardown(stream))
            elif client.get('monitor') != stream['output_id']:
                home = next((m for m in state['monitors'] if m.get('id') == client.get('monitor')), None)
                target = where(client.get('workspace'))
                if home and not STREAM_OUTPUT.fullmatch(home['name']) and DESTINATION.fullmatch(target):
                    stream.update(released=True, target=target, monitor=home['name'])
                    self.save_journal()

    async def local_monitor(self):
        try:
            monitors = self.local.state['monitors'] if self.local.state else None
            if monitors is None:
                proc = await asyncio.create_subprocess_exec('hyprctl', '-j', 'monitors', stdout=asyncio.subprocess.PIPE,
                                                            stderr=asyncio.subprocess.DEVNULL)
                out, _ = await asyncio.wait_for(proc.communicate(), 3)
                monitors = json.loads(out)
        except (OSError, ValueError, TimeoutError, KeyError):
            monitors = []
        focused = next((m for m in monitors if m.get('focused') and not m.get('disabled')), None)
        if focused is None:
            return (1920, 1080), 1.0
        scale = float(focused.get('scale') or 1.0)
        return (focused.get('width', 1920) / scale, focused.get('height', 1080) / scale), scale

    def follow(self, peer):
        if peer.status != 'connected' or not peer.control:
            return
        shown = {a for ip, a in self.shown if ip == peer.ip}
        present = {c.get('address') for c in (peer.state or {}).get('clients') or []}
        self.followed = {key for key in self.followed if key[0] != peer.ip or key[1] in present}
        for address, parent in followers(peer.state, shown):
            key = (peer.ip, address)
            owner = self.shown.get((peer.ip, parent))
            if key in self.followed or owner is None or not owner['live']:
                continue
            self.followed.add(key)
            log('following %s from %s opened by %s' % (address, peer.host, parent))
            asyncio.create_task(self.show_here(peer, None, address, parent))

    async def show_here(self, peer, ui_id, address, parent=None):
        if peer.status != 'connected' or not peer.control:
            self.result(peer.ip, ui_id, False, 'control off' if peer.status == 'connected' else 'not connected')
            return
        client = client_of(peer.state, address)
        if client is None:
            self.result(peer.ip, ui_id, False, 'unknown window')
            return
        key = (peer.ip, address)
        if key in self.shown:
            self.result(peer.ip, ui_id, False, 'already shown')
            return
        entry = self.shown[key] = {'host': peer.host, 'stats': {}, 'parent': parent, 'viewer': None, 'live': False}
        try:
            await self.show_window(peer, ui_id, address, client, entry)
        finally:
            self.shown.pop(key, None)
            self.ui_changed()
            for (ip, _), other in list(self.shown.items()):
                if ip == peer.ip and other['parent'] == address and other['viewer'] is not None \
                        and other['viewer'].returncode is None:
                    other['viewer'].terminate()

    async def show_window(self, peer, ui_id, address, client, entry):
        screen, scale = await self.local_monitor()
        size = client.get('size') or [1280, 800]
        width, height, pixel_w, pixel_h = fit_window((size[0], size[1]), screen, scale)
        token = secrets.token_hex(16)
        title = '%s \u00b7 %s' % (peer.host, str(client.get('title') or client.get('class') or 'Window')[:120])
        try:
            binary = await self.streamer.ready()
        except ValueError as reason:
            self.result(peer.ip, ui_id, False, str(reason))
            return
        if not trusted(self.identity, peer.ip):
            self.result(peer.ip, ui_id, False, 'not trusted')
            return
        viewer = entry['viewer'] = await asyncio.create_subprocess_exec(
            binary, 'view', '--bind', self.identity['ip'], '--peer', peer.ip,
            '--token', token, '--title', title, '--width', str(width), '--height', str(height), '--scale', str(scale),
            stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=sys.stderr)
        self.viewers.add(viewer)
        try:
            first = json.loads(await asyncio.wait_for(viewer.stdout.readline(), 10) or b'{}')
            port = first.get('port')
            if first.get('event') != 'port' or type(port) is not int:
                raise ValueError(first.get('message') or 'viewer failed')
            if not trusted(self.identity, peer.ip):
                raise ValueError('not trusted')
            reply = asyncio.get_running_loop().create_future()
            peer.request({'op': 'stream', 'address': address, 'port': port, 'token': token,
                          'width': pixel_w, 'height': pixel_h, 'scale': scale}, reply)
            ok, error, _ = await asyncio.wait_for(reply, STREAM_WAIT)
        except (ValueError, TimeoutError) as reason:
            ok, error = False, str(reason) or 'timed out'
        if not ok:
            if viewer.returncode is None:
                viewer.terminate()
            try:
                await asyncio.wait_for(viewer.wait(), 3)
            except TimeoutError:
                viewer.kill()
                await viewer.wait()
            self.viewers.discard(viewer)
            self.result(peer.ip, ui_id, False, error)
            return
        self.result(peer.ip, ui_id, True, '')
        log('showing %s from %s' % (address, peer.host))
        entry['live'] = True
        self.follow(peer)
        while line := await viewer.stdout.readline():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if event.get('event') == 'stats':
                entry['stats'] = event
                self.ui_changed()
            elif event.get('event') == 'resize' and peer.status == 'connected':
                peer.request({'op': 'stream-resize', 'address': address, 'width': event.get('width'),
                              'height': event.get('height')}, asyncio.get_running_loop().create_future())
        await viewer.wait()
        self.viewers.discard(viewer)
        if peer.status == 'connected':
            peer.request({'op': 'unstream', 'address': address}, asyncio.get_running_loop().create_future())

    async def tailscale(self):
        proc = await asyncio.create_subprocess_exec('tailscale', 'status', '--json', stdout=asyncio.subprocess.PIPE,
                                                    stderr=asyncio.subprocess.DEVNULL)
        try:
            out, _ = await asyncio.wait_for(proc.communicate(), 5)
        except TimeoutError:
            proc.kill()
            await proc.wait()
            raise
        return parse_status(json.loads(out))

    def use_identity(self, identity):
        self.identity = identity
        if identity['ip']:
            self.identity_ready.set()
        else:
            self.identity_ready.clear()
        for sub in list(self.subscribers):
            if not trusted(identity, sub.ip):
                log('dropped %s' % sub.ip)
                self.subscribers.discard(sub)
                sub.writer.transport.abort()
        for stream in list(self.streams.values()):
            if trusted(identity, stream['viewer_ip']):
                continue
            stream['revoked'] = True
            if stream.get('settled'):
                asyncio.create_task(self.teardown(stream))
        for (ip, _), entry in list(self.shown.items()):
            viewer = entry['viewer']
            if viewer is not None and viewer.returncode is None and not trusted(identity, ip):
                viewer.terminate()

    def expire_identity(self):
        self.use_identity({'ip': None, 'user': None, 'host': '', 'peers': {}})

    async def refresh_identity(self):
        async with self.identity_lock:
            try:
                self.use_identity(await self.tailscale())
                if self.identity_end is not None:
                    self.identity_end.cancel()
                self.identity_end = asyncio.get_running_loop().call_later(TRUST_HOLD, self.expire_identity)
            except (OSError, ValueError, TimeoutError, AttributeError, TypeError, KeyError) as error:
                log('tailscale: %r' % error)

    async def discover(self):
        while True:
            await self.refresh_identity()
            if self.show:
                wanted = candidates(self.identity) if self.identity['ip'] else {}
                for ip, p in wanted.items():
                    if ip not in self.peers:
                        self.peers[ip] = Peer(self, ip, p['host'])
                for ip in list(self.peers):
                    if ip not in wanted:
                        self.peers.pop(ip).stop()
            self.ui_changed()
            await asyncio.sleep(DISCOVER_EVERY)

    async def serve(self):
        while True:
            await self.identity_ready.wait()
            ip = self.identity['ip']
            try:
                server = await asyncio.start_server(self.accept, host=ip, port=self.port, reuse_address=True,
                                                    limit=MAX_LINE)
            except OSError as error:
                log('listen %s:%d: %r' % (ip, self.port, error))
                await asyncio.sleep(2)
                continue
            self.bound = ip
            self.ui_changed()
            async with server:
                while self.identity['ip'] == ip:
                    await asyncio.sleep(DISCOVER_EVERY)
            self.bound = None

    async def accept(self, reader, writer):
        ip = (writer.get_extra_info('peername') or ('',))[0]
        if not trusted(self.identity, ip) and self.identity_lock.locked():
            if self.waiting < MAX_WAITING:
                self.waiting += 1
                try:
                    async with self.identity_lock:
                        pass
                finally:
                    self.waiting -= 1
        elif not trusted(self.identity, ip) and time.monotonic() - self.identity_asked > 1:
            self.identity_asked = time.monotonic()
            await self.refresh_identity()
        if not trusted(self.identity, ip):
            log('rejected %s' % ip)
            writer.close()
            return
        sub = Subscriber(writer, self.identity['peers'][ip]['host'], ip)
        if ip in self.peers:
            self.peers[ip].wake()
        try:
            writer.write(encode({'t': 'hello', 'v': PROTOCOL, 'host': self.local.host, 'control': self.control}))
            if self.local.line:
                sub.push(self.local.line)
            self.subscribers.add(sub)
            self.watched.set()
            self.ui_changed()
            while line := await asyncio.wait_for(reader.readline(), DEAD_AFTER):
                if sub not in self.subscribers:
                    break
                message = json.loads(line)
                kind = message.get('t')
                if kind == 'ping':
                    sub.push(encode({'t': 'pong', 'id': message.get('id')}))
                elif kind == 'act' and message.get('op') == 'stream':
                    asyncio.create_task(self.serve_stream(sub, message))
                elif kind == 'act' and message.get('op') == 'stream-resize':
                    asyncio.create_task(self.resize_stream(sub, message))
                elif kind == 'act' and message.get('op') == 'unstream':
                    asyncio.create_task(self.unstream(sub, message))
                elif kind == 'act' and message.get('op') == 'launch':
                    asyncio.create_task(self.serve_launch(sub, message))
                elif kind == 'apps':
                    asyncio.create_task(self.send_apps(sub))
                elif kind == 'act':
                    asyncio.create_task(self.serve_action(sub, message))
                elif kind == 'icons':
                    for ident in (message.get('ids') or [])[:MAX_ICON_REQUEST]:
                        data = self.read_icon(ident)
                        if data:
                            sub.push(encode({'t': 'icon', 'id': ident, 'data': data}))
                            await writer.drain()
        except (OSError, ValueError, TimeoutError, AttributeError):
            pass
        finally:
            self.subscribers.discard(sub)
            writer.close()
            self.ui_changed()

    async def serve_action(self, sub, message):
        ok, error = False, ''
        try:
            if not self.control:
                raise ValueError('control off')
            argv = plan_action(self.local.state, message)
            async with self.action_lock:
                self.require(sub)
                ok, error = await self.run_action(argv)
            if ok and argv[0] == 'close' and not await wait_closed(self.local.request, argv[1]):
                ok, error = False, 'close pending'
            if ok and argv[0] == 'media':
                await asyncio.sleep(0.3)
                found = await asyncio.to_thread(self.local.media.collect)
                self.local.media_cache = found if self.subscribers else []
            log('%s ran %s: %s' % (sub.host, ' '.join(argv), 'ok' if ok else error))
        except ValueError as reason:
            error = str(reason)
        except OSError as reason:
            error = 'cannot run action: %s' % reason.strerror
        except TimeoutError:
            error = 'timed out'
        if ok:
            self.served += 1
        else:
            self.refused += 1
        sub.push(encode({'t': 'done', 'id': message.get('id'), 'ok': ok, 'error': error}))
        self.local.dirty.set()
        self.ui_changed()

    async def run_action(self, argv, timeout=ACTION_TIMEOUT, output=None):
        if argv[0] == 'monitor':
            command = [sys.executable, '-B', self.monitor_action] + argv[1:]
        elif argv[0] == 'media':
            command = [sys.executable, '-B', self.local.media.__file__, 'toggle'] + argv[1:]
        else:
            command = ['bash', self.action] + argv
        proc = await asyncio.create_subprocess_exec(
            *command, stdin=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.DEVNULL if output is None else asyncio.subprocess.PIPE)
        try:
            out, err = await asyncio.wait_for(proc.communicate(), timeout)
        except TimeoutError:
            proc.kill()
            await proc.wait()
            return False, 'timed out'
        if output is not None and out:
            output.append(out.decode(errors='replace').strip())
        text = err.decode(errors='replace').strip()
        if text and self.state_dir:
            try:
                os.makedirs(self.state_dir, exist_ok=True)
                with open(os.path.join(self.state_dir, 'actions.log'), 'a') as f:
                    f.write(text + '\n')
            except OSError:
                pass
        lines = text.splitlines()
        return proc.returncode == 0, ('' if proc.returncode == 0 else (lines[-1] if lines else 'failed'))[:200]

    def result(self, ip, ui_id, ok, error):
        self.emit({'t': 'result', 'device': ip, 'id': ui_id, 'ok': ok, 'error': error})

    def read_icon(self, ident):
        if not isinstance(ident, str) or not ICON_ID.match(ident):
            return None
        try:
            with open(self.local.icon_path(ident), 'rb') as f:
                raw = f.read(MAX_ICON + 1)
        except OSError:
            return None
        return base64.b64encode(raw).decode() if raw and len(raw) <= MAX_ICON else None

    def view(self):
        samples = list(self.local.snapshot_ms)
        return {
            't': 'peers',
            'local': {
                'host': self.local.host, 'ip': self.identity['ip'], 'port': self.port, 'sharing': self.share,
                'listening': self.bound is not None, 'showing': self.show, 'control': self.control,
                'streams': len(self.streams),
                'streaming': [{'host': s['viewer'], 'stats': s.get('stats') or {}} for s in self.streams.values()],
                'showing': [{'host': e['host'], 'stats': e['stats']} for e in self.shown.values() if e['live']],
                'actionsServed': self.served, 'actionsRefused': self.refused,
                'watchers': sorted({s.host for s in self.subscribers}),
                'sent': sum(s.sent for s in self.subscribers),
                'events': self.local.events, 'snapshots': self.local.snapshots, 'changes': self.local.changes,
                'snapshotMs': round(sum(samples) / len(samples), 2) if samples else None,
            },
            'peers': sorted((p.view() for p in self.peers.values()), key=lambda v: v['host'].lower()),
        }

    async def ui(self):
        while True:
            try:
                await asyncio.wait_for(self.ui_dirty.wait(), UI_TICK)
            except TimeoutError:
                pass
            self.ui_dirty.clear()
            if self.visible:
                sys.stdout.write(json.dumps(self.view(), separators=(',', ':'), ensure_ascii=False) + '\n')
                sys.stdout.flush()
            await asyncio.sleep(UI_THROTTLE)

    async def commands(self):
        reader = asyncio.StreamReader()
        await asyncio.get_running_loop().connect_read_pipe(lambda: asyncio.StreamReaderProtocol(reader), sys.stdin)
        while line := await reader.readline():
            words = line.decode(errors='replace').split()
            if words[:1] == ['visible']:
                self.visible = words[1:2] == ['1']
                if self.visible:
                    for peer in self.peers.values():
                        peer.ask_apps()
                self.ui_changed()
            elif words[:1] == ['act']:
                try:
                    message = json.loads(line.decode(errors='replace').split(None, 1)[1])
                    peer = self.peers.get(message.get('device'))
                    ui_id = message.get('id')
                except (ValueError, IndexError, AttributeError):
                    continue
                if peer is None:
                    self.result(message.get('device'), ui_id, False, 'unknown device')
                else:
                    peer.act(ui_id, message)
            elif words[:1] == ['show']:
                try:
                    message = json.loads(line.decode(errors='replace').split(None, 1)[1])
                    peer = self.peers.get(message.get('device'))
                    ui_id = message.get('id')
                    address = message.get('address')
                except (ValueError, IndexError, AttributeError):
                    continue
                if peer is None:
                    self.result(message.get('device'), ui_id, False, 'unknown device')
                else:
                    asyncio.create_task(self.show_here(peer, ui_id, address))
            elif words[:1] == ['launch']:
                try:
                    message = json.loads(line.decode(errors='replace').split(None, 1)[1])
                    peer = self.peers.get(message.get('device'))
                    ui_id = message.get('id')
                except (ValueError, IndexError, AttributeError):
                    continue
                if peer is None:
                    self.result(message.get('device'), ui_id, False, 'unknown device')
                else:
                    asyncio.create_task(self.launch_remote(peer, ui_id, message))

    async def run(self):
        loop = asyncio.get_running_loop()
        main = asyncio.current_task()
        loop.add_signal_handler(signal.SIGTERM, main.cancel)
        await self.recover(30)
        tasks = [asyncio.create_task(self.discover()), asyncio.create_task(self.ui()),
                 asyncio.create_task(self.streamer.warm())]
        if self.share:
            tasks += [asyncio.create_task(self.local.run()), asyncio.create_task(self.serve())]
        try:
            await self.commands()
        except asyncio.CancelledError:
            pass
        finally:
            for viewer in list(self.viewers):
                if viewer.returncode is None:
                    viewer.terminate()
            if self.streams:
                try:
                    await asyncio.wait_for(asyncio.gather(*(self.teardown(s) for s in list(self.streams.values()))), 8)
                except (TimeoutError, OSError):
                    pass
            for task in tasks:
                task.cancel()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', type=int, default=PORT)
    parser.add_argument('--share', action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument('--show', action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument('--control', action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument('--state', default=os.path.join(
        os.environ.get('XDG_STATE_HOME') or os.path.expanduser('~/.local/state'), 'super-d'))
    here = os.path.dirname(os.path.abspath(__file__))
    parser.add_argument('--action', default=os.path.join(here, 'window-action.sh'))
    parser.add_argument('--monitor-action', default=os.path.join(here, 'monitor-action.py'))
    parser.add_argument('--streamer', default='')
    parser.add_argument('--native', default=os.path.join(here, 'native'))
    parser.add_argument('--cache', default=os.path.join(
        os.environ.get('XDG_CACHE_HOME') or os.path.expanduser('~/.cache'), 'super-d'))
    args = parser.parse_args()
    for path in (args.state, args.cache):
        os.makedirs(path, mode=0o700, exist_ok=True)
        os.chmod(path, 0o700)
    try:
        asyncio.run(Hub(args).run())
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()
