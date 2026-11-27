"""Tiny JSON-on-disk cache in this add-on's profile folder."""
from __future__ import annotations

import hashlib
import json
import os
import time

import xbmcaddon
import xbmcvfs


def _folder() -> str:
    path = xbmcvfs.translatePath(xbmcaddon.Addon().getAddonInfo("profile"))
    path = os.path.join(path, "cache")
    if not os.path.isdir(path):
        os.makedirs(path, exist_ok=True)
    return path


def _path(key: str) -> str:
    return os.path.join(_folder(), hashlib.md5(key.encode("utf-8")).hexdigest() + ".json")


def get(key: str) -> dict | None:
    """Return {"saved": ts, "stamp": str|None, "data": ...} or None."""
    try:
        with open(_path(key), "r", encoding="utf-8") as handle:
            entry = json.load(handle)
    except (OSError, ValueError):
        return None
    return entry if isinstance(entry, dict) and "data" in entry else None


def put(key: str, data, stamp: str | None = None) -> None:
    entry = {"saved": time.time(), "stamp": stamp, "data": data}
    tmp = _path(key) + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(entry, handle)
        os.replace(tmp, _path(key))
    except OSError:
        pass


def touch(key: str, entry: dict) -> None:
    put(key, entry.get("data"), entry.get("stamp"))


def delete(key: str) -> None:
    try:
        os.remove(_path(key))
    except OSError:
        pass


def clear() -> int:
    removed = 0
    folder = _folder()
    for name in os.listdir(folder):
        if name.endswith(".json"):
            try:
                os.remove(os.path.join(folder, name))
                removed += 1
            except OSError:
                pass
    return removed
