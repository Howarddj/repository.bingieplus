# -*- coding: utf-8 -*-
"""Theme handling for Seren and its forks (Prism, ...).

Those add-ons keep custom themes in
    special://profile/addon_data/<addon>/skins/<theme name>/   (theme files)
    special://profile/addon_data/<addon>/skins.db              (table "skins", one row active)
and show the active one in their setting "skin.active" ("<name> - <version>").

A *theme add-on* is a normal Kodi add-on (so it can live in any repository)
that carries such a theme. Its id contains ".theme." (e.g. seren.theme.bingie)
and it lists the video add-on(s) it themes in <requires> (optional="true" when
it supports several). The theme itself is a folder in the add-on that contains
resources/skins/meta.json - exactly what a Seren theme zip contains.
"""
import collections
import hashlib
import json
import os
import re
import shutil
import sqlite3
import time

import xbmc
import xbmcaddon
import xbmcgui

from resources.lib import kodiutils as ku

KNOWN_TARGETS = ['plugin.video.seren', 'plugin.video.prism']
SKIN_MANAGER_FILE = os.path.join('resources', 'lib', 'database', 'skinManager', '__init__.py')
STATE_FILE = os.path.join(ku.PROFILE, 'state.json')


# --------------------------------------------------------------------------
# State (what we installed where, Kodi-skin mappings)
# --------------------------------------------------------------------------
def load_state():
    try:
        with open(STATE_FILE, 'r') as handle:
            state = json.load(handle)
    except (IOError, OSError, ValueError):
        state = {}
    state.setdefault('themes', {})      # theme addon id -> {version, skin_name, targets, removed}
    state.setdefault('mappings', {})    # target id -> {kodi skin id: theme skin_name}
    state.setdefault('last_kodi_skin', None)
    return state


def save_state(state):
    ku.ensure_dir(ku.PROFILE)
    tmp = STATE_FILE + '.tmp'
    with open(tmp, 'w') as handle:
        json.dump(state, handle, indent=2)
    os.replace(tmp, STATE_FILE)


class Lock(object):
    """Cross-process lock (service + plugin calls) via a home window property."""
    PROP = 'videothemes.lock'

    def __enter__(self):
        win = xbmcgui.Window(10000)
        deadline = time.time() + 20
        while win.getProperty(self.PROP) and time.time() < deadline:
            xbmc.sleep(200)
        win.setProperty(self.PROP, str(time.time()))
        return self

    def __exit__(self, *args):
        xbmcgui.Window(10000).clearProperty(self.PROP)


# --------------------------------------------------------------------------
# Targets (Seren, Prism, any other fork with the same theme manager)
# --------------------------------------------------------------------------
class Target(object):
    def __init__(self, addon_id, path):
        self.id = addon_id
        self.path = path
        self.name = addon_id
        try:
            self.name = xbmcaddon.Addon(addon_id).getAddonInfo('name')
        except Exception:
            pass
        self.name = re.sub(r'\[/?[A-Z]+[^\]]*\]', '', self.name)
        self.userdata = ku.translate('special://profile/addon_data/%s/' % addon_id)
        self.skins_path = os.path.join(self.userdata, 'skins')
        self.db_path = os.path.join(self.userdata, 'skins.db')
        self.default_name, self.seed = self._read_defaults()

    def _read_defaults(self):
        default_name, seed = '%s Default' % self.name, ('1.0.1', 'Nixgates', '1')
        try:
            with open(os.path.join(self.path, SKIN_MANAGER_FILE), 'r') as handle:
                source = handle.read()
            match = re.search(r'DEFAULT_SKIN_NAME\s*=\s*["\']([^"\']+)["\']', source)
            if match:
                default_name = match.group(1)
            match = re.search(r'"default_seed"\s*:\s*\[\[\s*DEFAULT_SKIN_NAME\s*,\s*"([^"]*)"\s*,\s*"([^"]*)"\s*,'
                              r'\s*"([^"]*)"', source)
            if match:
                seed = match.groups()
        except (IOError, OSError):
            pass
        return default_name, seed

    # -- database ----------------------------------------------------------
    def _schema(self):
        return {'skins': {
            'columns': collections.OrderedDict([
                ('skin_name', ['TEXT', 'NOT NULL', 'PRIMARY KEY']),
                ('version', ['TEXT', 'NOT NULL']),
                ('author', ['TEXT', 'NOT NULL']),
                ('active', ['TEXT', 'NOT NULL']),
                ('remote_meta', ['TEXT']),
                ('update_directory', ['TEXT']),
            ]),
            'table_constraints': ['UNIQUE(skin_name)'],
            'default_seed': [[self.default_name, self.seed[0], self.seed[1], self.seed[2], None, None]],
        }}

    def _connect(self):
        ku.ensure_dir(self.userdata)
        fresh = not os.path.isfile(self.db_path)
        conn = sqlite3.connect(self.db_path, timeout=30, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute('CREATE TABLE IF NOT EXISTS [skins](skin_name TEXT NOT NULL PRIMARY KEY, version TEXT NOT NULL,'
                     ' author TEXT NOT NULL, active TEXT NOT NULL, remote_meta TEXT, update_directory TEXT,'
                     ' UNIQUE(skin_name))')
        conn.execute('INSERT OR IGNORE INTO skins VALUES (?,?,?,?,?,?)',
                     (self.default_name, self.seed[0], self.seed[1],
                      '1' if fresh else '0', None, None))
        if fresh:
            # The add-on rebuilds (wipes) skins.db when this checksum file is missing or differs.
            checksum = hashlib.md5(json.dumps(self._schema(), sort_keys=True).encode('utf-8')).hexdigest()
            with open(self.db_path + '.md5', 'w') as handle:
                handle.write(checksum)
        return conn

    def installed(self):
        conn = self._connect()
        try:
            return [dict(r) for r in conn.execute('SELECT * FROM skins')]
        finally:
            conn.close()

    def active(self):
        rows = [r for r in self.installed() if r['active'] == '1']
        return rows[0]['skin_name'] if rows else self.default_name

    def register(self, meta):
        conn = self._connect()
        try:
            row = conn.execute('SELECT active FROM skins WHERE skin_name=?', (meta['skin_name'],)).fetchone()
            if row:
                conn.execute('UPDATE skins SET version=?, author=?, remote_meta=NULL, update_directory=NULL '
                             'WHERE skin_name=?', (meta['version'], meta['author'], meta['skin_name']))
            else:
                conn.execute('INSERT INTO skins VALUES (?,?,?,?,NULL,NULL)',
                             (meta['skin_name'], meta['version'], meta['author'], '0'))
        finally:
            conn.close()
        if self.active() == meta['skin_name']:
            self._set_label(meta['skin_name'], meta['version'])

    def unregister(self, skin_name):
        if self.active() == skin_name:
            self.activate(self.default_name)
        conn = self._connect()
        try:
            conn.execute('DELETE FROM skins WHERE skin_name=?', (skin_name,))
        finally:
            conn.close()
        shutil.rmtree(os.path.join(self.skins_path, skin_name), ignore_errors=True)

    def activate(self, skin_name):
        conn = self._connect()
        try:
            row = conn.execute('SELECT version FROM skins WHERE skin_name=?', (skin_name,)).fetchone()
            if not row:
                return False
            conn.execute("UPDATE skins SET active='0'")
            conn.execute("UPDATE skins SET active='1' WHERE skin_name=?", (skin_name,))
        finally:
            conn.close()
        self._set_label(skin_name, row['version'])
        return True

    def _set_label(self, skin_name, version):
        try:
            xbmcaddon.Addon(self.id).setSetting('skin.active', '%s - %s' % (skin_name, version))
        except Exception as exc:
            ku.log('Could not update %s skin.active setting: %s' % (self.id, exc), xbmc.LOGWARNING)


def targets():
    """Installed add-ons that have the Seren style theme manager. {id: Target}"""
    found = {}
    for addon_id, info in ku.installed_addons().items():
        if not addon_id.startswith('plugin.video.'):
            continue
        details = ku.jsonrpc('Addons.GetAddonDetails', {'addonid': addon_id, 'properties': ['path']})
        path = ((details.get('result') or {}).get('addon') or {}).get('path')
        if path and os.path.isfile(os.path.join(ku.translate(path), SKIN_MANAGER_FILE)):
            found[addon_id] = Target(addon_id, ku.translate(path))
    return found


# --------------------------------------------------------------------------
# Theme add-ons
# --------------------------------------------------------------------------
def is_theme_package(pkg, target_ids=()):
    """Is this addons.xml entry a theme add-on? Returns the list of target ids it themes."""
    addon_id = pkg['id'].lower()
    if '.theme.' not in addon_id and not addon_id.startswith('theme.'):
        return []
    known = set(target_ids) | set(KNOWN_TARGETS)
    wanted = [r['id'] for r in pkg.get('requires', []) if r['id'] in known]
    if not wanted:
        prefix = addon_id.split('.theme.')[0]
        guess = 'plugin.video.' + prefix
        if guess in known:
            wanted = [guess]
    return wanted


def theme_name_key(text):
    return re.sub(r'[^a-z0-9]', '', (text or '').lower())


def find_theme_root(addon_path):
    """Folder inside the add-on that holds resources/skins/meta.json."""
    for root, dirs, files in os.walk(addon_path):
        depth = root[len(addon_path):].count(os.sep)
        if depth > 5:
            dirs[:] = []
            continue
        if 'meta.json' in files and root.replace('\\', '/').endswith('resources/skins'):
            return os.path.dirname(os.path.dirname(root))
    return None


def read_theme_addon(addon_id):
    """Inspect an installed theme add-on. Returns dict or None."""
    path = ku.translate('special://home/addons/%s/' % addon_id)
    addon_xml = os.path.join(path, 'addon.xml')
    if not os.path.isfile(addon_xml):
        return None
    root = find_theme_root(path.rstrip('/\\'))
    if not root:
        return None
    with open(os.path.join(root, 'resources', 'skins', 'meta.json'), 'r') as handle:
        meta = json.load(handle)
    with open(addon_xml, 'rb') as handle:
        xml = handle.read().decode('utf-8', 'ignore')
    version = re.search(r'<addon[^>]*\sversion="([^"]+)"', xml)
    requires = re.findall(r'<import[^>]*addon="([^"]+)"', xml)
    pkg = {'id': addon_id, 'requires': [{'id': r} for r in requires]}
    meta.setdefault('skin_name', addon_id)
    meta.setdefault('author', 'unknown')
    meta['version'] = meta.get('version') or (version.group(1) if version else '1.0.0')
    return {'id': addon_id, 'version': version.group(1) if version else meta['version'],
            'root': root, 'meta': meta, 'targets': is_theme_package(pkg),
            'kodi_skins': meta.get('kodi_skins') or []}


def _copy_theme(theme, target):
    dest = os.path.join(target.skins_path, theme['meta']['skin_name'])
    tmp = dest + '.installing'
    shutil.rmtree(tmp, ignore_errors=True)
    shutil.copytree(theme['root'], tmp)
    shutil.rmtree(dest, ignore_errors=True)
    shutil.move(tmp, dest)


def sync(only=None, all_targets=None):
    """Bring every installed theme add-on into its target add-on(s).

    Returns list of (theme addon id, target id, skin_name, 'new'|'updated') that changed.
    """
    changes = []
    all_targets = all_targets if all_targets is not None else targets()
    installed = ku.installed_addons()
    with Lock():
        state = load_state()
        # new / updated
        for addon_id, info in installed.items():
            if '.theme.' not in addon_id and not addon_id.startswith('theme.'):
                continue
            if only and addon_id != only:
                continue
            if not info.get('enabled', True):
                continue
            known = state['themes'].get(addon_id, {})
            if known.get('removed') and known.get('version') == info['version']:
                continue  # user removed it from the video add-on; leave it alone until an update
            theme = read_theme_addon(addon_id)
            if not theme:
                continue
            for target_id in theme['targets']:
                target = all_targets.get(target_id)
                if not target:
                    continue
                skin_name = theme['meta']['skin_name']
                registered = any(r['skin_name'] == skin_name for r in target.installed())
                on_disk = os.path.isdir(os.path.join(target.skins_path, skin_name, 'resources'))
                if known.get('version') == info['version'] and registered and on_disk \
                        and target_id in known.get('targets', []):
                    continue
                _copy_theme(theme, target)
                target.register(theme['meta'])
                changes.append((addon_id, target_id, skin_name,
                                'updated' if target_id in known.get('targets', []) else 'new'))
                ku.log('Theme %s %s -> %s' % (addon_id, info['version'], target_id))
            state['themes'][addon_id] = {'version': info['version'], 'skin_name': theme['meta']['skin_name'],
                                         'targets': [t for t in theme['targets'] if t in all_targets],
                                         'kodi_skins': theme['kodi_skins'], 'removed': False}
        # theme add-ons that were uninstalled from Kodi
        if not only:
            for addon_id in list(state['themes']):
                if addon_id in installed:
                    continue
                record = state['themes'].pop(addon_id)
                if record.get('removed'):
                    continue
                for target_id in record.get('targets', []):
                    target = all_targets.get(target_id)
                    if target:
                        target.unregister(record['skin_name'])
                        ku.log('Removed theme %s from %s' % (record['skin_name'], target_id))
        save_state(state)
    return changes


def remove_from_target(target, skin_name):
    """User removes a theme from Seren/Prism (does not uninstall the Kodi add-on)."""
    with Lock():
        state = load_state()
        for addon_id, record in state['themes'].items():
            if record.get('skin_name') == skin_name and target.id in record.get('targets', []):
                record['removed'] = True
        save_state(state)
    target.unregister(skin_name)


# --------------------------------------------------------------------------
# Matching the Kodi skin
# --------------------------------------------------------------------------
def _skin_key(kodi_skin):
    return theme_name_key(re.sub(r'^skin\.', '', kodi_skin or ''))


def theme_for_kodi_skin(target, kodi_skin, state=None):
    """Theme (skin_name) that should be used in target for this Kodi skin, or None."""
    state = state or load_state()
    mapped = state['mappings'].get(target.id, {}).get(kodi_skin)
    installed_names = [r['skin_name'] for r in target.installed()]
    if mapped and mapped in installed_names:
        return mapped
    skin_key = _skin_key(kodi_skin)
    scored = []
    for addon_id, record in state['themes'].items():
        if target.id not in record.get('targets', []) or record['skin_name'] not in installed_names:
            continue
        score = 0
        if kodi_skin in record.get('kodi_skins', []):
            score += 2
        suffix = theme_name_key(addon_id.split('.theme.', 1)[-1])
        if skin_key and suffix and (suffix == skin_key or skin_key.startswith(suffix)):
            score += 1
        if score:
            scored.append((score, record['skin_name']))
    if scored:
        return max(scored)[1]
    for name in installed_names:  # e.g. a manually installed theme named "Bingie"
        if skin_key and theme_name_key(name) == skin_key:
            return name
    return None


def apply_kodi_skin(kodi_skin, all_targets=None, notify=True, fallback=None):
    """Switch every target to the theme that matches kodi_skin. Returns [(target name, theme)]."""
    fallback_default = ku.setting_bool('fallback_default', True) if fallback is None else fallback
    switched = []
    all_targets = all_targets if all_targets is not None else targets()
    state = load_state()
    for target in all_targets.values():
        wanted = theme_for_kodi_skin(target, kodi_skin, state)
        if wanted is None:
            if not fallback_default:
                continue
            wanted = target.default_name
        if target.active() != wanted and target.activate(wanted):
            switched.append((target.name, wanted))
    if switched and notify:
        ku.notify(', '.join('%s: %s' % s for s in switched), heading='Theme switched')
    return switched


def set_mapping(target, kodi_skin, skin_name):
    with Lock():
        state = load_state()
        state['mappings'].setdefault(target.id, {})[kodi_skin] = skin_name
        save_state(state)
