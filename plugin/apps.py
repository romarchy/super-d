#!/usr/bin/env python3
import json
import os
import re
import sys

sys.dont_write_bytecode = True

APP_ID = re.compile(r'^[A-Za-z0-9_.+-]{1,128}$')
CLASS = re.compile(r'^[a-z0-9_.+-]{1,96}$')
MAX_APPS = 2000
MAX_FILE = 256 * 1024


def data_dirs(env=None):
    env = os.environ if env is None else env
    home = env.get('HOME') or os.path.expanduser('~')
    dirs = [env.get('XDG_DATA_HOME') or os.path.join(home, '.local', 'share')]
    dirs += [d for d in (env.get('XDG_DATA_DIRS') or '/usr/local/share:/usr/share').split(':') if d]
    dirs.append(os.path.join(home, '.nix-profile', 'share'))
    return [os.path.join(d, 'applications') for d in dirs]


def desktop_names(env=None):
    env = os.environ if env is None else env
    names = []
    for key in ('XDG_CURRENT_DESKTOP', 'XDG_SESSION_DESKTOP', 'DESKTOP_SESSION'):
        names += [n for n in (env.get(key) or '').split(':') if n]
    return names


def locales(env=None):
    env = os.environ if env is None else env
    raw = (env.get('LC_ALL') or env.get('LC_MESSAGES') or env.get('LANG') or '').split('.')[0].split('@')[0]
    if not raw or raw in ('C', 'POSIX'):
        return []
    return [raw, raw.split('_')[0]] if '_' in raw else [raw]


def hidden_ids(env=None):
    env = os.environ if env is None else env
    path = os.path.join(env.get('OMARCHY_PATH') or '/usr/share/omarchy', 'default', 'omarchy', 'launcher.hides')
    try:
        with open(path) as f:
            lines = f.read().splitlines()
    except OSError:
        return set()
    return {line.strip().removesuffix('.desktop') for line in lines if line.strip()}


def parse_entry(text):
    fields, inside = {}, False
    for line in text.splitlines():
        line = line.strip()
        if line.startswith('['):
            inside = line == '[Desktop Entry]'
            continue
        if inside and '=' in line and not line.startswith('#'):
            key, value = line.split('=', 1)
            fields.setdefault(key.strip(), value.strip())
    return fields


def listed(names, value):
    return bool(set(names) & {v for v in value.split(';') if v})


def visible(fields, names):
    if fields.get('Type', 'Application') != 'Application':
        return False
    if fields.get('Hidden') == 'true' or fields.get('NoDisplay') == 'true':
        return False
    if fields.get('OnlyShowIn') and not listed(names, fields['OnlyShowIn']):
        return False
    if fields.get('NotShowIn') and listed(names, fields['NotShowIn']):
        return False
    return bool(fields.get('Exec'))


def localized(fields, key, langs):
    for lang in langs:
        if fields.get('%s[%s]' % (key, lang)):
            return fields['%s[%s]' % (key, lang)]
    return fields.get(key, '')


def classes(app_id, fields):
    found = [fields.get('StartupWMClass', ''), app_id, app_id.rsplit('.', 1)[-1]]
    launch = fields.get('Exec', '')
    command = next((w for w in launch.split() if '=' not in w and w != 'env'), '')
    executable = os.path.basename(command).strip('"\'').lower()
    found.append(executable)
    found += re.findall(r'''--(?:app-id|class)[= ]["']?([^\s"']+)''', launch)
    app = re.search(r'''(?:\bwebapp["']?|--app)(?:\s+|=|$)["']?([^\s"']*)''', launch)
    out = []
    if app:
        url = re.fullmatch(r'https?://([a-z0-9.-]+)(?::[0-9]+)?(/[\w.@+/-]*)?(?:[?#].*)?', app[1], re.I | re.ASCII)
        if url:
            path = (url[2] or '/').replace('/', '_')
            out.append(('*-' + url[1] + '_' + path).lower())
    browsers = {'chromium', 'chromium-browser', 'chrome', 'google-chrome', 'google-chrome-stable',
                'brave-browser', 'brave', 'vivaldi', 'vivaldi-stable', 'microsoft-edge', 'microsoft-edge-stable',
                'opera', 'helium', 'firefox'}
    web_app = app or re.search(r'--app-id[= ]', launch) and any(name.lower() in browsers for name in found)
    for name in found:
        name = name.lower()
        if web_app and (name == executable or name in browsers):
            continue
        if CLASS.match(name) and name not in out:
            out.append(name)
    while len(','.join(out)) > 400:
        out.pop()
    return out


def entry(app_id, fields, langs):
    name = localized(fields, 'Name', langs) or app_id
    return {'id': app_id, 'name': name[:120], 'generic': localized(fields, 'GenericName', langs)[:120],
            'keywords': localized(fields, 'Keywords', langs).replace(';', ' ').strip()[:240],
            'icon': fields.get('Icon', '')[:240], 'classes': classes(app_id, fields)}


def scan(dirs, names, hides, langs):
    seen, apps = set(), []
    for base in dirs:
        if not os.path.isdir(base):
            continue
        paths = []
        for root, _, files in os.walk(base, followlinks=True):
            paths += [os.path.join(root, f) for f in files if f.endswith('.desktop')]
        for path in sorted(paths):
            app_id = os.path.relpath(path, base)[:-len('.desktop')].replace('/', '-')
            if app_id in seen:
                continue
            seen.add(app_id)
            if not APP_ID.match(app_id) or app_id in hides:
                continue
            try:
                if os.path.getsize(path) > MAX_FILE:
                    continue
                with open(path, encoding='utf-8', errors='replace') as f:
                    fields = parse_entry(f.read())
            except OSError:
                continue
            if visible(fields, names):
                apps.append(entry(app_id, fields, langs))
    apps.sort(key=lambda a: (a['name'].lower(), a['id']))
    return apps[:MAX_APPS]


def installed(env=None):
    return scan(data_dirs(env), desktop_names(env), hidden_ids(env), locales(env))


if __name__ == '__main__':
    json.dump(installed(), sys.stdout, separators=(',', ':'), ensure_ascii=False)
