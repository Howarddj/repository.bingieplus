# Module: default
# Author: jurialmunkey,matke
# License: GPL v.3 https://www.gnu.org/copyleft/gpl.html
""" Simkl equivalent of the Trakt sync context menu """
from xbmcgui import Dialog
from bingie.ftools import cached_property
from tmdbbingiehelper.lib.addon.plugin import get_localized, executebuiltin, ADDONPATH
from tmdbbingiehelper.lib.addon.dialog import BusyDialog


LIST_STATUSES = (
    # (simkl status, localized string id, allowed for movies)
    ('plantowatch', 32616, True),
    ('watching', 32617, False),
    ('hold', 32618, False),
    ('dropped', 32619, False),
    ('completed', 32620, True),
)


class SimklMenuItem:
    def __init__(self, name, func):
        self.name = name
        self.func = func

    def sync(self):
        return self.func()


class SimklMenu:

    def __init__(self, tmdb_type, tmdb_id, season=None, episode=None):
        self.tmdb_type = 'movie' if tmdb_type == 'movie' else 'tv'
        self.tmdb_id = tmdb_id
        self.season = int(season) if season not in (None, '', 'None') else None
        self.episode = int(episode) if episode not in (None, '', 'None') and self.season is not None else None

    @cached_property
    def simkl_api(self):
        from tmdbbingiehelper.lib.api.simkl.api import SimklAPI
        return SimklAPI(login_if_required=True)

    @cached_property
    def syncdata(self):
        return self.simkl_api.simkl_syncdata

    @property
    def is_movie(self):
        return self.tmdb_type == 'movie'

    @property
    def is_toplevel(self):
        """ Movie or whole show (list status / ratings only apply at this level) """
        return self.is_movie or self.season is None

    @cached_property
    def status(self):
        if not self.syncdata:
            return
        return self.syncdata.get_status(self.tmdb_type, self.tmdb_id)

    @cached_property
    def rating(self):
        if not self.syncdata:
            return
        return self.syncdata.get_rating(self.tmdb_type, self.tmdb_id)

    @cached_property
    def is_watched(self):
        if not self.syncdata:
            return
        if self.is_movie:
            return bool(self.syncdata.get_movie_playcount(self.tmdb_id))
        if self.episode is not None:
            return bool(self.syncdata.get_episode_playcount(self.tmdb_id, self.season, self.episode))
        return None  # Shows and seasons offer both choices

    @cached_property
    def playback_id(self):
        if not self.syncdata:
            return
        if self.is_movie:
            return self.syncdata.get_movie_playprogress_id(self.tmdb_id)
        if self.episode is not None:
            return self.syncdata.get_episode_playprogress_id(self.tmdb_id, self.season, self.episode)

    def postdata(self, **kwargs):
        return self.simkl_api.get_sync_postdata(self.tmdb_type, self.tmdb_id, self.season, self.episode, **kwargs)

    def toplevel_postdata(self, **kwargs):
        return self.simkl_api.get_sync_postdata(self.tmdb_type, self.tmdb_id, **kwargs)

    """
    Actions
    """
    def do_post(self, header, path, postdata):
        with BusyDialog():
            response = self.simkl_api.post_response(path, postdata=postdata)
        return self.on_response(header, response)

    def do_watched(self):
        return self.do_post(get_localized(16103), 'sync/history', self.postdata())

    def do_unwatched(self):
        return self.do_post(get_localized(16104), 'sync/history/remove', self.postdata())

    def do_list(self, status, name):
        return self.do_post(name, 'sync/add-to-list', self.toplevel_postdata(to=status))

    def do_remove_from_list(self):
        return self.do_post(get_localized(32621), 'sync/history/remove', self.toplevel_postdata())

    def do_rate(self):
        choices = [f'{i}' for i in range(10, 0, -1)]
        preselect = choices.index(f'{self.rating}') if f'{self.rating}' in choices else -1
        x = Dialog().select(get_localized(32622), choices, preselect=preselect)
        if x == -1:
            return
        return self.do_post(get_localized(32622), 'sync/ratings', self.toplevel_postdata(rating=int(choices[x])))

    def do_unrate(self):
        return self.do_post(get_localized(32623), 'sync/ratings/remove', self.toplevel_postdata())

    def do_remove_playback(self):
        with BusyDialog():
            response = self.simkl_api.delete_response('sync/playback', self.playback_id)
        return self.on_response(get_localized(32624), response)

    def on_response(self, header, response):
        success = response is not None and response.status_code in (200, 201, 204)
        if success:
            from tmdbbingiehelper.lib.api.simkl.sync import SimklSyncData
            SimklSyncData.reset_lastactivities()
            Dialog().notification(header, get_localized(32625), icon=f'{ADDONPATH}/icon.png')
            self.refresh_containers()
            return True
        code = f'HTTP {response.status_code}' if response is not None else ''
        Dialog().ok(header, f'{get_localized(32626)}\n{code}')
        return False

    @staticmethod
    def refresh_containers():
        from bingie.window import get_property
        from tmdbbingiehelper.lib.addon.tmdate import set_timestamp
        executebuiltin('Container.Refresh')
        get_property('Widgets.Reload', set_property=f'{set_timestamp(0, True)}')

    """
    Menu
    """
    @cached_property
    def items(self):
        return self.get_items()

    def get_items(self):
        items = {}

        if self.is_watched is not True:
            items['watched'] = SimklMenuItem(get_localized(16103), self.do_watched)
        if self.is_watched is not False:
            items['unwatched'] = SimklMenuItem(get_localized(16104), self.do_unwatched)

        if self.is_toplevel:
            for status, localized, allow_movie in LIST_STATUSES:
                if status == self.status:
                    continue
                if self.is_movie and not allow_movie:
                    continue
                name = get_localized(localized)
                items[status] = SimklMenuItem(name, lambda s=status, n=name: self.do_list(s, n))
            if self.status:
                items['remove'] = SimklMenuItem(get_localized(32621), self.do_remove_from_list)
            items['rating'] = SimklMenuItem(get_localized(32622), self.do_rate)
            if self.rating:
                items['unrate'] = SimklMenuItem(get_localized(32623), self.do_unrate)

        if self.playback_id:
            items['progress'] = SimklMenuItem(get_localized(32624), self.do_remove_playback)

        return items

    # Map Trakt sync_type names (used by skins calling sync_trakt directly) to Simkl actions
    sync_type_aliases = {
        'watchlist': 'plantowatch',
        'dropped': 'dropped',
        'reset': 'unrate',
        'like': 'rating',
        'dislike': 'rating',
    }

    def select(self, sync_type=None):
        if not self.simkl_api.is_authorized:
            self.simkl_api.authenticator.ask_to_login()
            return
        with BusyDialog():
            items = self.items
        if sync_type:
            item = items.get(sync_type) or items.get(self.sync_type_aliases.get(sync_type, ''))
            if item:
                item.sync()
            return
        if not items:
            return
        choices = list(items.values())
        x = Dialog().contextmenu([i.name for i in choices])
        if x == -1:
            return
        choices[x].sync()


def sync_simkl_item(tmdb_type, tmdb_id, season=None, episode=None, sync_type=None):
    SimklMenu(tmdb_type, tmdb_id, season, episode).select(sync_type)
