"""Plugin entry: menus, list rendering and widget paths.

URL scheme (all stable, so they can be used as skin widgets):
    ?mode=lists                         your custom lists (folders)
    ?mode=list&id=<list_id>             items of one list
          [&type=movie|tv|anime]        only one media type
          [&sort=list|title|year|rating|released][&reverse=1]
          [&widget=1]                   widget mode: first N items, no paging rows
    ?mode=widgets                       ready-made widget paths
"""
from __future__ import annotations

import sys
from urllib.parse import parse_qsl, urlencode

import xbmc
import xbmcaddon
import xbmcgui
import xbmcplugin

from resources.lib import cache, enrich, prism_bridge as prism
from resources.lib.simkl import NotAuthorised, PremiumRequired, Simkl, SimklError

ADDON = xbmcaddon.Addon()
ADDON_ID = ADDON.getAddonInfo("id")
BASE = f"plugin://{ADDON_ID}/"
ICON = ADDON.getAddonInfo("icon")
FANART = ADDON.getAddonInfo("fanart")
IMG = "https://wsrv.nl/?url=https://simkl.in"

TYPES = ("movie", "tv", "anime")
TYPE_LABEL = {"movie": 32105, "tv": 32106, "anime": 32107}
SORTS = ("list", "title", "year", "rating", "released")

HANDLE = -1
PARAMS: dict[str, str] = {}


def t(string_id: int) -> str:
    return ADDON.getLocalizedString(string_id)


def url(**params) -> str:
    return BASE + "?" + urlencode({k: v for k, v in params.items() if v not in (None, "")})


def notify(msg: str, icon=xbmcgui.NOTIFICATION_INFO, ms: int = 4000) -> None:
    xbmcgui.Dialog().notification(ADDON.getAddonInfo("name"), msg, icon, ms)


def is_widget() -> bool:
    if PARAMS.get("widget") == "1":
        return True
    # Called from a skin widget rather than the Videos window.
    return not xbmc.getCondVisibility("Window.IsActive(videos)") and not xbmc.getCondVisibility(
        "Window.IsActive(10025)"
    )


# ------------------------------------------------------------------ images
def poster(path: str | None, size: str = "_m") -> str:
    if not path:
        return ""
    if str(path).startswith("http"):
        return str(path)
    return f"{IMG}/posters/{path}{size}.webp&q=90"


def fanart(path: str | None, size: str = "_medium") -> str:
    if not path:
        return ""
    if str(path).startswith("http"):
        return str(path)
    ext = "jpg" if size == "_d" else "webp"
    return f"{IMG}/fanart/{path}{size}.{ext}&q=90"


# --------------------------------------------------------------- directory
def folder(label: str, link: str, *, art: dict | None = None, plot: str = "", label2: str = "",
           cm: list | None = None, is_folder: bool = True) -> None:
    li = xbmcgui.ListItem(label, label2, offscreen=True)
    li.setArt(art or {"icon": ICON, "thumb": ICON, "poster": ICON, "fanart": FANART})
    _set_info(li, {"title": label, "plot": plot, "mediatype": ""})
    if cm:
        li.addContextMenuItems(cm)
    xbmcplugin.addDirectoryItem(HANDLE, link, li, isFolder=is_folder)


def end(content: str = "", cache_to_disc: bool = False, ok: bool = True) -> None:
    if content:
        xbmcplugin.setContent(HANDLE, content)
    xbmcplugin.endOfDirectory(HANDLE, succeeded=ok, cacheToDisc=cache_to_disc)


def _set_info(li: xbmcgui.ListItem, info: dict, uniqueids: dict | None = None,
              ratings: dict | None = None) -> None:
    """InfoTagVideo on Kodi 20+, setInfo on Kodi 19."""
    info = {k: v for k, v in info.items() if v not in (None, "", [], 0) or k == "mediatype"}
    tag = getattr(li, "getVideoInfoTag", None)
    if tag is None:
        li.setInfo("video", info)
        if uniqueids:
            li.setUniqueIDs(uniqueids, "tmdb" if "tmdb" in uniqueids else "simkl")
        for name, (value, votes) in (ratings or {}).items():
            li.setRating(name, value, votes, name == "simkl")
        return
    tag = li.getVideoInfoTag()
    setters = {
        "title": tag.setTitle, "originaltitle": tag.setOriginalTitle, "plot": tag.setPlot,
        "plotoutline": tag.setPlotOutline, "year": tag.setYear, "mediatype": tag.setMediaType,
        "genre": tag.setGenres, "studio": tag.setStudios, "country": tag.setCountries,
        "premiered": tag.setPremiered, "duration": tag.setDuration, "status": tag.setTvShowStatus,
        "imdbnumber": tag.setIMDBNumber, "tagline": tag.setTagLine, "playcount": tag.setPlaycount,
    }
    for key, value in info.items():
        setter = setters.get(key)
        if setter is None:
            continue
        try:
            setter(value)
        except (TypeError, ValueError):
            pass
    if uniqueids:
        tag.setUniqueIDs(uniqueids, "tmdb" if "tmdb" in uniqueids else "simkl")
    for name, (value, votes) in (ratings or {}).items():
        tag.setRating(value, votes, name, name == "simkl")


# ------------------------------------------------------------------- menus
def root() -> None:
    if not prism.is_authorised():
        folder(t(32103), url(mode="auth"), plot=t(32104), is_folder=False)
        end()
        return
    folder(t(32100), url(mode="lists"))
    folder(t(32101), url(mode="widgets"), plot=t(32111))
    folder(t(32102), url(mode="settings"), is_folder=False)
    end()


def _client() -> Simkl | None:
    try:
        return Simkl()
    except SimklError as exc:
        notify(str(exc), xbmcgui.NOTIFICATION_ERROR)
        return None


def _handle_error(exc: Exception) -> None:
    if isinstance(exc, NotAuthorised):
        notify(t(32123), xbmcgui.NOTIFICATION_WARNING, 6000)
    elif isinstance(exc, PremiumRequired):
        notify(t(32113), xbmcgui.NOTIFICATION_WARNING, 6000)
    else:
        notify(str(exc), xbmcgui.NOTIFICATION_ERROR)
    xbmc.log(f"[{ADDON_ID}] {exc!r}", xbmc.LOGWARNING)


def _list_art(entry: dict) -> dict:
    tops = [i for i in entry.get("top_items") or [] if isinstance(i, dict) and i.get("poster")]
    if not tops:
        return {"icon": ICON, "thumb": ICON, "poster": ICON, "fanart": FANART}
    art = {"poster": poster(tops[0]["poster"]), "thumb": poster(tops[0]["poster"]),
           "icon": poster(tops[0]["poster"], "_c"), "fanart": FANART}
    return art


def _list_types(entry: dict) -> list[str]:
    """Media types to offer as splits. Uses media_type and the preview items."""
    found = []
    media = str(entry.get("media_type") or "").lower()
    for item in entry.get("top_items") or entry.get("items") or []:
        kind = _kind(item)
        if kind and kind not in found:
            found.append(kind)
    if media in TYPES and media not in found:
        found.insert(0, media)
    return found


def _kind(item: dict) -> str | None:
    kind = str(item.get("type") or "").lower()
    if kind in ("movies",):
        kind = "movie"
    if kind in ("show", "shows"):
        kind = "tv"
    return kind if kind in TYPES else None


def _lists_cm(list_id, name: str, kind: str | None = None) -> list:
    return [
        (t(32115), f"RunPlugin({url(mode='refresh', id=list_id)})"),
        (t(32116), f"RunPlugin({url(mode='widget_path', id=list_id, type=kind, name=name)})"),
    ]


def my_lists() -> None:
    client = _client()
    if not client:
        return end(ok=False)
    try:
        lists = client.user_lists()
    except SimklError as exc:
        _handle_error(exc)
        return end(ok=False)
    if not lists:
        notify(t(32112))
    me = prism.username().lower()
    for entry in lists:
        list_id = entry["id"]
        name = str(entry.get("name") or list_id)
        count = int((entry.get("counts") or {}).get("items") or 0)
        owner = str((entry.get("user") or {}).get("name") or "")
        desc = entry.get("description") or {}
        plot = (desc.get("full") or desc.get("short") or "") if isinstance(desc, dict) else str(desc)
        if owner and owner.lower() != me:
            plot = (t(32122) % owner) + ("\n" + plot if plot else "")
        folder(
            name,
            url(mode="list", id=list_id, widget="1" if PARAMS.get("widget") == "1" else None),
            art=_list_art(entry),
            plot=plot,
            label2=t(32109) % count,
            cm=_lists_cm(list_id, name),
        )
    end("videos")


def widgets_menu() -> None:
    client = _client()
    if not client:
        return end(ok=False)
    try:
        lists = client.user_lists()
    except SimklError as exc:
        _handle_error(exc)
        return end(ok=False)
    folder(t(32110), url(mode="lists", widget="1"), plot=t(32111))
    for entry in lists:
        list_id, name = entry["id"], str(entry.get("name") or entry["id"])
        art = _list_art(entry)
        folder(name, url(mode="list", id=list_id, widget="1"), art=art, plot=t(32111),
               cm=_lists_cm(list_id, name))
        kinds = _list_types(entry)
        if len(kinds) > 1:
            for kind in kinds:
                label = f"{name} - {t(TYPE_LABEL[kind])}"
                folder(label, url(mode="list", id=list_id, type=kind, widget="1"), art=art,
                       plot=t(32111), cm=_lists_cm(list_id, label, kind))
    end("videos")


# ------------------------------------------------------------- list items
def _sort_items(items: list[dict]) -> list[dict]:
    sort = PARAMS.get("sort")
    if sort not in SORTS:
        try:
            sort = SORTS[int(ADDON.getSetting("items.sort") or 0)]
        except (ValueError, IndexError):
            sort = "list"
    reverse = PARAMS.get("reverse") == "1" if "reverse" in PARAMS else ADDON.getSettingBool("items.reverse")

    def rating(item):
        return float(((item.get("ratings") or {}).get("simkl") or {}).get("rating") or 0)

    keys = {
        "list": None,
        "title": lambda i: _title_key(i.get("title")),
        "year": lambda i: -int(i.get("year") or 0),
        "rating": lambda i: -rating(i),
        "released": lambda i: str(i.get("release_date") or ""),
    }
    out = list(items)
    if keys[sort] is not None:
        out.sort(key=keys[sort])
        if sort == "released":
            out.reverse()
    if reverse:
        out.reverse()
    return out


def _title_key(title) -> str:
    text = str(title or "").lower().strip()
    for article in ("the ", "a ", "an "):
        if text.startswith(article):
            return text[len(article):]
    return text


def _build_item(item: dict, extra: dict | None = None):
    kind = _kind(item)
    ids = item.get("ids") or {}
    if not kind or not ids.get("simkl_id"):
        return None
    title = str(item.get("title") or ids.get("slug") or "")
    year = int(item.get("year") or 0) or None
    is_movie = kind == "movie"

    li = xbmcgui.ListItem(f"{title} ({year})" if year and not is_widget() else title, offscreen=True)
    p, f = item.get("poster"), item.get("fanart")
    li.setArt({
        "poster": poster(p), "thumb": poster(p), "icon": poster(p, "_c"),
        "fanart": fanart(f) or FANART, "landscape": fanart(f, "_w") or poster(p, "_w"),
    })

    runtime = item.get("runtime") if is_movie else item.get("runtime_episode")
    info = {
        "title": title,
        "year": year,
        "plot": item.get("overview") or item.get("metadata") or "",
        "genre": list(item.get("genres") or []),
        "country": [str(c).upper() for c in item.get("origin_countries") or []],
        "premiered": str(item.get("release_date") or "")[:10],
        "duration": int(runtime or 0) * 60,
        "studio": [item["network"]] if item.get("network") else [],
        "imdbnumber": ids.get("imdb") or "",
        "mediatype": "movie" if is_movie else "tvshow",
    }
    if not is_movie:
        info["status"] = {"ongoing": "Continuing", "ended": "Ended"}.get(str(item.get("status") or ""), "")
    # Prism's art, rating properties and watched state (clearlogo, playcount, progress...).
    enrich.apply(li, extra, is_movie, info)
    uniqueids = {k: str(ids[k]) for k in ("tmdb", "imdb", "tvdb") if ids.get(k)}
    uniqueids["simkl"] = str(ids["simkl_id"])
    ratings = {}
    for name, block in (item.get("ratings") or {}).items():
        if isinstance(block, dict) and block.get("rating"):
            ratings[name] = (float(block["rating"]), int(block.get("votes") or 0))
    _set_info(li, info, uniqueids, ratings)

    for key, value in (("TotalSeasons", item.get("total_seasons") if not li.getProperty("TotalSeasons") else None),
                       ("TotalEpisodes", item.get("total_episodes") if not li.getProperty("TotalEpisodes") else None),
                       ("simkl_id", ids["simkl_id"]), ("tmdb_id", ids.get("tmdb")),
                       ("imdb_id", ids.get("imdb")), ("media_kind", kind)):
        if value:
            li.setProperty(key, str(value))
    note = item.get("note") or {}
    if isinstance(note, dict) and note.get("public"):
        li.setProperty("list_note", str(note["public"]))

    if is_movie:
        path = prism.movie_play_url(item)
        li.setProperty("IsPlayable", "true")
        cm = [(t(32117), f"PlayMedia({prism.source_select_url(item)})")]
        return path, li, False, cm
    catalog = "anime" if kind == "anime" else "tv"
    path = prism.show_url(item, catalog)
    return path, li, True, [(t(32121), f"ActivateWindow(Videos,{path},return)")]


def list_view() -> None:
    try:
        list_id = int(PARAMS.get("id") or 0)
    except ValueError:
        list_id = 0
    if not list_id:
        return end(ok=False)
    client = _client()
    if not client:
        return end(ok=False)
    try:
        data = client.list_items(list_id)
    except SimklError as exc:
        _handle_error(exc)
        return end(ok=False)

    xbmcplugin.setPluginCategory(HANDLE, str(data.get("name") or ""))
    items = data.get("items") or []
    kind_filter = PARAMS.get("type")
    widget = is_widget()

    # Split folders at the top of a mixed list (browsing only, never in widgets).
    page = max(1, int(PARAMS.get("page") or 1))
    if not kind_filter and not widget and page == 1 and ADDON.getSettingBool("lists.split_folders"):
        kinds = [k for k in TYPES if any(_kind(i) == k for i in items)]
        if len(kinds) > 1:
            for kind in kinds:
                count = sum(1 for i in items if _kind(i) == kind)
                folder(f"[B]{t(TYPE_LABEL[kind])}[/B]", url(mode="list", id=list_id, type=kind),
                       label2=t(32109) % count, plot=t(32109) % count,
                       cm=_lists_cm(list_id, f"{data.get('name')} - {t(TYPE_LABEL[kind])}", kind))

    if kind_filter in TYPES:
        items = [i for i in items if _kind(i) == kind_filter]
    items = _sort_items(items)

    if widget:
        limit = int(ADDON.getSetting("widget.limit") or 30)
        page_items, has_next = items[:limit], False
    else:
        limit = int(ADDON.getSetting("items.per_page") or 40)
        start = (page - 1) * limit
        page_items, has_next = items[start:start + limit], len(items) > start + limit

    if not items:
        notify(t(32114))

    try:
        extras = enrich.lookup(page_items, _kind)
    except Exception as exc:  # enrichment must never break a widget
        xbmc.log(f"[{ADDON_ID}] enrichment failed: {exc!r}", xbmc.LOGWARNING)
        extras = {}

    kinds_seen = set()
    for item in page_items:
        built = _build_item(item, extras.get(int((item.get("ids") or {}).get("simkl_id") or 0)))
        if not built:
            continue
        path, li, is_folder, cm = built
        # Simkl list actions come from the single global "Simkl lists..." entry; only
        # Prism hand-offs are added per item.
        li.addContextMenuItems(cm)
        kinds_seen.add("movie" if not is_folder else "show")
        xbmcplugin.addDirectoryItem(HANDLE, path, li, isFolder=is_folder)

    if has_next:
        folder(t(32108), url(mode="list", id=list_id, type=kind_filter, page=page + 1,
                             sort=PARAMS.get("sort"), reverse=PARAMS.get("reverse")),
               label2=str(page + 1))

    content = "movies" if kinds_seen == {"movie"} else "tvshows" if kinds_seen == {"show"} else "videos"
    if not widget and (PARAMS.get("sort") or "list") == "list":
        xbmcplugin.addSortMethod(HANDLE, xbmcplugin.SORT_METHOD_UNSORTED)
        xbmcplugin.addSortMethod(HANDLE, xbmcplugin.SORT_METHOD_LABEL_IGNORE_THE)
        xbmcplugin.addSortMethod(HANDLE, xbmcplugin.SORT_METHOD_VIDEO_YEAR)
        xbmcplugin.addSortMethod(HANDLE, xbmcplugin.SORT_METHOD_VIDEO_RATING)
    end(content)


# ----------------------------------------------------------------- actions
def refresh() -> None:
    client = _client()
    if not client:
        return
    try:
        list_id = PARAMS.get("id")
        if list_id:
            client.list_items(int(list_id), force=True)
        client.user_lists(force=True)
    except SimklError as exc:
        _handle_error(exc)
        return
    xbmc.executebuiltin("Container.Refresh")


def widget_path() -> None:
    path = url(mode="list", id=PARAMS.get("id"), type=PARAMS.get("type"), widget="1")
    name = PARAMS.get("name") or ""
    xbmcgui.Dialog().textviewer(f"{t(32119)}: {name}", f"{t(32120)}\n\n{path}\n\n{t(32111)}")


def clear_cache() -> None:
    cache.clear()
    notify(t(32118))


def run() -> None:
    global HANDLE, PARAMS
    try:
        HANDLE = int(sys.argv[1])
    except (IndexError, ValueError):
        HANDLE = -1
    PARAMS = dict(parse_qsl(sys.argv[2].lstrip("?"))) if len(sys.argv) > 2 else {}
    mode = PARAMS.get("mode")

    routes = {
        None: root,
        "lists": my_lists,
        "list": list_view,
        "widgets": widgets_menu,
        "refresh": refresh,
        "widget_path": widget_path,
        "clear_cache": clear_cache,
        "auth": prism.run_prism_auth,
        "settings": ADDON.openSettings,
        "prism_settings": prism.open_prism_settings,
    }
    routes.get(mode, root)()
