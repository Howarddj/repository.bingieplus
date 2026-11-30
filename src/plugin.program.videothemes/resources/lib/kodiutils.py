# -*- coding: utf-8 -*-
"""Small helpers around the Kodi Python API."""
import json
import os
import re

import xbmc
import xbmcaddon
import xbmcgui
import xbmcvfs

ADDON = xbmcaddon.Addon()
ADDON_ID = ADDON.getAddonInfo('id')
ADDON_NAME = ADDON.getAddonInfo('name')
ADDON_ICON = ADDON.getAddonInfo('icon')


def translate(path):
    return xbmcvfs.translatePath(path)


PROFILE = translate(ADDON.getAddonInfo('profile'))
HOME_ADDONS = translate('special://home/addons/')
SYSTEM_ADDONS = translate('special://xbmc/addons/')
TEMP = translate('special://temp/')


def log(msg, level=xbmc.LOGINFO):
    xbmc.log('[%s] %s' % (ADDON_ID, msg), level)


def setting(key, default=''):
    try:
        value = ADDON.getSetting(key)
    except Exception:
        value = ''
    return value if value != '' else default


def setting_bool(key, default=False):
    value = setting(key, None)
    if value is None:
        return default
    return str(value).lower() == 'true'


def setting_int(key, default=0):
    try:
        return int(float(setting(key, default)))
    except (TypeError, ValueError):
        return default


def notify(message, heading=ADDON_NAME, icon=None, ms=4000):
    xbmcgui.Dialog().notification(heading, message, icon or ADDON_ICON, ms)


def jsonrpc(method, params=None):
    request = {'jsonrpc': '2.0', 'id': 1, 'method': method}
    if params is not None:
        request['params'] = params
    raw = xbmc.executeJSONRPC(json.dumps(request))
    try:
        return json.loads(raw)
    except ValueError:
        return {'error': {'message': raw}}


def ensure_dir(path):
    if not os.path.isdir(path):
        os.makedirs(path)
    return path


# --------------------------------------------------------------------------
# Kodi / platform information
# --------------------------------------------------------------------------
def kodi_version():
    """Returns (major, minor) of the running Kodi."""
    build = xbmc.getInfoLabel('System.BuildVersion')
    match = re.match(r'(\d+)\.(\d+)', build or '')
    if match:
        return int(match.group(1)), int(match.group(2))
    return 21, 0


_PLATFORM_CONDITIONS = [
    ('android', 'System.Platform.Android', ['android', 'android-armv7', 'android-aarch64']),
    ('ios', 'System.Platform.IOS', ['ios', 'ios-armv7', 'ios-aarch64']),
    ('tvos', 'System.Platform.TVOS', ['tvos', 'tvos-aarch64']),
    ('osx', 'System.Platform.OSX', ['osx', 'osx-x86_64', 'osx-arm64', 'osx64']),
    ('windows', 'System.Platform.Windows', ['windows', 'windx', 'windows-x86_64', 'windows-i686']),
    ('uwp', 'System.Platform.UWP', ['windowsstore', 'uwp']),
    ('linux', 'System.Platform.Linux', ['linux', 'linux-x86_64', 'linux-aarch64', 'linux-armv7']),
]


def platform_tags():
    tags = {'all'}
    for _, cond, names in _PLATFORM_CONDITIONS:
        try:
            if xbmc.getCondVisibility(cond):
                tags.update(names)
        except Exception:
            pass
    return tags


# --------------------------------------------------------------------------
# Installed add-ons
# --------------------------------------------------------------------------
def installed_addons():
    """{addon_id: {'version': str, 'enabled': bool, 'name': str}}"""
    result = jsonrpc('Addons.GetAddons', {'installed': True, 'enabled': 'all',
                                          'properties': ['version', 'enabled', 'name']})
    out = {}
    for item in (result.get('result') or {}).get('addons') or []:
        out[item['addonid']] = {'version': item.get('version', '0'),
                                'enabled': item.get('enabled', True),
                                'name': item.get('name', item['addonid'])}
    return out


def installed_repositories():
    result = jsonrpc('Addons.GetAddons', {'type': 'xbmc.addon.repository', 'installed': True,
                                          'enabled': 'all',
                                          'properties': ['name', 'path', 'enabled', 'thumbnail', 'version']})
    return (result.get('result') or {}).get('addons') or []


def addon_details(addon_id):
    result = jsonrpc('Addons.GetAddonDetails', {'addonid': addon_id,
                                                'properties': ['version', 'enabled']})
    return (result.get('result') or {}).get('addon')


def enable_addon(addon_id):
    return 'error' not in jsonrpc('Addons.SetAddonEnabled', {'addonid': addon_id, 'enabled': True})


def pseudo_addon_compat(addon_id):
    """For ABI pseudo add-ons (xbmc.gui, xbmc.python, ...) return (min_abi, version) or None."""
    path = os.path.join(SYSTEM_ADDONS, addon_id, 'addon.xml')
    if not os.path.isfile(path):
        return None
    try:
        with open(path, 'rb') as handle:
            data = handle.read().decode('utf-8', 'ignore')
    except IOError:
        return None
    version = re.search(r'<addon[^>]*\sversion="([^"]+)"', data)
    abi = re.search(r'<backwards-compatibility[^>]*abi="([^"]+)"', data)
    if not version:
        return None
    return (abi.group(1) if abi else version.group(1)), version.group(1)


def current_skin():
    return xbmc.getSkinDir()
