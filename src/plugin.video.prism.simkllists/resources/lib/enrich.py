"""Give list items the same artwork and watched indicators Prism's own lists have.

Everything here is read-only against Prism's data (Prism is never modified):

* prism_meta.db  display_meta  -> Prism's art (clearlogo, keyart, banner, ...) and
                                  rating/award info for titles Prism has displayed
* simklSync.db   movies/shows/bookmarks -> watched state, episode counts, resume points
* TMDB images API (Prism's TMDB key) -> clearlogo for titles Prism hasn't seen yet,
                                  cached here for 30 days

Any failure (locked DB, schema change, no network) just means less enrichment.
"""
from __future__ import annotations

import json
import os
import sqlite3
from concurrent.futures import ThreadPoolExecutor

import xbmc
import xbmcaddon
import xbmcvfs

from resources.lib import cache, prism_bridge as prism

LOGO_TTL = 30 * 24 * 3600
TMDB_IMG = "https://image.tmdb.org/t/p/"

# Same property names Prism sets (resources/lib/modules/globals.py listitem_properties).
RATING_PROPERTIES = [
    (("awards",), "Awards"),
    (("oscar_wins",), "Oscar_Wins"),
    (("oscar_nominations",), "Oscar_Nominations"),
    (("award_wins",), "Award_Wins"),
    (("award_nominations",), "Award_Nominations"),
    (("metacritic_rating",), "Metacritic_Rating"),
    (("rating.tmdb", "rating"), "TMDb_Rating"),
    (("rating.tmdb", "votes"), "TMDb_Votes"),
    (("rating.tvdb", "rating"), "Tvdb_Rating"),
    (("rating.tvdb", "votes"), "Tvdb_Votes"),
    (("rating.imdb", "rating"), "IMDb_Rating"),
    (("rating.imdb", "votes"), "IMDb_Votes"),
    (("rating.simkl", "rating"), "Simkl_Rating"),
    (("rating.simkl", "votes"), "Simkl_Votes"),
    (("rating.mal", "rating"), "MAL_Rating"),
    (("rating.mal", "votes"), "MAL_Votes"),
    (("rottentomatoes_rating",), "RottenTomatoes_Rating"),
    (("rottentomatoes_image",), "RottenTomatoes_Image"),
    (("rottentomatoes_reviewstotal",), "RottenTomatoes_ReviewsTotal"),
    (("rottentomatoes_reviewsfresh",), "RottenTomatoes_ReviewsFresh"),
    (("rottentomatoes_reviewsrotten",), "RottenTomatoes_ReviewsRotten"),
    (("rottentomatoes_consensus",), "RottenTomatoes_Consensus"),
    (("rottentomatoes_usermeter",), "RottenTomatoes_UserMeter"),
    (("rottentomatoes_userreviews",), "RottenTomatoes_UserReviews"),
]


def _log(msg: str, level=xbmc.LOGDEBUG) -> None:
    xbmc.log(f"[plugin.video.prism.simkllists] {msg}", level)


def _prism_profile() -> str:
    try:
        return xbmcvfs.translatePath(xbmcaddon.Addon(prism.PRISM_ID).getAddonInfo("profile"))
    except RuntimeError:
        return ""


def _open_ro(name: str) -> sqlite3.Connection | None:
    path = os.path.join(_prism_profile(), name)
    if not os.path.isfile(path):
        return None
    try:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=3)
        conn.row_factory = sqlite3.Row
        return conn
    except sqlite3.Error as exc:
        _log(f"cannot open {name}: {exc}")
        return None


def _placeholders(values) -> str:
    return ",".join("?" for _ in values)


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    try:
        return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
    except sqlite3.Error:
        return set()


# ---------------------------------------------------------------- Prism DBs
def _display_meta(ids: list[int]) -> dict[tuple[str, int], dict]:
    """(media_type, simkl_id) -> {"art": {...}, "info": {...}} from prism_meta.db."""
    out: dict[tuple[str, int], dict] = {}
    conn = _open_ro("prism_meta.db")
    if conn is None:
        return out
    try:
        rows = conn.execute(
            f"SELECT media_type, simkl_id, info, art FROM display_meta WHERE simkl_id IN ({_placeholders(ids)})",
            ids,
        ).fetchall()
    except sqlite3.Error as exc:
        _log(f"display_meta read failed: {exc}")
        rows = []
    finally:
        conn.close()
    for row in rows:
        out[(str(row["media_type"]), int(row["simkl_id"]))] = {
            "art": _json(row["art"]),
            "info": _json(row["info"]),
        }
    return out


def _json(value) -> dict:
    if not value:
        return {}
    try:
        decoded = json.loads(value)
    except (TypeError, ValueError):
        return {}
    return decoded if isinstance(decoded, dict) else {}


def _sync_state(movie_ids: list[int], show_ids: list[int]) -> dict[str, dict[int, dict]]:
    """Watched state from simklSync.db (plain columns only; pickled blobs are not read)."""
    out = {"movies": {}, "shows": {}, "bookmarks": {}}
    conn = _open_ro("simklSync.db")
    if conn is None:
        return out
    try:
        if movie_ids:
            cols = _columns(conn, "movies")
            wanted = [c for c in ("simkl_id", "watched", "user_rating") if c in cols]
            if "simkl_id" in wanted:
                for row in conn.execute(
                    f"SELECT {','.join(wanted)} FROM movies WHERE simkl_id IN ({_placeholders(movie_ids)})", movie_ids
                ):
                    out["movies"][int(row["simkl_id"])] = dict(row)
        if show_ids:
            cols = _columns(conn, "shows")
            wanted = [c for c in ("simkl_id", "episode_count", "watched_episodes", "unwatched_episodes",
                                  "season_count", "user_rating") if c in cols]
            if "simkl_id" in wanted:
                for row in conn.execute(
                    f"SELECT {','.join(wanted)} FROM shows WHERE simkl_id IN ({_placeholders(show_ids)})", show_ids
                ):
                    out["shows"][int(row["simkl_id"])] = dict(row)
        if movie_ids and {"simkl_id", "resume_time", "percent_played"} <= _columns(conn, "bookmarks"):
            for row in conn.execute(
                "SELECT simkl_id, resume_time, percent_played FROM bookmarks "
                f"WHERE simkl_id IN ({_placeholders(movie_ids)})",
                movie_ids,
            ):
                out["bookmarks"][int(row["simkl_id"])] = dict(row)
    except sqlite3.Error as exc:
        _log(f"simklSync read failed: {exc}")
    finally:
        conn.close()
    return out


# ------------------------------------------------------------ TMDB logos
def _tmdb_key() -> str:
    key = prism.setting("tmdb.apikey")
    if key:
        return key
    row = prism.info_row("TMDB")
    return (row[1] or "").strip() if row and len(row) > 1 and row[1] else ""


def _pick_logo(logos: list[dict]) -> str:
    lang = xbmc.getLanguage(xbmc.ISO_639_1) or "en"
    for wanted in (lang, "en", None):
        candidates = [l for l in logos if l.get("iso_639_1") == wanted and l.get("file_path")]
        if candidates:
            best = max(candidates, key=lambda l: (l.get("vote_average") or 0, l.get("width") or 0))
            return TMDB_IMG + "w500" + best["file_path"]
    return ""


def _tmdb_logo(session, key: str, kind: str, tmdb_id: int) -> str:
    cache_key = f"logo:{kind}:{tmdb_id}"
    entry = cache.get(cache_key)
    import time

    if entry and time.time() - entry.get("saved", 0) < LOGO_TTL:
        return entry["data"] or ""
    path = "movie" if kind == "movie" else "tv"
    lang = xbmc.getLanguage(xbmc.ISO_639_1) or "en"
    try:
        response = session.get(
            f"https://api.themoviedb.org/3/{path}/{tmdb_id}/images",
            params={"api_key": key, "include_image_language": f"{lang},en,null"},
            timeout=8,
        )
    except Exception as exc:
        _log(f"TMDB logo fetch failed: {exc}")
        return ""
    if response.status_code == 404:
        cache.put(cache_key, "")
        return ""
    if response.status_code != 200:
        return ""
    try:
        logo = _pick_logo(response.json().get("logos") or [])
    except ValueError:
        return ""
    cache.put(cache_key, logo)
    return logo


def _fetch_logos(missing: list[tuple[str, int]]) -> dict[tuple[str, int], str]:
    key = _tmdb_key()
    if not key or not missing:
        return {}
    import requests

    session = requests.Session()
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = pool.map(lambda m: (m, _tmdb_logo(session, key, m[0], m[1])), missing)
        return {m: logo for m, logo in results if logo}


# ----------------------------------------------------------------- public
def _display_key(kind: str) -> str:
    return {"movie": "movie", "anime": "anime"}.get(kind, "show")


def lookup(items: list[dict], kind_of) -> dict[int, dict]:
    """simkl_id -> {"art": {...}, "info": {...}, "watch": {...}} for the given list rows."""
    addon = xbmcaddon.Addon()
    ids, movie_ids, show_ids = [], [], []
    for item in items:
        sid = _int((item.get("ids") or {}).get("simkl_id"))
        kind = kind_of(item)
        if not sid or not kind:
            continue
        ids.append(sid)
        (movie_ids if kind == "movie" else show_ids).append(sid)
    if not ids:
        return {}

    display = _display_meta(ids) if addon.getSettingBool("enrich.prism_art") else {}
    sync = _sync_state(movie_ids, show_ids) if addon.getSettingBool("enrich.watched") else {}

    result: dict[int, dict] = {}
    missing_logo: list[tuple[str, int]] = []
    missing_owner: dict[tuple[str, int], int] = {}
    for item in items:
        sid = _int((item.get("ids") or {}).get("simkl_id"))
        kind = kind_of(item)
        if not sid or not kind:
            continue
        meta = display.get((_display_key(kind), sid))
        if meta is None:
            # Anime can live under "show" in older Prism caches and vice versa.
            meta = display.get(("show", sid)) or display.get(("anime", sid)) if kind != "movie" else None
        meta = meta or {"art": {}, "info": {}}
        art = {k: v for k, v in (meta.get("art") or {}).items() if isinstance(v, str) and v}
        watch: dict = {}
        if sync:
            if kind == "movie":
                watch.update(sync["movies"].get(sid) or {})
                if sid in sync["bookmarks"]:
                    watch["bookmark"] = sync["bookmarks"][sid]
            else:
                watch.update(sync["shows"].get(sid) or {})
        result[sid] = {"art": art, "info": meta.get("info") or {}, "watch": watch}

        tmdb = _int((item.get("ids") or {}).get("tmdb"))
        if not art.get("clearlogo") and tmdb and addon.getSettingBool("enrich.tmdb_logos"):
            key = ("movie" if kind == "movie" else "tv", tmdb)
            missing_logo.append(key)
            missing_owner[key] = sid

    for key, logo in _fetch_logos(list(dict.fromkeys(missing_logo))).items():
        result[missing_owner[key]]["art"]["clearlogo"] = logo
    return result


def apply(li, extra: dict | None, is_movie: bool, info: dict) -> None:
    """Add art, rating properties and watched indicators to a ListItem.

    *info* is the dict later passed to the info tag; playcount is written into it."""
    if not extra:
        return
    art = dict(extra.get("art") or {})
    if art:
        current = {}
        for key in ("poster", "thumb", "icon", "fanart", "landscape"):
            current[key] = li.getArt(key) if hasattr(li, "getArt") else ""
        # Prism's art wins (it is what Prism's own lists show); keep ours where Prism has none.
        merged = {k: v for k, v in current.items() if v}
        merged.update(art)
        if "thumb" not in art and art.get("poster"):
            merged["thumb"] = art["poster"]
        li.setArt(merged)

    prism_info = extra.get("info") or {}
    for path, name in RATING_PROPERTIES:
        value = prism_info
        for key in path:
            value = value.get(key, {}) if isinstance(value, dict) else {}
        if value not in ({}, None, ""):
            li.setProperty(name, str(value))

    watch = extra.get("watch") or {}
    if not watch:
        return
    if watch.get("user_rating"):
        li.setProperty("userrating", str(watch["user_rating"]))
    if is_movie:
        if _int(watch.get("watched")):
            info["playcount"] = 1
            return
        bookmark = watch.get("bookmark") or {}
        percent = _float(bookmark.get("percent_played"))
        resume = _int(bookmark.get("resume_time"))
        if 0 < percent < 100 or resume:
            info["playcount"] = 0
            if percent:
                li.setProperty("percentplayed", str(percent))
                li.setProperty("WatchedProgress", str(int(round(percent))))
            if resume:
                li.setProperty("resumetime", str(resume))
                duration = _int(info.get("duration"))
                if duration:
                    li.setProperty("totaltime", str(duration))
                    if not percent:
                        li.setProperty("WatchedProgress", str(max(1, min(99, int(resume * 100 / duration)))))
        return

    total = _int(watch.get("episode_count"))
    watched = _int(watch.get("watched_episodes"))
    if total:
        li.setProperty("TotalEpisodes", str(total))
        unwatched = watch.get("unwatched_episodes")
        unwatched = _int(unwatched) if unwatched is not None else max(total - watched, 0)
        li.setProperty("WatchedEpisodes", str(watched))
        li.setProperty("UnWatchedEpisodes", str(unwatched))
        if watched and unwatched <= 0:
            info["playcount"] = 1
        elif watched:
            info["playcount"] = 0
            li.setProperty("WatchedProgress", str(max(1, int(watched * 100 / total))))
    if _int(watch.get("season_count")):
        li.setProperty("TotalSeasons", str(watch["season_count"]))


def _int(value) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return 0


def _float(value) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0
