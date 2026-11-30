# -*- coding: utf-8 -*-
"""Installing add-on zips (and their dependencies) from a repository index."""
import os
import shutil
import time
import zipfile

import xbmc
import xbmcgui

from resources.lib import kodiutils as ku
from resources.lib.repo import RepoError, http_get, version_ge, platform_ok


class InstallError(Exception):
    pass


def is_pseudo(addon_id):
    """ABI pseudo add-ons provided by Kodi itself (xbmc.gui, xbmc.python, kodi.binary...)."""
    return addon_id.startswith('xbmc.') or addon_id.startswith('kodi.')


def compat_problems(pkg):
    """List of human readable reasons why this package can't run on this Kodi."""
    problems = []
    for req in pkg.get('requires', []):
        if not is_pseudo(req['id']) or req['optional']:
            continue
        compat = ku.pseudo_addon_compat(req['id'])
        if compat is None:
            continue
        min_abi, current = compat
        if not (version_ge(req['version'], min_abi) and version_ge(current, req['version'])):
            problems.append('needs %s %s (this Kodi has %s, accepts %s+)'
                            % (req['id'], req['version'], current, min_abi))
    return problems


class Installer(object):
    def __init__(self, packages, verify_ssl=True, platform_tags=None, delegate_to_kodi=False):
        """packages: index of the source repository ({id: pkg}).
        delegate_to_kodi: the source repo is installed in Kodi, so Kodi's own
        installer can do the job (it then also handles future updates)."""
        self.packages = packages
        self.verify_ssl = verify_ssl
        self.platform_tags = platform_tags or {'all'}
        self.delegate = delegate_to_kodi
        self.installed = ku.installed_addons()

    # ------------------------------------------------------------------
    def plan(self, pkg):
        """Returns (to_install_from_source [pkgs, deps first], external [ids], warnings)."""
        order, external, warnings, seen = [], [], [], set()

        def visit(p, root=False):
            if p['id'] in seen:
                return
            seen.add(p['id'])
            for req in p.get('requires', []):
                dep_id = req['id']
                if not dep_id or is_pseudo(dep_id):
                    continue
                have = self.installed.get(dep_id)
                if have and version_ge(have['version'], req['version']):
                    continue
                if req['optional'] and not have:
                    continue
                candidate = self.packages.get(dep_id)
                if candidate and version_ge(candidate['version'], req['version']) \
                        and platform_ok(candidate, self.platform_tags):
                    visit(candidate)
                elif have:
                    warnings.append('%s %s is installed but %s needs %s'
                                    % (dep_id, have['version'], p['id'], req['version']))
                elif dep_id not in external:
                    external.append(dep_id)
            order.append(p)

        visit(pkg, root=True)
        return order, external, warnings

    # ------------------------------------------------------------------
    def install(self, pkg):
        """Install pkg with dependencies. Returns True on success."""
        problems = compat_problems(pkg)
        if problems and not xbmcgui.Dialog().yesno(
                ku.ADDON_NAME, '%s may not work on this Kodi version:[CR]%s[CR][CR]Install anyway?'
                % (pkg['name'], '[CR]'.join(problems))):
            return False

        if self.delegate and pkg['id'] not in self.installed:
            return self._install_with_kodi(pkg['id'], pkg['name'])

        order, external, warnings = self.plan(pkg)
        lines = ['[B]%s[/B] %s' % (pkg['name'], pkg['version'])]
        deps = [p for p in order if p['id'] != pkg['id']]
        if deps:
            lines.append('Dependencies from this source: ' + ', '.join(p['id'] for p in deps))
        if external:
            lines.append('From your other repositories: ' + ', '.join(external))
        if warnings:
            lines.append('[COLOR orange]' + '; '.join(warnings) + '[/COLOR]')
        action = 'Update' if pkg['id'] in self.installed else 'Install'
        if not xbmcgui.Dialog().yesno('%s - %s' % (ku.ADDON_NAME, action), '[CR]'.join(lines),
                                      yeslabel=action, nolabel='Cancel'):
            return False

        # Dependencies Kodi has to find in another installed repository go first
        for dep_id in external:
            if not self._install_with_kodi(dep_id, dep_id, confirm=False):
                if not xbmcgui.Dialog().yesno(ku.ADDON_NAME,
                                              'Dependency %s could not be installed from your installed '
                                              'repositories.[CR]Continue anyway?' % dep_id):
                    return False

        progress = xbmcgui.DialogProgress()
        progress.create(ku.ADDON_NAME, 'Preparing...')
        done = []
        try:
            for index, item in enumerate(order):
                if progress.iscanceled():
                    raise InstallError('Cancelled')
                pct = int(100.0 * index / max(1, len(order)))
                progress.update(pct, 'Downloading [B]%s[/B] %s' % (item['name'], item['version']))
                self._install_zip(item)
                done.append(item['id'])
            progress.update(95, 'Registering add-ons with Kodi...')
            self._register(done)
        except (InstallError, RepoError) as exc:
            progress.close()
            ku.log('Install failed: %s' % exc, xbmc.LOGERROR)
            xbmcgui.Dialog().ok(ku.ADDON_NAME, 'Installation failed:[CR]%s' % exc)
            return False
        progress.close()
        return True

    # ------------------------------------------------------------------
    def _install_zip(self, pkg):
        addon_id = pkg['id']
        work = ku.ensure_dir(os.path.join(ku.TEMP, 'themeinstaller'))
        zip_path = os.path.join(work, pkg['zip'].split('?')[0].rsplit('/', 1)[-1] or addon_id + '.zip')
        data = http_get(pkg['zip'], self.verify_ssl, timeout=120)
        with open(zip_path, 'wb') as handle:
            handle.write(data)
        try:
            archive = zipfile.ZipFile(zip_path)
        except zipfile.BadZipFile:
            raise InstallError('%s: download is not a valid zip (%s)' % (addon_id, pkg['zip']))

        prefix = addon_id + '/'
        for name in archive.namelist():
            clean = name.replace('\\', '/')
            if not clean.startswith(prefix) or '..' in clean.split('/') or clean.startswith('/'):
                raise InstallError('%s: unexpected file in zip: %s' % (addon_id, name))
        if prefix + 'addon.xml' not in archive.namelist():
            raise InstallError('%s: zip has no addon.xml' % addon_id)

        staging = os.path.join(work, 'staging')
        shutil.rmtree(staging, ignore_errors=True)
        archive.extractall(staging)
        archive.close()

        target = os.path.join(ku.HOME_ADDONS, addon_id)
        backup = os.path.join(work, addon_id + '.bak')
        shutil.rmtree(backup, ignore_errors=True)
        if os.path.isdir(target):
            shutil.move(target, backup)
        try:
            shutil.move(os.path.join(staging, addon_id), target)
        except Exception as exc:
            if os.path.isdir(backup) and not os.path.isdir(target):
                shutil.move(backup, target)
            raise InstallError('%s: could not write to add-ons folder (%s)' % (addon_id, exc))
        shutil.rmtree(backup, ignore_errors=True)
        shutil.rmtree(staging, ignore_errors=True)

        # Keep a copy in packages/ like Kodi does (allows rollback from the add-on info screen)
        try:
            packages = ku.ensure_dir(os.path.join(ku.HOME_ADDONS, 'packages'))
            shutil.copy(zip_path, os.path.join(packages, os.path.basename(zip_path)))
        except Exception:
            pass
        try:
            os.remove(zip_path)
        except OSError:
            pass
        ku.log('Extracted %s %s' % (addon_id, pkg['version']))

    def _register(self, addon_ids):
        xbmc.executebuiltin('UpdateLocalAddons', True)
        monitor = xbmc.Monitor()
        pending = set(addon_ids)
        deadline = time.time() + 30
        while pending and time.time() < deadline and not monitor.abortRequested():
            for addon_id in list(pending):
                if ku.addon_details(addon_id):
                    pending.discard(addon_id)
            if pending:
                monitor.waitForAbort(0.5)
        if pending:
            raise InstallError('Kodi did not pick up: %s (try restarting Kodi)' % ', '.join(sorted(pending)))
        for addon_id in addon_ids:
            ku.enable_addon(addon_id)

    def _install_with_kodi(self, addon_id, name, confirm=True):
        """Let Kodi install from its installed repositories (handles deps & updates)."""
        if confirm and not xbmcgui.Dialog().yesno(ku.ADDON_NAME, 'Install [B]%s[/B]?' % name,
                                                  yeslabel='Install', nolabel='Cancel'):
            return False
        # Kodi shows its own "install?" prompt, then installs in a background job
        xbmc.executebuiltin('InstallAddon(%s)' % addon_id, True)
        monitor = xbmc.Monitor()
        deadline = time.time() + 300
        idle = 0
        while time.time() < deadline and not monitor.abortRequested():
            details = ku.addon_details(addon_id)
            if details:
                if not details.get('enabled', True):
                    ku.enable_addon(addon_id)
                return True
            busy = xbmc.getCondVisibility('System.HasActiveModalDialog | '
                                          'Window.IsVisible(extendedprogressdialog)')
            idle = 0 if busy else idle + 1
            if idle >= 15:  # nothing going on for 15s: declined or not found
                return False
            monitor.waitForAbort(1)
        return False
