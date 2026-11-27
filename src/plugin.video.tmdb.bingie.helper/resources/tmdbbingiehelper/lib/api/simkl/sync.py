# Module: default
# Author: jurialmunkey,matke
# License: GPL v.3 https://www.gnu.org/copyleft/gpl.html
"""
Simkl library sync used for watched indicators, episode counts and resume points.

Follows Simkl's recommended sync loop:
  1. GET /sync/activities and compare with the saved snapshot
  2. If unchanged, use the cached library
  3. If changed, GET /sync/all-items?date_from=<previous all> and merge
     (or do a full fetch if items were removed / there is no cache)
  4. GET /sync/playback for resume points

Exposes the same getter names as the Trakt SyncData class so TraktPlayData can use either.
"""
import time
from threading import RLock
from bingie.window import get_property
from bingie.ftools import cached_property
from tmdbbingiehelper.lib.addon.logger import kodi_log, TimerFunc
from tmdbbingiehelper.lib.files.futils import get_json_filecache, set_json_filecache

CACHE_NAME = 'SimklSyncLibrary_v1'
CACHE_DAYS = 30
ACTIVITIES_CHECK_INTERVAL = 300  # Seconds between /sync/activities checks
ACTIVITIES_PROPERTY = 'SimklActivitiesChecked'
BUCKETS = ('movies', 'shows', 'anime')
ACTIVITY_GROUPS = ('movies', 'tv_shows', 'anime')
ALL_ITEMS_PARAMS = {'extended': 'full', 'include_all_episodes': 'yes'}


def _str_id(value):
    if value in (None, ''):
        return
    return f'{value}'


def _int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return


class SimklSyncData:

    _lock = RLock()

    def __init__(self, simkl_api):
        self.simkl_api = simkl_api

    """
    Library loading / caching
    """
    @staticmethod
    def reset_lastactivities():
        """ Force the next access to re-check /sync/activities """
        get_property(ACTIVITIES_PROPERTY, clear_property=True)

    @staticmethod
    def is_recently_checked():
        checked = get_property(ACTIVITIES_PROPERTY, is_type=float) or 0
        return (time.time() - checked) < ACTIVITIES_CHECK_INTERVAL

    @staticmethod
    def set_recently_checked():
        get_property(ACTIVITIES_PROPERTY, set_property=f'{time.time()}')

    @staticmethod
    def get_removed_timestamps(activities):
        return tuple((activities.get(i) or {}).get('removed_from_list') for i in ACTIVITY_GROUPS)

    @staticmethod
    def get_playback_timestamps(activities):
        return tuple((activities.get(i) or {}).get('playback') for i in ACTIVITY_GROUPS)

    @staticmethod
    def merge_items(library, response):
        for bucket in BUCKETS:
            items = (response or {}).get(bucket) or []
            if not items:
                continue
            stored = library.setdefault(bucket, {})
            for item in items:
                meta = item.get('movie') or item.get('show') or {}
                simkl_id = _str_id((meta.get('ids') or {}).get('simkl'))
                if not simkl_id:
                    continue
                stored[simkl_id] = item
        return library

    def get_all_items(self, date_from=None):
        params = {}
        params.update(ALL_ITEMS_PARAMS)
        if date_from:
            params['date_from'] = date_from
        response = self.simkl_api.get_api_request('sync/all-items', params=params)
        if response is None or response.status_code != 200:
            return
        return self.simkl_api.get_json(response) or {}

    def get_playback(self):
        response = self.simkl_api.get_api_request('sync/playback')
        if response is None or response.status_code != 200:
            return
        return self.simkl_api.get_json(response) or []

    def get_library(self, forced=False):
        with self._lock:
            cached = get_json_filecache(CACHE_NAME) or {}

            if cached and not forced and self.is_recently_checked():
                return cached

            with TimerFunc('Simkl sync took', inline=True):
                activities = self.simkl_api.get_response_json('sync/activities')
                if not activities:
                    return cached  # Offline or API error -- use what we have

                old_activities = cached.get('activities') or {}

                if cached and not forced and old_activities.get('all') == activities.get('all'):
                    self.set_recently_checked()
                    return cached

                full_refresh = (
                    forced or not cached or not old_activities.get('all')
                    or self.get_removed_timestamps(old_activities) != self.get_removed_timestamps(activities))

                if full_refresh:
                    response = self.get_all_items()
                    if response is None:
                        return cached
                    library = self.merge_items({}, response)
                else:
                    response = self.get_all_items(date_from=old_activities.get('all'))
                    if response is None:
                        return cached
                    library = self.merge_items(cached.get('library') or {}, response)

                playback = cached.get('playback') or []
                if full_refresh or not cached.get('playback_fetched') or self.get_playback_timestamps(old_activities) != self.get_playback_timestamps(activities):
                    playback = self.get_playback()
                    playback = playback if playback is not None else (cached.get('playback') or [])

                data = {
                    'activities': activities,
                    'library': library,
                    'playback': playback,
                    'playback_fetched': True,
                }
                set_json_filecache(data, CACHE_NAME, cache_days=CACHE_DAYS)
                self.set_recently_checked()
                kodi_log(f'Simkl sync updated ({"full" if full_refresh else "incremental"})', 1)
                return data

    @cached_property
    def data(self):
        return self.get_library() or {}

    def sync(self, item_type=None, keys=None, forced=False):
        """ Compatible with Trakt SyncData.sync() -- loads (and refreshes) the library """
        if forced:
            self.data = self.get_library(forced=True) or {}
            self.__dict__.pop('index', None)
            return
        return self.data

    """
    Indexes keyed by TMDb ID
    """
    @cached_property
    def index(self):
        return self.get_index()

    def get_index(self):
        index = {'movie': {}, 'tv': {}, 'playback': {}}
        library = self.data.get('library') or {}

        for item in (library.get('movies') or {}).values():
            tmdb_id = _str_id(((item.get('movie') or {}).get('ids') or {}).get('tmdb'))
            if not tmdb_id:
                continue
            index['movie'][tmdb_id] = {
                'status': item.get('status'),
                'plays': 1 if item.get('status') == 'completed' else 0,
                'rating': item.get('user_rating'),
            }

        # Anime first so that regular TV entries take priority when both map to the same TMDb ID
        for bucket in ('anime', 'shows'):
            for item in (library.get(bucket) or {}).values():
                tmdb_id = _str_id(((item.get('show') or {}).get('ids') or {}).get('tmdb'))
                if not tmdb_id:
                    continue
                seasons = {}
                for season in item.get('seasons') or []:
                    for episode in season.get('episodes') or []:
                        if episode.get('watched') is False:
                            continue
                        tvdb = episode.get('tvdb') if bucket == 'anime' else None
                        snum = _int((tvdb or {}).get('season')) if tvdb else _int(season.get('number'))
                        enum = _int((tvdb or {}).get('episode')) if tvdb else _int(episode.get('number'))
                        if snum is None or enum is None:
                            continue
                        seasons.setdefault(snum, set()).add(enum)
                total = _int(item.get('total_episodes_count')) or 0
                not_aired = _int(item.get('not_aired_episodes_count')) or 0
                index['tv'][tmdb_id] = {
                    'status': item.get('status'),
                    'bucket': bucket,
                    'watched_episodes': _int(item.get('watched_episodes_count')) or 0,
                    'aired_episodes': max(total - not_aired, 0),
                    'seasons': seasons,
                    'rating': item.get('user_rating'),
                }

        for item in self.data.get('playback') or []:
            progress = item.get('progress')
            playback_id = item.get('id')
            if item.get('type') == 'movie':
                tmdb_id = _str_id(((item.get('movie') or {}).get('ids') or {}).get('tmdb'))
                if tmdb_id:
                    index['playback'][('movie', tmdb_id)] = (progress, playback_id)
                continue
            meta = item.get('show') or item.get('anime') or {}
            tmdb_id = _str_id((meta.get('ids') or {}).get('tmdb'))
            episode = item.get('episode') or {}
            if item.get('anime') and episode.get('tvdb_season') is not None:
                snum, enum = _int(episode.get('tvdb_season')), _int(episode.get('tvdb_number'))
            else:
                snum, enum = _int(episode.get('season')), _int(episode.get('number'))
            if tmdb_id and snum is not None and enum is not None:
                index['playback'][('tv', tmdb_id, snum, enum)] = (progress, playback_id)

        return index

    """
    Getters (same names / signatures as Trakt SyncData)
    """
    def get_item(self, tmdb_type, tmdb_id):
        return self.index['movie' if tmdb_type == 'movie' else 'tv'].get(_str_id(tmdb_id))

    def get_status(self, tmdb_type, tmdb_id):
        return (self.get_item(tmdb_type, tmdb_id) or {}).get('status')

    def get_rating(self, tmdb_type, tmdb_id):
        return (self.get_item(tmdb_type, tmdb_id) or {}).get('rating')

    def get_movie_playcount(self, tmdb_id):
        return (self.index['movie'].get(_str_id(tmdb_id)) or {}).get('plays') or 0

    def get_movie_playprogress(self, tmdb_id):
        return (self.index['playback'].get(('movie', _str_id(tmdb_id))) or (None, None))[0]

    def get_movie_playprogress_id(self, tmdb_id):
        return (self.index['playback'].get(('movie', _str_id(tmdb_id))) or (None, None))[1]

    def get_episode_playcount(self, tmdb_id, season, episode):
        show = self.index['tv'].get(_str_id(tmdb_id))
        if not show:
            return 0
        snum, enum = _int(season), _int(episode)
        if enum in show['seasons'].get(snum, ()):
            return 1
        if not show['seasons'] and show.get('status') == 'completed':
            return 1  # Completed show with no per-episode data
        return 0

    def get_episode_playprogress(self, tmdb_id, season, episode):
        key = ('tv', _str_id(tmdb_id), _int(season), _int(episode))
        return (self.index['playback'].get(key) or (None, None))[0]

    def get_episode_playprogress_id(self, tmdb_id, season, episode):
        key = ('tv', _str_id(tmdb_id), _int(season), _int(episode))
        return (self.index['playback'].get(key) or (None, None))[1]

    def get_episode_airedcount(self, tmdb_id, season=None, episode=None):
        show = self.index['tv'].get(_str_id(tmdb_id))
        if not show:
            return
        if season is not None:
            return  # Simkl doesn't report per-season aired counts -- caller falls back to TMDb
        return show['aired_episodes'] or None

    def get_episode_watchedcount(self, tmdb_id, season=None, episode=None):
        show = self.index['tv'].get(_str_id(tmdb_id))
        if not show:
            return
        if season is not None:
            return len(show['seasons'].get(_int(season), ()))
        return show['watched_episodes']
