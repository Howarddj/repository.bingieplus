"""Everything this add-on knows about Prism lives here.

Prism stays the single owner of the Simkl login: this module only *reads* its
settings and, when the access token is stale, asks Prism to refresh it (by
running a cheap Prism action) instead of rotating the refresh token itself.
"""
from __future__ import annotations

import json
import os
import sqlite3
import time
from urllib.parse import quote, urlencode

import xbmc
import xbmcaddon

PRISM_ID = "plugin.video.prism"
CONTEXT_ID = "context.prism"
PRISM_BASE = f"plugin://{PRISM_ID}/"

# Prism setting ids (resources/settings.xml in plugin.video.prism)
S_TOKEN = "simkl.auth"
S_REFRESH = "simkl.refresh"
S_EXPIRES = "simkl.token_expires"
S_USER_ID = "simkl.user_id"
S_USERNAME = "simkl.username"
S_CLIENT_ID = "simkl.client_id"


def _prism() -> xbmcaddon.Addon:
    # A fresh Addon object re-reads settings from disk, so token refreshes are seen.
    return xbmcaddon.Addon(PRISM_ID)


def setting(key: str) -> str:
    try:
        return (_prism().getSetting(key) or "").strip()
    except RuntimeError:
        return ""


def prism_installed() -> bool:
    try:
        _prism()
        return True
    except RuntimeError:
        return False


def access_token() -> str:
    return setting(S_TOKEN)


def is_authorised() -> bool:
    return bool(setting(S_TOKEN) or setting(S_REFRESH))


def token_expires() -> float:
    try:
        return float(setting(S_EXPIRES) or 0)
    except ValueError:
        return 0.0


def token_stale(margin: int = 120) -> bool:
    expires = token_expires()
    return bool(expires) and expires < time.time() + margin


def user_id() -> str:
    return setting(S_USER_ID)


def username() -> str:
    return setting(S_USERNAME)


def info_row(api_name: str):
    """Row (api_name, api_key, client_id, client_secret, description) from context.prism/info.db."""
    try:
        path = os.path.join(xbmcaddon.Addon(CONTEXT_ID).getAddonInfo("path"), "info.db")
    except RuntimeError:
        return None
    if not os.path.isfile(path):
        return None
    try:
        with sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=10) as conn:
            return conn.execute("SELECT * FROM info WHERE api_name=?", (api_name,)).fetchone()
    except sqlite3.Error:
        return None


def client_id() -> str:
    """Same lookup order as Prism's keys.get_client_id("Simkl")."""
    override = setting(S_CLIENT_ID)
    if override:
        return override
    row = info_row("Simkl")
    return (row[2] or "").strip() if row and len(row) > 2 and row[2] else ""


def request_token_refresh(wait_seconds: int = 12) -> bool:
    """Ask Prism to refresh its Simkl token; wait for the stored token to change."""
    before = access_token()
    xbmc.executebuiltin(f"RunPlugin({PRISM_BASE}?action=syncSimklActivities)")
    monitor = xbmc.Monitor()
    deadline = time.time() + wait_seconds
    while time.time() < deadline:
        if monitor.waitForAbort(0.5):
            return False
        current = access_token()
        if current and current != before:
            return True
    return False


def run_prism_auth() -> None:
    xbmc.executebuiltin(f"RunPlugin({PRISM_BASE}?action=authSimkl)")


def open_prism_settings() -> None:
    xbmc.executebuiltin(f"Addon.OpenSettings({PRISM_ID})")


# --------------------------------------------------------------------------
# Prism URLs. action_args is URL-quoted sorted JSON, exactly like Prism's
# tools.construct_action_args().
# --------------------------------------------------------------------------
def _url(action: str, action_args: dict | None = None, **extra) -> str:
    params = {"action": action}
    params.update({k: v for k, v in extra.items() if v is not None})
    query = urlencode(params)
    if action_args is not None:
        query += "&action_args=" + quote(json.dumps(action_args, sort_keys=True))
    return f"{PRISM_BASE}?{query}"


def movie_play_url(item: dict) -> str:
    """Movies go through Prism's TMDb Helper bridge, which resolves the TMDB id to Simkl,
    seeds Prism's sync DB and then runs getSources. Without a TMDB id we fall back to
    getSources with the Simkl id."""
    ids = item.get("ids") or {}
    tmdb = _int(ids.get("tmdb"))
    if tmdb:
        return _url("tmdbHelper", {"tmdb_id": tmdb, "item_type": "movie"})
    return _url(
        "getSources",
        {"mediatype": "movie", "simkl_id": int(ids["simkl_id"]), "catalog": "movie"},
    )


def show_url(item: dict, catalog: str) -> str:
    ids = item.get("ids") or {}
    return _url(
        "showSeasons",
        {"mediatype": "tvshow", "simkl_id": int(ids["simkl_id"]), "catalog": catalog},
    )


def source_select_url(item: dict) -> str:
    return movie_play_url(item) + "&source_select=true"


def _int(value) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
