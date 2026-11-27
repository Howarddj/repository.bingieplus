#!/usr/bin/env python3
"""Build the Kodi repository files for repository.bingieplus.

    python3 build_repo.py [EXTRA_ADDON_FOLDER ...]

Zips every add-on folder in src/ and the repository add-on itself, plus any extra
add-on folders given on the command line (for example a checkout of skin.bingie),
into zips/<id>/<id>-<version>.zip. Each add-on's icon and fanart are copied next to
its zips so Kodi can show them while browsing. zips/addons.xml and addons.xml.md5 are
then rebuilt from the newest zip of every add-on. Bump an add-on's version in its
addon.xml before rebuilding, or Kodi won't offer the update.
"""
import hashlib
import os
import re
import shutil
import sys
import xml.etree.ElementTree as ET
import zipfile

ROOT = os.path.dirname(os.path.abspath(__file__))
ZIPS = os.path.join(ROOT, "zips")
REPO_ID = "repository.bingieplus"
SKIP_DIRS = {".git", ".github", "__pycache__", ".idea", ".vscode"}
SKIP_FILES = {".gitignore", ".gitattributes", ".DS_Store", "Thumbs.db"}
SKIP_EXT = (".pyc", ".pyo", ".xcf")
FIXED_TIME = (2026, 1, 1, 0, 0, 0)  # same input -> byte-identical zip


def addon_info(folder):
    root = ET.parse(os.path.join(folder, "addon.xml")).getroot()
    return root.get("id"), root.get("version"), root


def version_key(version):
    return [int(p) if p.isdigit() else p for p in re.split(r"[.\-+~]", version)]


def package(folder):
    addon_id, version, root = addon_info(folder)
    out_dir = os.path.join(ZIPS, addon_id)
    os.makedirs(out_dir, exist_ok=True)
    target = os.path.join(out_dir, f"{addon_id}-{version}.zip")
    files = []
    for base, dirs, names in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for name in sorted(names):
            if name in SKIP_FILES or name.endswith(SKIP_EXT):
                continue
            files.append(os.path.join(base, name))
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in files:
            arc = os.path.join(addon_id, os.path.relpath(path, folder)).replace(os.sep, "/")
            info = zipfile.ZipInfo(arc, FIXED_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            with open(path, "rb") as fh:
                zf.writestr(info, fh.read())
    # Kodi loads repository artwork from <datadir>/<id>/<asset path>
    assets = root.find("./extension[@point='xbmc.addon.metadata']/assets")
    for asset in list(assets) if assets is not None else []:
        if asset.tag in ("icon", "fanart") and asset.text:
            src = os.path.join(folder, asset.text.strip())
            if os.path.isfile(src):
                dst = os.path.join(out_dir, asset.text.strip())
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copyfile(src, dst)
    print(f"  {addon_id} {version} ({len(files)} files)")
    return target


def newest_zips():
    newest = {}
    for addon_id in sorted(os.listdir(ZIPS)):
        d = os.path.join(ZIPS, addon_id)
        if not os.path.isdir(d):
            continue
        found = []
        for name in os.listdir(d):
            m = re.fullmatch(re.escape(addon_id) + r"-(.+)\.zip", name)
            if m:
                found.append((version_key(m.group(1)), os.path.join(d, name)))
        if found:
            newest[addon_id] = max(found)[1]
    return newest


def write_index():
    parts = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<addons>\n']
    for addon_id, path in newest_zips().items():
        with zipfile.ZipFile(path) as zf:
            xml = zf.read(f"{addon_id}/addon.xml").decode("utf-8")
        xml = re.sub(r"^\s*<\?xml[^>]*\?>\s*", "", xml.lstrip("﻿"))
        parts.append(xml.rstrip() + "\n\n")
    parts.append("</addons>\n")
    text = "".join(parts)
    ET.fromstring(text.encode("utf-8"))  # fail loudly on bad XML
    with open(os.path.join(ZIPS, "addons.xml"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    md5 = hashlib.md5(text.encode("utf-8")).hexdigest()
    with open(os.path.join(ZIPS, "addons.xml.md5"), "w", newline="\n") as fh:
        fh.write(md5)
    print(f"  addons.xml: {len(newest_zips())} add-ons, md5 {md5}")


def main(extra):
    os.makedirs(ZIPS, exist_ok=True)
    folders = [os.path.join(ROOT, REPO_ID)]
    src = os.path.join(ROOT, "src")
    if os.path.isdir(src):
        folders += [os.path.join(src, d) for d in sorted(os.listdir(src))
                    if os.path.isfile(os.path.join(src, d, "addon.xml"))]
    folders += [os.path.abspath(p) for p in extra]
    print("Packaging:")
    for folder in folders:
        zip_path = package(folder)
        if os.path.basename(folder) == REPO_ID:
            # Install zip at the top level for "Install from zip file"
            shutil.copyfile(zip_path, os.path.join(ROOT, os.path.basename(zip_path)))
    write_index()


if __name__ == "__main__":
    main(sys.argv[1:])
