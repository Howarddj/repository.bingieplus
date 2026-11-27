"""Minimal Simkl client for the custom-list endpoints, authenticated with Prism's token."""
from __future__ import annotations

import json
import time

import xbmc
import xbmcaddon

from resources.lib import cache, prism_bridge as prism

API = "https://api.simkl.com"
# The client id is Prism's, so identify as Prism's registered app.
APP_NAME = "prism"
APP_VERSION = "1.0"
PAGE_LIMIT = 500          # Simkl max per page
MAX_ITEMS = 5000          # safety cap per list
ACTIVITY_TTL = 90         # seconds between /sync/activities checks


class SimklError(Exception):
    pass


class NotAuthorised(SimklError):
    pass


class PremiumRequired(SimklError):
    pass


def _addon():
    return xbmcaddon.Addon()


def _log(msg: str, level=xbmc.LOGDEBUG) -> None:
    xbmc.log(f"[plugin.video.prism.simkllists] {msg}", level)


def _ttl_seconds() -> int:
    try:
        return max(1, int(_addon().getSetting("cache.minutes") or 30)) * 60
    except ValueError:
        return 1800


class Simkl:
    def __init__(self):
        import requests

        if not prism.prism_installed():
            raise SimklError("Prism is not installed")
        self.client_id = prism.client_id()
        if not self.client_id:
            raise SimklError("Simkl client id not found (context.prism/info.db)")
        self.session = requests.Session()
        version = _addon().getAddonInfo("version")
        self.session.headers.update(
            {"User-Agent": f"prism-simkllists/{version}", "Content-Type": "application/json"}
        )

    # ------------------------------------------------------------------ http
    def _headers(self) -> dict:
        token = prism.access_token()
        if not token:
            raise NotAuthorised()
        return {"simkl-api-key": self.client_id, "Authorization": f"Bearer {token}"}

    def _request(self, method: str, path: str, params: dict | None = None, body=None, _retry=True):
        if not prism.is_authorised():
            raise NotAuthorised()
        if _retry and prism.token_stale():
            prism.request_token_refresh()
        query = {"client_id": self.client_id, "app-name": APP_NAME, "app-version": APP_VERSION}
        query.update(params or {})
        try:
            response = self.session.request(
                method,
                API + path,
                params=query,
                headers=self._headers(),
                data=json.dumps(body) if body is not None else None,
                timeout=20,
            )
        except Exception as exc:  # requests.RequestException and friends
            raise SimklError(f"Network error: {exc}") from exc

        if response.status_code == 401 and _retry:
            _log("401 from Simkl, asking Prism to refresh its token", xbmc.LOGINFO)
            if prism.request_token_refresh():
                return self._request(method, path, params, body, _retry=False)
            raise NotAuthorised()
        if response.status_code == 401:
            raise NotAuthorised()
        if response.status_code >= 400:
            code = _error_code(response)
            # Simkl runs one write per user at a time; a busy write is a 400 rate_limit.
            if response.status_code == 400 and code == "rate_limit" and _retry and method != "GET":
                xbmc.sleep(1500)
                return self._request(method, path, params, body, _retry=False)
            if code == "premium_only":
                raise PremiumRequired("Simkl PRO/VIP required")
            if code in ("insufficient_scope", "oauth2_token_required"):
                raise NotAuthorised()
            raise SimklError(_ERRORS.get(code) or _STATUS.get(response.status_code)
                             or f"Simkl HTTP {response.status_code}")
        if not response.text:
            return {}
        try:
            payload = response.json()
        except ValueError as exc:
            raise SimklError("Invalid response from Simkl") from exc
        if isinstance(payload, dict) and payload.get("error") == "premium_only":
            raise PremiumRequired(payload.get("message") or "Simkl PRO/VIP required")
        return payload

    # ------------------------------------------------------------- freshness
    def _activity_stamp(self) -> str | None:
        """Fingerprint of custom-list activity, so caches are only refetched on change."""
        entry = cache.get("activities")
        if entry and time.time() - entry.get("saved", 0) < ACTIVITY_TTL:
            return entry.get("stamp")
        try:
            payload = self._request("GET", "/sync/activities")
        except (NotAuthorised, PremiumRequired):
            raise
        except SimklError:
            return None
        lists = payload.get("custom_lists") if isinstance(payload, dict) else None
        stamp = json.dumps(lists, sort_keys=True) if lists else None
        cache.put("activities", None, stamp)
        return stamp

    def _cached(self, key: str, fetch, force: bool = False):
        entry = None if force else cache.get(key)
        if entry is not None:
            if time.time() - entry.get("saved", 0) < _ttl_seconds():
                return entry["data"]
            stamp = self._activity_stamp()
            if stamp is not None and stamp == entry.get("stamp"):
                cache.touch(key, entry)
                return entry["data"]
        stamp = self._activity_stamp()
        data = fetch()
        cache.put(key, data, stamp)
        return data

    # ------------------------------------------------------------------ user
    def user_id(self) -> int:
        stored = prism.user_id() or _addon().getSetting("simkl.user_id")
        if stored.isdigit():
            return int(stored)
        payload = self._request("POST", "/users/settings", body={})
        user = (payload or {}).get("user") or {}
        uid = user.get("id") or (payload or {}).get("account", {}).get("id")
        if not uid:
            raise SimklError("Could not read your Simkl user id")
        _addon().setSetting("simkl.user_id", str(int(uid)))
        return int(uid)

    # ----------------------------------------------------------------- lists
    def _user_list_params(self, followed: bool, collaborators: bool) -> dict:
        sort = ["updated", "name", "items", "created", "popularity"][_int(_addon().getSetting("lists.sort"))]
        params = {"limit": 500, "sort": sort}
        if sort == "name":
            params["direction"] = "asc"
        if followed:
            params["followed"] = "true"
        if collaborators:
            params["collaborators"] = "true"
        return params

    def _user_lists_key(self, uid: int, params: dict) -> str:
        return f"user_lists:{uid}:{json.dumps(params, sort_keys=True)}"

    def user_lists(self, force: bool = False, followed: bool | None = None,
                   collaborators: bool | None = None) -> list[dict]:
        addon = _addon()
        if followed is None:
            followed = addon.getSettingBool("lists.followed")
        if collaborators is None:
            collaborators = addon.getSettingBool("lists.collaborators")
        uid = self.user_id()
        params = self._user_list_params(followed, collaborators)

        def fetch():
            out, page = [], 1
            while True:
                payload = self._request("GET", f"/lists/user/{uid}", dict(params, page=page))
                rows = payload.get("lists") if isinstance(payload, dict) else payload
                out.extend(r for r in rows or [] if isinstance(r, dict) and r.get("id"))
                pages = int(((payload or {}).get("pagination") or {}).get("total_pages") or 1) if isinstance(payload, dict) else 1
                if page >= pages or not rows:
                    return out
                page += 1

        return self._cached(self._user_lists_key(uid, params), fetch, force)

    def writable_lists(self, force: bool = False) -> list[dict]:
        """Lists you own or collaborate on (auto lists can't take titles)."""
        rows = self.user_lists(force=force, followed=False, collaborators=True)
        return [r for r in rows if str(r.get("type") or "regular") != "auto"]

    # ---------------------------------------------------------------- writes
    def add_items(self, list_id: int, bucket: str, ids: dict) -> dict:
        payload = self._request("POST", f"/lists/{int(list_id)}/items", body={bucket: [{"ids": ids}]})
        self.invalidate(list_id)
        return payload if isinstance(payload, dict) else {}

    def remove_items(self, list_id: int, bucket: str, ids: dict) -> dict:
        payload = self._request("POST", f"/lists/{int(list_id)}/items/remove", body={bucket: [{"ids": ids}]})
        self.invalidate(list_id)
        return payload if isinstance(payload, dict) else {}

    def create_list(self, name: str, media_type: str, privacy: str = "public") -> int:
        payload = self._request("POST", "/lists", body={"name": name, "media_type": media_type,
                                                       "privacy": privacy})
        new_id = (payload or {}).get("id") if isinstance(payload, dict) else None
        if not new_id:
            raise SimklError("Simkl didn't return the new list")
        self.invalidate()
        return int(new_id)

    def invalidate(self, list_id: int | None = None) -> None:
        """Drop cached data touched by a write so menus and widgets show it straight away."""
        if list_id is not None:
            for extended in (0, 1):
                cache.delete(f"list:{int(list_id)}:{extended}")
        cache.delete("activities")
        uid = _addon().getSetting("simkl.user_id") or prism.user_id()
        if not uid.isdigit():
            return
        for followed in (False, True):
            for collaborators in (False, True):
                cache.delete(self._user_lists_key(int(uid), self._user_list_params(followed, collaborators)))

    def list_items(self, list_id: int, force: bool = False) -> dict:
        """Whole list (header + every item), cached. Paging/filtering is done locally."""
        extended = _addon().getSettingBool("items.plots")

        def fetch():
            header, items, page = {}, [], 1
            while True:
                params = {"limit": PAGE_LIMIT, "page": page}
                if extended:
                    params["extended"] = "full"
                payload = self._request("GET", f"/lists/{int(list_id)}", params)
                if not isinstance(payload, dict):
                    break
                if not header:
                    header = {k: v for k, v in payload.items() if k not in ("items", "pagination")}
                rows = payload.get("items") or []
                items.extend(r for r in rows if isinstance(r, dict) and (r.get("ids") or {}).get("simkl_id"))
                pages = int((payload.get("pagination") or {}).get("total_pages") or 1)
                if page >= pages or not rows or len(items) >= MAX_ITEMS:
                    break
                page += 1
            header["items"] = items
            return header

        return self._cached(f"list:{int(list_id)}:{int(extended)}", fetch, force)


_ERRORS = {
    "private_list": "This list is private",
    "no_access": "You don't have permission to change this list",
    "max_items": "This list is full for your Simkl plan",
    "max_items_total": "You've reached your Simkl plan's total list item limit",
    "max_lists": "You've reached your Simkl plan's list limit",
    "list_error": "Simkl won't accept titles for this list (auto list?)",
    "rate_limit": "Simkl is busy, try again in a moment",
    "url_failed": "Not found on Simkl",
}
_STATUS = {403: "Simkl refused the request", 404: "Not found on Simkl",
           429: "Simkl rate limit reached, try again later"}


def _error_code(response) -> str:
    try:
        body = response.json()
    except ValueError:
        return ""
    return str(body.get("error") or "") if isinstance(body, dict) else ""


def _int(value, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default
