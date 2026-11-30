#!/usr/bin/env python3
"""Wrap a Seren / Prism theme as a Kodi add-on, so it can be published in a Kodi repository
and installed with plugin.program.videothemes.

The input is what you would normally give the video add-on's Theme Manager: a folder or
zip that contains resources/skins/meta.json and resources/skins/Default/...

Examples
  python3 make_theme_addon.py ~/src/prism.theme.bingie --target plugin.video.prism \
      --id prism.theme.bingie --kodi-skin skin.bingie --provider Howarddj --out ~/src/repository.bingieplus/zips

  # one theme add-on for both Seren and Prism
  python3 make_theme_addon.py bingie-theme.zip --target plugin.video.seren --target plugin.video.prism \
      --id seren.theme.bingie --kodi-skin skin.bingie

Output (Kodi repository layout):
  <out>/<id>/<id>-<version>.zip
  <out>/<id>/addon.xml, icon.png, fanart.jpg (artwork for the repository)
Then regenerate addons.xml / addons.xml.md5 with your repository generator as usual.
"""
import argparse
import io
import json
import os
import re
import shutil
import sys
import tempfile
import zipfile
from xml.sax.saxutils import escape

MANAGER_ID = 'plugin.program.videothemes'
MANAGER_MIN = '1.0.0'


def find_theme_root(folder):
    for root, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if d != '.git']
        if 'meta.json' in files and root.replace('\\', '/').endswith('resources/skins'):
            return os.path.dirname(os.path.dirname(root))
    sys.exit('No resources/skins/meta.json found in %s' % folder)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('source', help='theme folder or theme zip')
    ap.add_argument('--target', action='append', required=True,
                    help='video add-on id the theme is for (repeatable), e.g. plugin.video.seren')
    ap.add_argument('--id', help='add-on id, default <target short name>.theme.<theme name>')
    ap.add_argument('--name', help='add-on name shown in Kodi')
    ap.add_argument('--version', help='add-on version (default: version in meta.json)')
    ap.add_argument('--kodi-skin', action='append', default=[],
                    help='Kodi skin id(s) this theme is made for, e.g. skin.bingie (repeatable)')
    ap.add_argument('--provider', help='author (default: author in meta.json)')
    ap.add_argument('--summary')
    ap.add_argument('--icon', help='icon.png (default: resources/skins/icon.png of the theme if present)')
    ap.add_argument('--fanart')
    ap.add_argument('--screenshot', action='append', default=[], help='screenshot image (repeatable)')
    ap.add_argument('--min-target-version', default='0.0.1', help='minimum version of the video add-on')
    ap.add_argument('--out', default='.', help='output folder (e.g. your repository zips folder)')
    args = ap.parse_args()

    work = tempfile.mkdtemp()
    try:
        src = args.source
        if src.lower().endswith('.zip'):
            with zipfile.ZipFile(src) as archive:
                for name in archive.namelist():
                    if name.startswith('/') or '..' in name.split('/'):
                        sys.exit('Unsafe path in zip: %s' % name)
                archive.extractall(os.path.join(work, 'in'))
            src = os.path.join(work, 'in')
        theme_root = find_theme_root(os.path.abspath(src))
        meta_path = os.path.join(theme_root, 'resources', 'skins', 'meta.json')
        with open(meta_path) as handle:
            meta = json.load(handle)

        skin_name = meta.get('skin_name') or 'Theme'
        version = args.version or meta.get('version') or '1.0.0'
        short = args.target[0].split('.')[-1]
        addon_id = args.id or '%s.theme.%s' % (short, re.sub(r'[^a-z0-9]+', '', skin_name.lower()))
        if '.theme.' not in addon_id and not addon_id.startswith('theme.'):
            sys.exit('The add-on id must contain ".theme." so the installer recognises it (got %s)' % addon_id)
        provider = args.provider or meta.get('author') or 'unknown'
        target_names = ' & '.join(t.split('.')[-1].title() for t in args.target)
        name = args.name or '%s theme for %s' % (skin_name, target_names)

        # theme meta: the repository now handles updates, so drop the video add-on's own update URLs
        meta.update({'skin_name': skin_name, 'version': version, 'author': provider})
        meta.pop('remote_meta', None)
        meta.pop('update_directory', None)
        if args.kodi_skin:
            meta['kodi_skins'] = args.kodi_skin

        build = os.path.join(work, addon_id)
        shutil.copytree(theme_root, os.path.join(build, 'theme'),
                        ignore=shutil.ignore_patterns('.git', '.github', '*.pyc', '__pycache__', '.DS_Store'))
        with open(os.path.join(build, 'theme', 'resources', 'skins', 'meta.json'), 'w') as handle:
            json.dump(meta, handle, indent=2)

        icon = args.icon or os.path.join(theme_root, 'resources', 'skins', 'icon.png')
        assets = []
        if os.path.isfile(icon):
            shutil.copy(icon, os.path.join(build, 'icon.png'))
            assets.append('<icon>icon.png</icon>')
        if args.fanart:
            ext = os.path.splitext(args.fanart)[1]
            shutil.copy(args.fanart, os.path.join(build, 'fanart' + ext))
            assets.append('<fanart>fanart%s</fanart>' % ext)
        for n, shot in enumerate(args.screenshot, 1):
            os.makedirs(os.path.join(build, 'resources', 'screenshots'), exist_ok=True)
            dest = 'resources/screenshots/screenshot%d%s' % (n, os.path.splitext(shot)[1])
            shutil.copy(shot, os.path.join(build, dest))
            assets.append('<screenshot>%s</screenshot>' % dest)

        optional = ' optional="true"' if len(args.target) > 1 else ''
        imports = ''.join('\n        <import addon="%s" version="%s"%s/>' % (t, args.min_target_version, optional)
                          for t in args.target)
        summary = args.summary or 'Theme for %s%s' % (target_names, (' to match ' + ', '.join(args.kodi_skin))
                                                       if args.kodi_skin else '')
        addon_xml = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<addon id="{id}" name="{name}" version="{version}" provider-name="{provider}">
    <requires>
        <import addon="xbmc.python" version="3.0.0"/>
        <import addon="{manager}" version="{manager_min}"/>{imports}
    </requires>
    <extension point="xbmc.service" library="service.py"/>
    <extension point="xbmc.addon.metadata">
        <summary lang="en_GB">{summary}</summary>
        <description lang="en_GB">{skin} - a theme for {targets}. Installed and kept up to date by the Seren &amp; Prism Theme Installer; it appears in the video add-on's Theme Manager automatically.</description>
        <platform>all</platform>
        <assets>
            {assets}
        </assets>
    </extension>
</addon>
'''.format(id=addon_id, name=escape(name), version=version, provider=escape(provider), manager=MANAGER_ID,
           manager_min=MANAGER_MIN, imports=imports, summary=escape(summary), skin=escape(skin_name),
           targets=escape(target_names), assets='\n            '.join(assets))
        with open(os.path.join(build, 'addon.xml'), 'w') as handle:
            handle.write(addon_xml)
        with open(os.path.join(build, 'service.py'), 'w') as handle:
            handle.write("# Hands the theme to Seren/Prism as soon as Kodi installs or updates this add-on\n"
                         "import xbmc\n"
                         "xbmc.executebuiltin('RunPlugin(plugin://%s/?action=sync&addon=%s)')\n"
                         % (MANAGER_ID, addon_id))

        out_dir = os.path.join(os.path.abspath(args.out), addon_id)
        os.makedirs(out_dir, exist_ok=True)
        zip_path = os.path.join(out_dir, '%s-%s.zip' % (addon_id, version))
        with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as archive:
            for root, dirs, files in os.walk(build):
                dirs.sort()
                for fname in sorted(files):
                    full = os.path.join(root, fname)
                    # fixed timestamp: same input -> byte-identical zip (no noise in git)
                    info = zipfile.ZipInfo(os.path.relpath(full, work).replace(os.sep, '/'), (2026, 1, 1, 0, 0, 0))
                    info.compress_type = zipfile.ZIP_DEFLATED
                    info.external_attr = 0o644 << 16
                    with open(full, 'rb') as handle:
                        archive.writestr(info, handle.read())
        shutil.copy(os.path.join(build, 'addon.xml'), os.path.join(out_dir, 'addon.xml'))
        for art in ('icon.png',) + tuple(a for a in os.listdir(build) if a.startswith('fanart')):
            if os.path.isfile(os.path.join(build, art)):
                shutil.copy(os.path.join(build, art), os.path.join(out_dir, art))
        if args.screenshot:
            shutil.copytree(os.path.join(build, 'resources'), os.path.join(out_dir, 'resources'),
                            dirs_exist_ok=True)
        print('Built %s %s -> %s' % (addon_id, version, zip_path))
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == '__main__':
    main()
