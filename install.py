#!/usr/bin/env python3
"""Install a validated snapshot of the plugin into the Omarchy plugin directory."""
import argparse
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

PLUGIN_ID = 'romarchy.super-d'
ROOT = Path(__file__).resolve().parent


def run(*args):
    subprocess.run(args, check=True, timeout=25)


def shell(*args, attempts=30):
    for attempt in range(attempts):
        try:
            return run(*args)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            if attempt == attempts - 1:
                raise
            time.sleep(2)


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + '\n')


def release_name():
    """Name the snapshot by content so the shell loads changed QML from a new URL."""
    digest = hashlib.sha256()
    for file in sorted((ROOT / 'plugin').rglob('*')):
        if file.is_file() and '__pycache__' not in file.parts and 'build' not in file.parts:
            digest.update(str(file.relative_to(ROOT)).encode())
            digest.update(file.read_bytes())
    return 'build-' + digest.hexdigest()[:16]


def install(uninstall=False):
    config = Path(os.environ.get('XDG_CONFIG_HOME', Path.home() / '.config')) / 'omarchy'
    target = config / 'plugins' / PLUGIN_ID
    backup = Path.home() / '.local/state/super-d/backups' / datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    backup.mkdir(parents=True)
    shutil.copy2(config / 'shell.json', backup / 'shell.json')
    if uninstall:
        run('omarchy', 'plugin', 'disable', PLUGIN_ID)
        print(f'Disabled {PLUGIN_ID}. Plugin files retained. Backup: {backup}')
        return
    run('omarchy', 'plugin', 'validate', str(ROOT))
    if target.exists():
        manifest = json.loads((target / 'manifest.json').read_text())
        if manifest.get('id') != PLUGIN_ID:
            raise RuntimeError(f'Unexpected plugin at destination: {target}')
        if (target / '.git').exists():
            raise RuntimeError('Use git pull for a Git-managed installation; the snapshot installer preserves it.')
        shutil.copytree(target, backup / 'plugin')
    # The overlay reads its font size from here and logs a warning when the file
    # is missing. An empty object keeps the default size.
    view = Path(os.environ.get('XDG_STATE_HOME', Path.home() / '.local/state')) / 'super-d/view.json'
    if not view.exists():
        write_json(view, {})
    target.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix='.super-d-', dir=target.parent))
    previous = target.with_name('.super-d-previous-' + backup.name)
    try:
        release = release_name()
        shutil.copytree(ROOT / 'plugin', stage / release / 'plugin', ignore=shutil.ignore_patterns('__pycache__', '*.pyc', 'build'))
        shutil.copy2(ROOT / 'LICENSE', stage / 'LICENSE')
        manifest = json.loads((ROOT / 'manifest.json').read_text())
        manifest['entryPoints']['overlay'] = release + '/plugin/Overlay.qml'
        manifest['entryPoints']['barWidget'] = release + '/plugin/BarWidget.qml'
        write_json(stage / 'manifest.json', manifest)
        run('omarchy', 'plugin', 'validate', str(stage))
        if target.exists():
            target.rename(previous)
        stage.rename(target)
        shell('omarchy-shell', 'shell', 'rescanPlugins')
        shell('omarchy', 'plugin', 'enable', PLUGIN_ID)
    except Exception:
        if previous.exists():
            if target.exists():
                shutil.rmtree(target)
            previous.rename(target)
        shutil.copy2(backup / 'shell.json', config / 'shell.json')
        shell('omarchy-shell', 'shell', 'rescanPlugins')
        raise
    finally:
        if stage.exists():
            shutil.rmtree(stage)
    if previous.exists():
        shutil.rmtree(previous)
    print(f'Installed: {target}\nBackup: {backup}\nOpen with: omarchy-shell shell toggle {PLUGIN_ID}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--uninstall', action='store_true')
    install(parser.parse_args().uninstall)
