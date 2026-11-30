"""Add/remove a title on your Simkl custom lists (right-click menu)."""
from __future__ import annotations

import xbmc
import xbmcaddon
import xbmcgui

from resources.lib import prism_bridge as prism
from resources.lib.simkl import NotAuthorised, PremiumRequired, Simkl, SimklError

ADDON = xbmcaddon.Addon()
NAME = ADDON.getAddonInfo("name")
ID_KEYS = ("simkl", "tmdb", "imdb", "tvdb", "mal")
PRIVACY = ("public", "unlisted", "private")


def t(string_id: int) -> str:
    return ADDON.getLocalizedString(string_id)


def notify(msg: str, icon=xbmcgui.NOTIFICATION_INFO, ms: int = 4000) -> None:
    xbmcgui.Dialog().notification(NAME, msg, icon, ms)


# ------------------------------------------------------------ item refs
def ref_from_listitem(listitem) -> dict | None:
    """Build {"kind", "anime", "ids", "title", "year"} from the focused Kodi item.

    Prism tags movies/shows with uniqueids (simkl/tmdb/imdb/tvdb/mal) and, on
    seasons/episodes, the parent show's ids as tvshow.<x>_id properties."""
    tag = listitem.getVideoInfoTag()
    mediatype = (tag.getMediaType() or "").lower()
    ids: dict = {}
    if mediatype in ("season", "episode"):
        for key in ID_KEYS:
            value = listitem.getProperty(f"tvshow.{key}_id")
            if value:
                ids[key] = value
        title, year, kind = tag.getTVShowTitle() or tag.getTitle(), 0, "show"
    elif mediatype in ("movie", "tvshow"):
        for key in ID_KEYS:
            value = tag.getUniqueID(key) or listitem.getProperty(f"{key}_id")
            if value:
                ids[key] = value
        if not ids.get("imdb") and str(tag.getIMDBNumber() or "").startswith("tt"):
            ids["imdb"] = tag.getIMDBNumber()
        title, year = tag.getTitle(), tag.getYear()
        kind = "movie" if mediatype == "movie" else "show"
    else:
        return None
    ids = _clean_ids(ids)
    if not ids:
        return None
    anime = True if ids.get("mal") or listitem.getProperty("media_kind") == "anime" else None
    return {"kind": kind, "anime": anime, "ids": ids, "title": title or "", "year": int(year or 0)}


def _clean_ids(ids: dict) -> dict:
    out = {}
    for key, value in ids.items():
        value = str(value or "").strip()
        if not value or value == "0":
            continue
        if key in ("simkl", "tmdb", "tvdb", "mal"):
            if not value.isdigit():
                continue
            out[key] = int(value)
        elif key == "imdb" and value.startswith("tt"):
            out[key] = value
    return out


def _payload_ids(ref: dict) -> dict:
    ids = ref["ids"]
    # Simkl id is unambiguous; otherwise send everything we have.
    return {"simkl": ids["simkl"]} if ids.get("simkl") else dict(ids)


def _bucket(ref: dict) -> str:
    return "movies" if ref["kind"] == "movie" else ("anime" if ref.get("anime") else "shows")


def _accepts(entry: dict, ref: dict) -> bool:
    media = str(entry.get("media_type") or "").lower()
    if ref["kind"] == "movie":
        return media in ("movies", "movie", "")
    if ref.get("anime"):
        return media in ("anime", "")
    return media in ("tv", "anime", "")


def _contains(items: list[dict], ref: dict) -> bool:
    want = ref["ids"]
    for item in items:
        ids = item.get("ids") or {}
        for key, other in (("simkl", "simkl_id"), ("tmdb", "tmdb"), ("imdb", "imdb"), ("tvdb", "tvdb"),
                           ("mal", "mal")):
            if want.get(key) and str(ids.get(other) or "") == str(want[key]):
                return True
    return False


# --------------------------------------------------------------- dialogs
class _Busy:
    def __enter__(self):
        xbmc.executebuiltin("ActivateWindow(busydialognocancel)")

    def __exit__(self, *exc):
        xbmc.executebuiltin("Dialog.Close(busydialognocancel)")


def _client() -> Simkl | None:
    if not prism.is_authorised():
        if xbmcgui.Dialog().yesno(NAME, t(32103) + "?"):
            prism.run_prism_auth()
        return None
    try:
        return Simkl()
    except SimklError as exc:
        notify(str(exc), xbmcgui.NOTIFICATION_ERROR)
        return None


def _report(exc: Exception) -> None:
    if isinstance(exc, NotAuthorised):
        notify(t(32123), xbmcgui.NOTIFICATION_WARNING, 6000)
    elif isinstance(exc, PremiumRequired):
        notify(t(32210), xbmcgui.NOTIFICATION_WARNING, 6000)
    else:
        notify(str(exc), xbmcgui.NOTIFICATION_ERROR, 5000)
    xbmc.log(f"[plugin.video.prism.simkllists] {exc!r}", xbmc.LOGWARNING)


def _new_list(client: Simkl, ref: dict) -> tuple[int, str] | None:
    name = xbmcgui.Dialog().input(t(32202))
    if not name.strip():
        return None
    if ref["kind"] == "movie":
        media = "movies"
    elif ref.get("anime"):
        media = "anime"
    else:
        choice = xbmcgui.Dialog().select(t(32203), [t(32106), t(32107)])
        if choice < 0:
            return None
        media = ("tv", "anime")[choice]
        if media == "anime":
            ref["anime"] = True
    privacy = xbmcgui.Dialog().select(t(32204), [t(32205), t(32206), t(32207)])
    if privacy < 0:
        return None
    name = name.strip()[:255]
    with _Busy():
        return client.create_list(name, media, PRIVACY[privacy]), name


def _refresh_our_containers() -> None:
    if xbmc.getInfoLabel("Container.PluginName") == ADDON.getAddonInfo("id"):
        xbmc.executebuiltin("Container.Refresh")


def manage(ref: dict) -> None:
    """Multi-select of your lists: ticked = on the list. Applies the difference."""
    client = _client()
    if not client:
        return
    label = ref["title"] + (f" ({ref['year']})" if ref.get("year") else "")
    try:
        with _Busy():
            lists = [e for e in client.writable_lists() if _accepts(e, ref)]
            member = []
            for entry in lists:
                try:
                    member.append(_contains(client.list_items(int(entry["id"])).get("items") or [], ref))
                except PremiumRequired:
                    raise
                except SimklError:
                    member.append(False)
    except SimklError as exc:
        _report(exc)
        return

    options = [f"[B]{t(32201)}[/B]"]
    for entry in lists:
        count = int((entry.get("counts") or {}).get("items") or 0)
        options.append(f"{entry.get('name')}  [COLOR grey]({t(32109) % count})[/COLOR]")
    preselect = [i + 1 for i, on in enumerate(member) if on]
    chosen = xbmcgui.Dialog().multiselect(f"{t(32200)}: {label}", options, preselect=preselect)
    if chosen is None:
        return

    chosen = set(chosen)
    to_add = [lists[i - 1] for i in chosen if i > 0 and not member[i - 1]]
    to_remove = [lists[i] for i, on in enumerate(member) if on and (i + 1) not in chosen]
    added, removed, problems = [], [], []

    try:
        if 0 in chosen:
            created = _new_list(client, ref)
            if created:
                to_add.append({"id": created[0], "name": created[1]})
    except SimklError as exc:
        _report(exc)
        return

    with _Busy():
        for entry in to_add:
            try:
                result = client.add_items(int(entry["id"]), _bucket(ref), _payload_ids(ref))
                if result.get("added") or result.get("existing") or result.get("updated"):
                    added.append(entry.get("name"))
                elif result.get("wrong_type"):
                    problems.append(f"{entry.get('name')}: {t(32208)}")
                else:
                    problems.append(f"{entry.get('name')}: {t(32209)}")
            except SimklError as exc:
                if isinstance(exc, (NotAuthorised, PremiumRequired)):
                    _report(exc)
                    return
                problems.append(f"{entry.get('name')}: {exc}")
        for entry in to_remove:
            try:
                client.remove_items(int(entry["id"]), _bucket(ref), _payload_ids(ref))
                removed.append(entry.get("name"))
            except SimklError as exc:
                if isinstance(exc, (NotAuthorised, PremiumRequired)):
                    _report(exc)
                    return
                problems.append(f"{entry.get('name')}: {exc}")

    if problems:
        xbmcgui.Dialog().ok(NAME, "\n".join(problems))
    parts = []
    if added:
        parts.append(t(32211) % ", ".join(added))
    if removed:
        parts.append(t(32212) % ", ".join(removed))
    if parts:
        notify(" · ".join(parts))
        _refresh_our_containers()

