# -*- coding: utf-8 -*-
"""Repository handling: fetching, parsing addons.xml, resolving source URLs.

This module does not import any Kodi module so it can be tested on its own.
"""
import gzip
import hashlib
import io
import json
import lzma
import os
import re
import ssl
import time
import zipfile
import xml.etree.ElementTree as ET
from urllib.error import URLError
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen

USER_AGENT = 'Kodi plugin.program.themeinstaller/1.0'

# (key, label, extension point)
CATEGORIES = [
    ('skin', 'Skins', 'xbmc.gui.skin'),
    ('images', 'Image packs', 'kodi.resource.images'),
    ('sounds', 'UI sound packs', 'kodi.resource.uisounds'),
    ('fonts', 'Font packs', 'kodi.resource.font'),
]
CATEGORY_POINTS = {c[2]: c[0] for c in CATEGORIES}
CATEGORY_LABELS = {c[0]: c[1] for c in CATEGORIES}


class RepoError(Exception):
    pass


# --------------------------------------------------------------------------
# Versions
# --------------------------------------------------------------------------
def version_key(version):
    """Comparable key for Kodi style versions (1.2.3, 1.2.3~beta2, 1.2.3+matrix.1)."""
    version = (version or '0').strip()
    main, _, pre = version.partition('~')
    main = main.split('+')[0]
    nums = []
    for part in re.split(r'[.\-]', main):
        match = re.match(r'(\d+)', part)
        nums.append(int(match.group(1)) if match else 0)
    while len(nums) > 1 and nums[-1] == 0:
        nums.pop()
    # a pre-release (~) sorts before the release
    pre_key = (0, pre) if pre else (1, '')
    return tuple(nums), pre_key


def version_ge(a, b):
    return version_key(a) >= version_key(b)


# --------------------------------------------------------------------------
# HTTP
# --------------------------------------------------------------------------
def http_get(url, verify_ssl=True, timeout=30):
    request = Request(url, headers={'User-Agent': USER_AGENT, 'Accept-Encoding': 'identity'})
    try:
        context = None if verify_ssl else ssl._create_unverified_context()
        with urlopen(request, timeout=timeout, context=context) as response:
            return response.read()
    except URLError as exc:
        reason = getattr(exc, 'reason', exc)
        hint = ''
        if isinstance(reason, ssl.SSLError):
            hint = ' - if this device has an outdated certificate store, turn off "Verify HTTPS certificates"'
        raise RepoError('Could not download %s (%s)%s' % (url, reason, hint))
    except Exception as exc:
        raise RepoError('Could not download %s (%s)' % (url, exc))


def decompress(data):
    if data[:2] == b'\x1f\x8b':
        return gzip.decompress(data)
    if data[:6] == b'\xfd7zXZ\x00':
        return lzma.decompress(data)
    return data


# --------------------------------------------------------------------------
# Parsing
# --------------------------------------------------------------------------
def _text(elem, tag, lang_pref=('en_GB', 'en_US', 'en')):
    """Text of a (possibly localised) child element, preferring English."""
    found = elem.findall(tag)
    if not found:
        return ''
    for lang in lang_pref:
        for item in found:
            if item.get('lang') == lang:
                return (item.text or '').strip()
    for item in found:
        if not item.get('lang'):
            return (item.text or '').strip()
    return (found[0].text or '').strip()


def parse_repository_addon_xml(data, kodi_ver=(21, 0)):
    """Parse a repository add-on's addon.xml into a list of dirs.

    Returns {'id', 'name', 'version', 'dirs': [{'info', 'datadir', 'artdir'}]}
    """
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        raise RepoError('Invalid repository addon.xml (%s)' % exc)
    if root.tag != 'addon':
        raise RepoError('Not an addon.xml')
    ext = None
    for item in root.findall('extension'):
        if item.get('point') == 'xbmc.addon.repository':
            ext = item
            break
    if ext is None:
        raise RepoError('%s is not a repository add-on' % root.get('id'))

    current = '%d.%d.0' % kodi_ver
    dirs = []
    candidates = ext.findall('dir') or [ext]
    for node in candidates:
        minv, maxv = node.get('minversion'), node.get('maxversion')
        if minv and not version_ge(current, minv):
            continue
        if maxv and version_key(current) > version_key(maxv):
            continue
        info = (node.findtext('info') or '').strip()
        datadir = (node.findtext('datadir') or '').strip()
        if not info:
            continue
        if not datadir:
            datadir = info.rsplit('/', 1)[0] + '/'
        artdir = (node.findtext('artdir') or '').strip() or datadir
        dirs.append({'info': info, 'datadir': datadir, 'artdir': artdir})
    if not dirs:
        raise RepoError('Repository %s has no entries for Kodi %d' % (root.get('id'), kodi_ver[0]))
    return {'id': root.get('id'), 'name': root.get('name') or root.get('id'),
            'version': root.get('version', '0'), 'dirs': dirs}


def _join(base, path):
    if re.match(r'^https?://', path):
        return path
    return urljoin(base.rstrip('/') + '/', path.lstrip('/'))


def parse_addons_xml(data, datadir, artdir=None):
    """Parse an addons.xml index. Returns {addon_id: package dict}."""
    artdir = artdir or datadir
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        raise RepoError('Invalid addons.xml (%s)' % exc)
    packages = {}
    for node in root.iter('addon'):
        addon_id = node.get('id')
        if not addon_id:
            continue
        version = node.get('version', '0')
        pkg = {
            'id': addon_id,
            'name': re.sub(r'\[/?[A-Z]+[^\]]*\]', '', node.get('name') or addon_id),
            'version': version,
            'provider': node.get('provider-name', ''),
            'points': [],
            'requires': [],
            'summary': '', 'description': '', 'platform': 'all',
            'icon': '', 'fanart': '', 'screenshots': [],
        }
        requires = node.find('requires')
        if requires is not None:
            for imp in requires.findall('import'):
                pkg['requires'].append({'id': imp.get('addon'),
                                        'version': imp.get('version', '0'),
                                        'optional': imp.get('optional') == 'true'})
        zip_path = None
        for ext in node.findall('extension'):
            point = ext.get('point')
            pkg['points'].append(point)
            if point != 'xbmc.addon.metadata':
                continue
            pkg['summary'] = _text(ext, 'summary')
            pkg['description'] = _text(ext, 'description')
            pkg['platform'] = (ext.findtext('platform') or 'all').strip()
            zip_path = (ext.findtext('path') or '').strip() or None
            assets = ext.find('assets')
            if assets is not None:
                icon = (assets.findtext('icon') or '').strip()
                fanart = (assets.findtext('fanart') or '').strip()
                if icon:
                    pkg['icon'] = _join(artdir, '%s/%s' % (addon_id, icon))
                if fanart:
                    pkg['fanart'] = _join(artdir, '%s/%s' % (addon_id, fanart))
                pkg['screenshots'] = [_join(artdir, '%s/%s' % (addon_id, (s.text or '').strip()))
                                      for s in assets.findall('screenshot') if s.text]
            else:  # pre-Krypton style: icon.png next to the zip
                pkg['icon'] = _join(artdir, '%s/icon.png' % addon_id)
        if zip_path:
            pkg['zip'] = _join(datadir, zip_path)
        else:
            pkg['zip'] = _join(datadir, '%s/%s-%s.zip' % (addon_id, addon_id, version))
        pkg['category'] = next((CATEGORY_POINTS[p] for p in pkg['points'] if p in CATEGORY_POINTS), None)
        existing = packages.get(addon_id)
        if existing is None or version_key(version) > version_key(existing['version']):
            packages[addon_id] = pkg
    return packages


def platform_ok(pkg, tags):
    wanted = set(pkg.get('platform', 'all').split())
    return not wanted or bool(wanted & tags)


# --------------------------------------------------------------------------
# Resolving a user-supplied URL into repository dirs
# --------------------------------------------------------------------------
def _repo_from_zip(data, kodi_ver):
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise RepoError('Downloaded file is not a valid zip')
    names = [n for n in archive.namelist() if re.match(r'^[^/]+/addon\.xml$', n)]
    if not names:
        raise RepoError('No addon.xml found in zip')
    return parse_repository_addon_xml(archive.read(names[0]), kodi_ver)


def _looks_like_addons_xml(data):
    head = data[:2000].lstrip()
    return b'<addons' in head


def _looks_like_repo_addon_xml(data):
    return b'xbmc.addon.repository' in data[:20000] and b'<addon' in data[:2000]


def _github_candidates(url):
    """github.com/user/repo[/tree/branch/path] -> raw.githubusercontent.com candidates."""
    parsed = urlparse(url)
    parts = [p for p in parsed.path.split('/') if p]
    if len(parts) < 2:
        return []
    user, repo = parts[0], parts[1]
    if repo.endswith('.git'):
        repo = repo[:-4]
    if len(parts) >= 4 and parts[2] in ('tree', 'blob'):
        branches = [parts[3]]
        subpaths = ['/'.join(parts[4:]) + '/' if len(parts) > 4 else '']
    else:
        branches = ['main', 'master', 'gh-pages']
        subpaths = ['', 'zips/', 'repo/zips/', 'repo/', '_zips/', 'docs/']
    out = []
    for branch in branches:
        for sub in subpaths:
            out.append('https://raw.githubusercontent.com/%s/%s/%s/%s' % (user, repo, branch, sub))
    return out


def resolve_source(url, kodi_ver=(21, 0), verify_ssl=True):
    """Turn whatever URL the user typed into a repository description.

    Accepts: addons.xml(.gz/.xz) URL, repository zip URL, repository addon.xml URL,
    a web folder (like the ones added in File Manager), or a GitHub repo URL.
    Returns {'name', 'dirs': [...], 'repo_zip': url or None, 'repo_id': id or None}
    """
    url = url.strip()
    if not re.match(r'^https?://', url):
        url = 'https://' + url
    lower = url.lower().split('?')[0]

    if lower.endswith('.zip'):
        repo = _repo_from_zip(http_get(url, verify_ssl), kodi_ver)
        return {'name': repo['name'], 'dirs': repo['dirs'], 'repo_zip': url, 'repo_id': repo['id']}

    if re.search(r'addons\.xml(\.gz|\.xz)?$', lower):
        base = url.rsplit('/', 1)[0] + '/'
        return {'name': urlparse(url).netloc, 'dirs': [{'info': url, 'datadir': base, 'artdir': base}],
                'repo_zip': None, 'repo_id': None}

    if lower.endswith('addon.xml'):
        repo = parse_repository_addon_xml(http_get(url, verify_ssl), kodi_ver)
        return {'name': repo['name'], 'dirs': repo['dirs'], 'repo_zip': None, 'repo_id': repo['id']}

    bases = []
    if urlparse(url).netloc.lower() in ('github.com', 'www.github.com'):
        bases.extend(_github_candidates(url))
    else:
        bases.append(url if url.endswith('/') else url + '/')

    errors = []
    for base in bases:
        # 1. addons.xml directly in that folder
        for name in ('addons.xml', 'addons.xml.gz'):
            try:
                data = decompress(http_get(base + name, verify_ssl))
            except RepoError as exc:
                errors.append(str(exc))
                continue
            if _looks_like_addons_xml(data):
                return {'name': urlparse(base).netloc + urlparse(base).path.rstrip('/'),
                        'dirs': [{'info': base + name, 'datadir': base, 'artdir': base}],
                        'repo_zip': None, 'repo_id': None}
        # 2. a web page / directory listing that links to a repository zip
        try:
            page = http_get(base, verify_ssl)
        except RepoError as exc:
            errors.append(str(exc))
            continue
        if _looks_like_repo_addon_xml(page):
            repo = parse_repository_addon_xml(page, kodi_ver)
            return {'name': repo['name'], 'dirs': repo['dirs'], 'repo_zip': None, 'repo_id': repo['id']}
        links = re.findall(r'href=["\']([^"\']*?repository[^"\']*?\.zip)["\']', page.decode('utf-8', 'ignore'),
                           re.IGNORECASE)
        links.sort(key=lambda l: version_key(re.sub(r'^.*-', '', l[:-4])), reverse=True)
        for link in links:
            zip_url = _join(base, link)
            try:
                repo = _repo_from_zip(http_get(zip_url, verify_ssl), kodi_ver)
            except RepoError as exc:
                errors.append(str(exc))
                continue
            return {'name': repo['name'], 'dirs': repo['dirs'], 'repo_zip': zip_url, 'repo_id': repo['id']}
    raise RepoError('Could not find a Kodi repository at %s' % url)


# --------------------------------------------------------------------------
# Index with cache
# --------------------------------------------------------------------------
class IndexCache(object):
    def __init__(self, cache_dir, ttl_hours=6, verify_ssl=True):
        self.cache_dir = cache_dir
        self.ttl = max(0, ttl_hours) * 3600
        self.verify_ssl = verify_ssl
        if not os.path.isdir(cache_dir):
            os.makedirs(cache_dir)

    def _path(self, url):
        return os.path.join(self.cache_dir, hashlib.md5(url.encode('utf-8')).hexdigest() + '.xml')

    def fetch(self, url, force=False):
        path = self._path(url)
        if not force and os.path.isfile(path) and time.time() - os.path.getmtime(path) < self.ttl:
            with open(path, 'rb') as handle:
                return handle.read()
        try:
            data = decompress(http_get(url, self.verify_ssl))
        except RepoError:
            if os.path.isfile(path):  # offline: fall back to stale copy
                with open(path, 'rb') as handle:
                    return handle.read()
            raise
        with open(path, 'wb') as handle:
            handle.write(data)
        return data

    def packages(self, dirs, force=False):
        """Merge packages from all dirs of a repository."""
        merged = {}
        for d in dirs:
            data = self.fetch(d['info'], force)
            for addon_id, pkg in parse_addons_xml(data, d['datadir'], d.get('artdir')).items():
                old = merged.get(addon_id)
                if old is None or version_key(pkg['version']) > version_key(old['version']):
                    merged[addon_id] = pkg
        return merged

    def clear(self):
        for name in os.listdir(self.cache_dir):
            if name.endswith('.xml'):
                try:
                    os.remove(os.path.join(self.cache_dir, name))
                except OSError:
                    pass


# --------------------------------------------------------------------------
# Custom sources storage
# --------------------------------------------------------------------------
class SourceStore(object):
    def __init__(self, path):
        self.path = path

    def load(self):
        try:
            with open(self.path, 'r') as handle:
                return json.load(handle)
        except (IOError, OSError, ValueError):
            return []

    def save(self, sources):
        folder = os.path.dirname(self.path)
        if not os.path.isdir(folder):
            os.makedirs(folder)
        with open(self.path, 'w') as handle:
            json.dump(sources, handle, indent=2)

    def get(self, sid):
        return next((s for s in self.load() if s['sid'] == sid), None)

    def add(self, name, url, resolved):
        sources = self.load()
        sid = hashlib.md5(url.encode('utf-8')).hexdigest()[:10]
        sources = [s for s in sources if s['sid'] != sid]
        sources.append({'sid': sid, 'name': name, 'url': url, 'dirs': resolved['dirs'],
                        'repo_zip': resolved.get('repo_zip'), 'repo_id': resolved.get('repo_id')})
        self.save(sources)
        return sid

    def update(self, sid, **changes):
        sources = self.load()
        for s in sources:
            if s['sid'] == sid:
                s.update(changes)
        self.save(sources)

    def remove(self, sid):
        self.save([s for s in self.load() if s['sid'] != sid])
