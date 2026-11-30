# -*- coding: utf-8 -*-
import os
import sys
from urllib.parse import parse_qsl, urlencode

import xbmc
import xbmcgui
import xbmcplugin

from resources.lib import kodiutils as ku
from resources.lib import repo as rp
from resources.lib import themes
from resources.lib.installer import Installer

BASE_URL = sys.argv[0]
HANDLE = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].lstrip('-').isdigit() else -1
PARAMS = dict(parse_qsl(sys.argv[2][1:])) if len(sys.argv) > 2 else {}

KODI_VER = ku.kodi_version()
VERIFY_SSL = ku.setting_bool('verify_ssl', True)
CACHE = rp.IndexCache(os.path.join(ku.PROFILE, 'cache'), ku.setting_int('cache_hours', 6), VERIFY_SSL)
STORE = rp.SourceStore(os.path.join(ku.PROFILE, 'sources.json'))
PLATFORM = ku.platform_tags()
FANART = ku.ADDON.getAddonInfo('fanart')


def url_for(**kwargs):
    return BASE_URL + '?' + urlencode(kwargs)


def run_url(**kwargs):
    return 'RunPlugin(%s)' % url_for(**kwargs)


def set_plot(item, plot):
    try:
        item.getVideoInfoTag().setPlot(plot)
    except AttributeError:
        item.setInfo('video', {'plot': plot})


def add_item(label, url, icon='DefaultFolder.png', plot='', context=None, folder=True, art=None):
    item = xbmcgui.ListItem(label)
    item.setArt(art or {'icon': icon, 'thumb': icon, 'fanart': FANART})
    if plot:
        set_plot(item, plot)
    if context:
        item.addContextMenuItems(context)
    if not folder:
        item.setProperty('IsPlayable', 'false')
    xbmcplugin.addDirectoryItem(HANDLE, url, item, isFolder=folder)


def target_icon(target):
    return os.path.join(target.path, 'icon.png')


# --------------------------------------------------------------------------
# Sources (installed repositories + URLs the user added)
# --------------------------------------------------------------------------
def all_sources():
    out = []
    for item in ku.installed_repositories():
        if item.get('enabled', True):
            out.append(('repo:' + item['addonid'], item.get('name') or item['addonid'], True))
    for source in STORE.load():
        out.append(('custom:' + source['sid'], source['name'], False))
    return out


def get_source(src):
    kind, _, key = src.partition(':')
    if kind == 'repo':
        path = next((r.get('path') for r in ku.installed_repositories() if r['addonid'] == key), None)
        if not path:
            raise rp.RepoError('Repository %s is not installed' % key)
        with open(os.path.join(ku.translate(path), 'addon.xml'), 'rb') as handle:
            info = rp.parse_repository_addon_xml(handle.read(), KODI_VER)
        return {'name': info['name'], 'dirs': info['dirs'], 'installed_repo': True}
    source = STORE.get(key)
    if not source:
        raise rp.RepoError('Unknown source')
    return {'name': source['name'], 'dirs': source['dirs'], 'installed_repo': False}


def available_themes(target_id=None, force=False, progress=None):
    """[(src, pkg, [target ids])] - newest version of every theme add-on found."""
    target_ids = list(themes.targets().keys())
    best = {}
    sources = all_sources()
    for n, (src, name, _) in enumerate(sources):
        if progress:
            progress.update(int(100.0 * n / max(1, len(sources))), ku.ADDON_NAME, 'Reading %s' % name)
        try:
            packages = CACHE.packages(get_source(src)['dirs'], force)
        except (rp.RepoError, IOError, OSError) as exc:
            ku.log('Skipping %s: %s' % (src, exc), xbmc.LOGWARNING)
            continue
        for pkg in packages.values():
            wanted = themes.is_theme_package(pkg, target_ids)
            if not wanted or (target_id and target_id not in wanted):
                continue
            if not rp.platform_ok(pkg, PLATFORM):
                continue
            old = best.get(pkg['id'])
            if old is None or rp.version_key(pkg['version']) > rp.version_key(old[1]['version']) \
                    or (old[0].startswith('custom:') and src.startswith('repo:')
                        and pkg['version'] == old[1]['version']):
                best[pkg['id']] = (src, pkg, wanted)
    return sorted(best.values(), key=lambda x: x[1]['name'].lower())


# --------------------------------------------------------------------------
# Views
# --------------------------------------------------------------------------
def view_root():
    found = themes.targets()
    if not found:
        add_item('[COLOR orange]Seren or Prism is not installed[/COLOR]', url_for(action='noop'),
                 'DefaultIconWarning.png', 'This add-on manages themes for Seren and add-ons based on it '
                 '(Prism, ...). Install one of them first.', folder=False)
    for target in sorted(found.values(), key=lambda t: t.name.lower()):
        active = target.active()
        add_item('[B]%s[/B] themes  [COLOR grey]in use: %s[/COLOR]' % (target.name, active),
                 url_for(action='target', target=target.id), target_icon(target),
                 'Themes installed in %s. Pick one to use it, or get more from your repositories.' % target.name)
    add_item('Get themes from repositories', url_for(action='available'), 'DefaultAddonRepository.png',
             'Every theme add-on in your installed repositories and the sources you added here.')
    add_item('Theme sources', url_for(action='sources'), 'DefaultNetwork.png',
             'Repositories you have not installed in Kodi: add their URL here to browse their themes.')
    add_item('[COLOR grey]Settings[/COLOR]', url_for(action='settings'), 'DefaultAddonProgram.png', folder=False)
    xbmcplugin.endOfDirectory(HANDLE, cacheToDisc=False)


def view_target(target_id):
    target = themes.targets().get(target_id)
    if not target:
        xbmcplugin.endOfDirectory(HANDLE, succeeded=False)
        return
    state = themes.load_state()
    kodi_skin = xbmc.getSkinDir()
    from_addon = {r['skin_name']: a for a, r in state['themes'].items() if target.id in r.get('targets', [])}
    mapped = state['mappings'].get(target.id, {})
    matching = themes.theme_for_kodi_skin(target, kodi_skin, state)
    for row in sorted(target.installed(), key=lambda r: (r['skin_name'] != target.default_name,
                                                         r['skin_name'].lower())):
        name = row['skin_name']
        label = name + '  [COLOR grey]%s[/COLOR]' % row['version']
        if row['active'] == '1':
            label = '[COLOR lightgreen]> %s  (in use)[/COLOR]' % label
        if name == matching:
            label += '  [COLOR deepskyblue]matches %s[/COLOR]' % kodi_skin
        plot = 'Author: %s' % row['author']
        if name in from_addon:
            plot += '[CR]Installed from repository add-on %s (updates come from the repository)' % from_addon[name]
        skins = sorted(k for k, v in mapped.items() if v == name)
        if skins:
            plot += '[CR]Used automatically with: %s' % ', '.join(skins)
        icon = os.path.join(target.skins_path, name, 'resources', 'skins', 'icon.png')
        item_icon = icon if os.path.isfile(icon) else ('DefaultAddonSkin.png')
        context = [('Use this theme', run_url(action='use', target=target.id, skin=name)),
                   ('Always use with Kodi skin %s' % kodi_skin,
                    run_url(action='map', target=target.id, skin=name))]
        if name != target.default_name:
            context.append(('Remove from %s' % target.name, run_url(action='remove', target=target.id, skin=name)))
        add_item(label, url_for(action='themeactions', target=target.id, skin=name), item_icon, plot, context,
                 folder=False)
    add_item('[COLOR lightgreen]+ Get more %s themes...[/COLOR]' % target.name,
             url_for(action='available', target=target.id), 'DefaultAddonRepository.png')
    xbmcplugin.endOfDirectory(HANDLE, cacheToDisc=False)


def view_available(target_id=None, force=False):
    progress = xbmcgui.DialogProgressBG()
    progress.create(ku.ADDON_NAME, 'Looking for themes...')
    try:
        entries = available_themes(target_id, force, progress)
    finally:
        progress.close()
    installed = ku.installed_addons()
    found = themes.targets()
    xbmcplugin.setContent(HANDLE, 'addons')
    for src, pkg, wanted in entries:
        have = installed.get(pkg['id'])
        status = ''
        if have:
            if rp.version_key(pkg['version']) > rp.version_key(have['version']):
                status = '  [COLOR orange]update %s > %s[/COLOR]' % (have['version'], pkg['version'])
            else:
                status = '  [COLOR lightgreen]installed[/COLOR]'
        for_names = [found[t].name if t in found else t.replace('plugin.video.', '').title() for t in wanted]
        missing = [t for t in wanted if t not in found]
        label = '%s  [COLOR grey]%s  for %s[/COLOR]%s' % (pkg['name'], pkg['version'], ' & '.join(for_names),
                                                          status)
        if len(missing) == len(wanted):
            label = '[COLOR grey]%s (not installed)[/COLOR]' % label
        item = xbmcgui.ListItem(label)
        art = {'icon': pkg['icon'] or 'DefaultAddonSkin.png', 'thumb': pkg['icon'] or 'DefaultAddonSkin.png',
               'fanart': pkg['fanart'] or FANART}
        if pkg['screenshots']:
            art['landscape'] = art['poster'] = pkg['screenshots'][0]
        item.setArt(art)
        source_name = next((n for s, n, _ in all_sources() if s == src), src)
        set_plot(item, '[B]%s[/B] %s by %s[CR]Theme for: %s[CR]Source: %s[CR][CR]%s[CR]%s'
                 % (pkg['name'], pkg['version'], pkg['provider'] or 'unknown', ', '.join(for_names), source_name,
                    pkg['summary'], pkg['description']))
        item.setProperty('IsPlayable', 'false')
        context = []
        if pkg['screenshots']:
            context.append(('Screenshots', run_url(action='shots', src=src, id=pkg['id'])))
        context.append(('Refresh list', run_url(action='refreshall')))
        item.addContextMenuItems(context)
        xbmcplugin.addDirectoryItem(HANDLE, url_for(action='install', src=src, id=pkg['id']), item, isFolder=False)
    if not entries:
        add_item('[COLOR grey]No theme add-ons found in your repositories[/COLOR]', url_for(action='noop'),
                 'DefaultIconInfo.png', 'Theme add-ons have ".theme." in their id (for example '
                 'seren.theme.bingie). Add a repository that has them under "Theme sources".', folder=False)
    xbmcplugin.endOfDirectory(HANDLE, cacheToDisc=False)


def view_sources():
    for source in STORE.load():
        sid = source['sid']
        context = [('Rename', run_url(action='rename', sid=sid)), ('Remove', run_url(action='delsource', sid=sid))]
        if source.get('repo_zip'):
            context.append(('Install this repository in Kodi', run_url(action='installrepo', sid=sid)))
        add_item(source['name'], url_for(action='noop'), 'DefaultNetwork.png', source['url'], context, folder=False)
    add_item('[COLOR lightgreen]+ Add a source (URL)...[/COLOR]', url_for(action='addsource'), 'DefaultAddSource.png',
             'An addons.xml URL, a repository zip URL, a repository web folder (like the ones you add in '
             'File Manager) or a GitHub repository link.', folder=False)
    xbmcplugin.endOfDirectory(HANDLE, cacheToDisc=False)


# --------------------------------------------------------------------------
# Actions
# --------------------------------------------------------------------------
def find_package(src, addon_id):
    source = get_source(src)
    packages = CACHE.packages(source['dirs'])
    if addon_id not in packages:
        raise rp.RepoError('%s is no longer in %s' % (addon_id, source['name']))
    return source, packages, packages[addon_id]


def offer_use(changed_targets, skin_name):
    found = themes.targets()
    for target_id in changed_targets:
        target = found.get(target_id)
        if not target or target.active() == skin_name:
            continue
        choice = xbmcgui.Dialog().select('Use %s in %s?' % (skin_name, target.name),
                                         ['Use it now',
                                          'Use it now and whenever Kodi skin %s is active' % xbmc.getSkinDir(),
                                          'Not now'])
        if choice in (0, 1):
            target.activate(skin_name)
        if choice == 1:
            themes.set_mapping(target, xbmc.getSkinDir(), skin_name)


def action_install(src, addon_id):
    try:
        source, packages, pkg = find_package(src, addon_id)
    except (rp.RepoError, IOError, OSError) as exc:
        xbmcgui.Dialog().ok(ku.ADDON_NAME, str(exc))
        return
    found = themes.targets()
    wanted = themes.is_theme_package(pkg, list(found))
    if not any(t in found for t in wanted):
        xbmcgui.Dialog().ok(ku.ADDON_NAME, 'This theme is for %s, which is not installed.' % ', '.join(wanted))
        return
    installer = Installer(packages, VERIFY_SSL, PLATFORM, delegate_to_kodi=source['installed_repo'])
    have = installer.installed.get(addon_id)
    if have and not rp.version_key(pkg['version']) > rp.version_key(have['version']):
        choice = xbmcgui.Dialog().select(pkg['name'], ['Reinstall %s' % pkg['version'], 'Cancel'])
        if choice != 0:
            return
        installer.delegate = False
    if not installer.install(pkg):
        return
    progress = xbmcgui.DialogProgressBG()
    progress.create(ku.ADDON_NAME, 'Adding theme to %s...' % ', '.join(found[t].name for t in wanted if t in found))
    try:
        changes = themes.sync(only=addon_id, all_targets=found)
    finally:
        progress.close()
    theme = themes.read_theme_addon(addon_id)
    if not theme:
        xbmcgui.Dialog().ok(ku.ADDON_NAME, '%s was installed but contains no theme '
                                           '(resources/skins/meta.json not found).' % addon_id)
        return
    if not changes and have:
        ku.notify('%s is up to date' % theme['meta']['skin_name'])
    offer_use([t for t in theme['targets'] if t in found], theme['meta']['skin_name'])
    xbmc.executebuiltin('Container.Refresh')


def action_theme_menu(target_id, skin_name):
    target = themes.targets().get(target_id)
    if not target:
        return
    kodi_skin = xbmc.getSkinDir()
    options = [('use', 'Use this theme'), ('map', 'Use it whenever Kodi skin %s is active' % kodi_skin)]
    if skin_name != target.default_name:
        options.append(('remove', 'Remove from %s' % target.name))
    choice = xbmcgui.Dialog().select('%s - %s' % (target.name, skin_name), [o[1] for o in options])
    if choice < 0:
        return
    dispatch(options[choice][0], target, skin_name)


def dispatch(what, target, skin_name):
    kodi_skin = xbmc.getSkinDir()
    if what == 'use':
        target.activate(skin_name)
        ku.notify('%s now uses %s' % (target.name, skin_name))
    elif what == 'map':
        themes.set_mapping(target, kodi_skin, skin_name)
        target.activate(skin_name)
        ku.notify('%s will use %s with %s' % (target.name, skin_name, kodi_skin))
    elif what == 'remove':
        if xbmcgui.Dialog().yesno(ku.ADDON_NAME, 'Remove [B]%s[/B] from %s?' % (skin_name, target.name)):
            themes.remove_from_target(target, skin_name)
    xbmc.executebuiltin('Container.Refresh')


def action_screenshots(src, addon_id):
    try:
        _, _, pkg = find_package(src, addon_id)
    except (rp.RepoError, IOError, OSError) as exc:
        xbmcgui.Dialog().ok(ku.ADDON_NAME, str(exc))
        return
    shots = pkg['screenshots']
    monitor = xbmc.Monitor()
    while shots:
        index = 0
        if len(shots) > 1:
            items = []
            for n, shot in enumerate(shots):
                li = xbmcgui.ListItem('Screenshot %d' % (n + 1))
                li.setArt({'icon': shot, 'thumb': shot})
                items.append(li)
            index = xbmcgui.Dialog().select(pkg['name'], items, useDetails=True)
        if index < 0:
            break
        xbmc.executebuiltin('ShowPicture(%s)' % shots[index], True)
        monitor.waitForAbort(1)
        while xbmc.getCondVisibility('Window.IsActive(slideshow)') and not monitor.waitForAbort(0.5):
            pass
        if len(shots) == 1:
            break


def action_add_source():
    url = xbmcgui.Dialog().input('Repository URL (addons.xml, repository zip, web folder or GitHub link)',
                                 defaultt='https://')
    if not url or url.strip() in ('https://', 'http://'):
        return
    progress = xbmcgui.DialogProgressBG()
    progress.create(ku.ADDON_NAME, 'Looking for a repository...')
    try:
        resolved = rp.resolve_source(url, KODI_VER, VERIFY_SSL)
        packages = CACHE.packages(resolved['dirs'], force=True)
    except rp.RepoError as exc:
        progress.close()
        xbmcgui.Dialog().ok(ku.ADDON_NAME, str(exc))
        return
    progress.close()
    count = sum(1 for p in packages.values() if themes.is_theme_package(p))
    name = xbmcgui.Dialog().input('Name for this source', defaultt=resolved['name'])
    if not name:
        return
    STORE.add(name, url, resolved)
    ku.notify('Added %s (%d theme add-ons)' % (name, count))
    xbmc.executebuiltin('Container.Refresh')


def action_install_repo(sid):
    source = STORE.get(sid)
    if not source or not source.get('repo_zip'):
        return
    pkg = {'id': source.get('repo_id') or 'repository', 'name': source['name'], 'version': '(repository)',
           'zip': source['repo_zip'], 'requires': []}
    if Installer({}, VERIFY_SSL, PLATFORM).install(pkg):
        ku.notify('Repository installed - theme updates now come through Kodi')
        STORE.remove(sid)
        xbmc.executebuiltin('Container.Refresh')


def router():
    action = PARAMS.get('action')
    if not action:
        view_root()
    elif action == 'target':
        view_target(PARAMS['target'])
    elif action == 'available':
        view_available(PARAMS.get('target'))
    elif action == 'sources':
        view_sources()
    elif action == 'install':
        action_install(PARAMS['src'], PARAMS['id'])
    elif action == 'themeactions':
        action_theme_menu(PARAMS['target'], PARAMS['skin'])
    elif action in ('use', 'map', 'remove'):
        target = themes.targets().get(PARAMS['target'])
        if target:
            dispatch(action, target, PARAMS['skin'])
    elif action == 'shots':
        action_screenshots(PARAMS['src'], PARAMS['id'])
    elif action == 'addsource':
        action_add_source()
    elif action == 'rename':
        source = STORE.get(PARAMS['sid'])
        name = source and xbmcgui.Dialog().input('Rename source', defaultt=source['name'])
        if name:
            STORE.update(PARAMS['sid'], name=name)
            xbmc.executebuiltin('Container.Refresh')
    elif action == 'delsource':
        source = STORE.get(PARAMS['sid'])
        if source and xbmcgui.Dialog().yesno(ku.ADDON_NAME, 'Remove source [B]%s[/B]?' % source['name']):
            STORE.remove(PARAMS['sid'])
            xbmc.executebuiltin('Container.Refresh')
    elif action == 'installrepo':
        action_install_repo(PARAMS['sid'])
    elif action == 'refreshall':
        CACHE.clear()
        xbmc.executebuiltin('Container.Refresh')
    elif action == 'sync':  # called by theme add-ons' service right after Kodi installs/updates them
        changes = themes.sync(only=PARAMS.get('addon'))
        if changes and ku.setting_bool('auto_match', True):
            themes.apply_kodi_skin(xbmc.getSkinDir(), fallback=False)
    elif action == 'settings':
        ku.ADDON.openSettings()


if __name__ == '__main__':
    router()
