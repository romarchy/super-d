#!/usr/bin/env python3
import glob
import hashlib
import json
import os
import shutil
import sqlite3
import struct
import sys
import tempfile
import time

BROWSERS = {
    'brave-browser': '~/.config/BraveSoftware/Brave-Browser',
    'chromium': '~/.config/chromium',
    'google-chrome': '~/.config/google-chrome',
}

SET_TAB_WINDOW = 0
SET_TAB_INDEX = 2
UPDATE_NAVIGATION = 6
SET_SELECTED_NAVIGATION = 7
SET_SELECTED_TAB = 8
SET_WINDOW_TYPE = 9
SET_PINNED = 12
TAB_CLOSED = 16
WINDOW_CLOSED = 17
NORMAL_WINDOW = 0


class Pickle:
    def __init__(self, data):
        self.data = data
        self.pos = 4

    def int(self):
        value = struct.unpack_from('<i', self.data, self.pos)[0]
        self.pos += 4
        return value

    def bytes(self, size):
        value = self.data[self.pos:self.pos + size]
        self.pos += (size + 3) & ~3
        return value

    def string(self):
        return self.bytes(self.int()).decode('utf-8', 'replace')

    def string16(self):
        return self.bytes(self.int() * 2).decode('utf-16-le', 'replace')


def commands(path):
    with open(path, 'rb') as f:
        data = f.read()
    if len(data) < 8 or data[:4] != b'SNSS' or struct.unpack_from('<i', data, 4)[0] not in (1, 3):
        return
    pos = 8
    while pos + 2 <= len(data):
        size = struct.unpack_from('<H', data, pos)[0]
        pos += 2
        if size == 0 or pos + size > len(data):
            return
        yield data[pos], data[pos + 1:pos + size]
        pos += size


def session(path):
    tabs = {}
    windows = {}

    def tab(tab_id):
        return tabs.setdefault(tab_id, {'window': None, 'index': 0, 'nav': 0, 'navs': {}, 'pinned': False})

    def window(window_id):
        return windows.setdefault(window_id, {'selected': 0, 'type': NORMAL_WINDOW})

    for kind, body in commands(path):
        try:
            if kind == SET_TAB_WINDOW:
                window_id, tab_id = struct.unpack_from('<ii', body)
                tab(tab_id)['window'] = window_id
                window(window_id)
            elif kind == SET_TAB_INDEX:
                tab_id, index = struct.unpack_from('<ii', body)
                tab(tab_id)['index'] = index
            elif kind == UPDATE_NAVIGATION:
                p = Pickle(body)
                tab_id, index = p.int(), p.int()
                url = p.string()
                title = p.string16()
                tab(tab_id)['navs'][index] = (url, title)
            elif kind == SET_SELECTED_NAVIGATION:
                tab_id, index = struct.unpack_from('<ii', body)
                tab(tab_id)['nav'] = index
            elif kind == SET_SELECTED_TAB:
                window_id, index = struct.unpack_from('<ii', body)
                window(window_id)['selected'] = index
            elif kind == SET_WINDOW_TYPE:
                window_id, value = struct.unpack_from('<ii', body)
                window(window_id)['type'] = value
            elif kind == SET_PINNED:
                tab_id, pinned = struct.unpack_from('<i?', body)
                tab(tab_id)['pinned'] = pinned
            elif kind == TAB_CLOSED:
                tabs.pop(struct.unpack_from('<i', body)[0], None)
            elif kind == WINDOW_CLOSED:
                windows.pop(struct.unpack_from('<i', body)[0], None)
        except (struct.error, IndexError, UnicodeDecodeError):
            continue

    out = []
    for window_id, info in windows.items():
        if info['type'] != NORMAL_WINDOW:
            continue
        members = sorted((t for t in tabs.values() if t['window'] == window_id and t['navs']), key=lambda t: t['index'])
        if not members:
            continue
        entries = []
        for t in members:
            url, title = t['navs'].get(t['nav']) or t['navs'][max(t['navs'])]
            entries.append({'title': title or url, 'url': url, 'pinned': t['pinned']})
        out.append({'selected': min(info['selected'], len(entries) - 1), 'tabs': entries})
    return out


def stale(path):
    try:
        info = os.stat(path)
    except FileNotFoundError:
        return True
    return info.st_size == 0 and time.time() - info.st_mtime > 300


def favicons(profile, urls, cache):
    found = {url: os.path.join(cache, hashlib.sha1(url.encode()).hexdigest()[:20] + '.png') for url in urls}
    missing = [url for url, path in found.items() if stale(path)]
    source = os.path.join(profile, 'Favicons')
    if missing and os.path.exists(source):
        with tempfile.TemporaryDirectory() as tmp:
            copy = os.path.join(tmp, 'Favicons')
            shutil.copyfile(source, copy)
            db = sqlite3.connect(copy)
            try:
                for url in missing:
                    row = db.execute(
                        'SELECT b.image_data FROM icon_mapping m JOIN favicon_bitmaps b ON b.icon_id = m.icon_id '
                        'WHERE m.page_url = ? ORDER BY b.width DESC LIMIT 1', (url,)).fetchone()
                    with open(found[url], 'wb') as f:
                        f.write(row[0] if row and row[0] else b'')
            except sqlite3.Error:
                pass
            finally:
                db.close()
    return {url: path for url, path in found.items() if os.path.exists(path) and os.path.getsize(path)}


def cache_dir():
    return os.path.join(os.environ.get('XDG_CACHE_HOME') or os.path.expanduser('~/.cache'),
                        'super-d', 'favicons')


def collect():
    cache = cache_dir()
    os.makedirs(cache, mode=0o700, exist_ok=True)
    for path in (os.path.dirname(cache), cache):
        os.chmod(path, 0o700)
    result = []
    for cls, root in BROWSERS.items():
        for profile in glob.glob(os.path.join(os.path.expanduser(root), '*', 'Sessions')):
            files = glob.glob(os.path.join(profile, 'Session_*'))
            if not files:
                continue
            windows = session(max(files, key=os.path.getmtime))
            urls = {t['url'] for w in windows for t in w['tabs']}
            icons = favicons(os.path.dirname(profile), urls, cache)
            for w in windows:
                for t in w['tabs']:
                    t['icon'] = icons.get(t['url'], '')
                result.append({'browser': cls, **w})
    return result


def main():
    json.dump(collect(), sys.stdout, ensure_ascii=False)


if __name__ == '__main__':
    main()
