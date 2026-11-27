# Module: default
# Author: jurialmunkey,matke
# License: GPL v.3 https://www.gnu.org/copyleft/gpl.html
from tmdbbingiehelper.lib.script.method.decorators import is_in_kwargs, get_tmdb_id


@is_in_kwargs({'tmdb_type': ['movie', 'tv']})
@get_tmdb_id
def sync_simkl(tmdb_type=None, tmdb_id=None, season=None, episode=None, sync_type=None, **kwargs):
    """ Open sync simkl menu for item """
    from tmdbbingiehelper.lib.script.sync.simkl import sync_simkl_item
    sync_simkl_item(tmdb_type=tmdb_type, tmdb_id=tmdb_id, season=season, episode=episode, sync_type=sync_type)


def authenticate_simkl(**kwargs):
    from tmdbbingiehelper.lib.api.simkl.api import SimklAPI
    SimklAPI(force=True)


def revoke_simkl(**kwargs):
    from tmdbbingiehelper.lib.api.simkl.api import SimklAPI
    SimklAPI().logout()


def refresh_simkl_sync(**kwargs):
    """ Force a full re-download of the Simkl library """
    from tmdbbingiehelper.lib.addon.plugin import executebuiltin
    from tmdbbingiehelper.lib.addon.dialog import BusyDialog
    from tmdbbingiehelper.lib.addon.tmdate import set_timestamp
    from bingie.window import get_property
    from tmdbbingiehelper.lib.api.simkl.api import SimklAPI
    simkl_api = SimklAPI(login_if_required=True)
    if not simkl_api.simkl_syncdata:
        return
    with BusyDialog():
        simkl_api.simkl_syncdata.sync(forced=True)
    executebuiltin('Container.Refresh')
    get_property('Widgets.Reload', set_property=f'{set_timestamp(0, True)}')


def simkl_authorization_check(**kwargs):
    """ Called on service startup to confirm the stored token and set SimklIsAuth """
    from tmdbbingiehelper.lib.api.simkl.api import SimklAPI
    simkl_api = SimklAPI()
    if not simkl_api.is_authorized:
        return False
    return simkl_api.authenticator.simkl_stored_access_token.authorization_check()
