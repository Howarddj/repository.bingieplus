# Module: default
# Author: jurialmunkey,matke
# License: GPL v.3 https://www.gnu.org/copyleft/gpl.html
""" Stored Simkl access token (AUTH V2: 7 day access token + 180 day non-rotating refresh token) """
import time
from xbmcgui import Dialog
from timeit import default_timer as timer
from bingie.window import get_property
from bingie.ftools import cached_property
from tmdbbingiehelper.lib.files.futils import json_loads as data_loads
from tmdbbingiehelper.lib.files.futils import json_dumps as data_dumps
from tmdbbingiehelper.lib.addon.plugin import get_localized, get_setting, ADDONPATH, KeyGetter
from tmdbbingiehelper.lib.addon.logger import kodi_log, TimerFunc
from tmdbbingiehelper.lib.files.locker import mutexlock

REFRESH_MARGIN = 3600  # Refresh access token an hour before it expires
REFRESH_COOLDOWN = 300  # Wait before retrying a failed refresh


class SimklStoredAccessToken:

    mutex_lockname = 'SimklRefreshingToken'

    def __init__(self, simkl_api):
        self.simkl_api = simkl_api

    @cached_property
    def stored_authorization(self):
        return self.winprop_simklusertoken or self.get_stored_authorization()

    def get_stored_authorization(self):
        try:
            token = data_loads(self.simkl_api.user_token.value) or {}
        except Exception as exc:
            token = {}
            kodi_log(exc, 1)
        return token

    def get_key(self, key):
        return KeyGetter(self.stored_authorization).get_key(key)

    @property
    def access_token(self):
        return self.get_key('access_token')

    @property
    def refresh_token(self):
        return self.get_key('refresh_token')

    @property
    def expires_at(self):
        try:
            return float(self.get_key('created_at')) + float(self.get_key('expires_in'))
        except (TypeError, ValueError):
            return 0  # Legacy token without expiry info

    @property
    def is_expired(self):
        if not self.expires_at:
            return False
        return time.time() > (self.expires_at - REFRESH_MARGIN)

    @property
    def has_valid_token(self):
        return bool(self.access_token) and not self.is_expired

    @property
    def refresh_cooldown_active(self):
        return time.time() < (get_property('SimklRefreshTimeStamp', is_type=float) or 0)

    @mutexlock
    def refresh(self, forced=False):
        """ Refresh the access token. Returns the new authorization or None """
        # Another thread/process may have refreshed while we waited for the lock
        self.stored_authorization = self.winprop_simklusertoken or self.get_stored_authorization()
        if not forced and not self.is_expired:
            return self.stored_authorization
        if not self.refresh_token or self.refresh_cooldown_active:
            return
        authorization = self.simkl_api.set_authorisation_token(self.refresh_token)
        if not authorization:
            get_property('SimklRefreshTimeStamp', set_property=f'{time.time() + REFRESH_COOLDOWN}')
            return
        kodi_log('Simkl authentication token refreshed.', 1)
        get_property('SimklRefreshTimeStamp', clear_property=True)
        self.update_stored_authorization(authorization)
        return authorization

    @property
    def winprop_simklusertoken(self):
        return data_loads(get_property('SimklUserToken')) or {}

    @winprop_simklusertoken.setter
    def winprop_simklusertoken(self, value):
        return get_property('SimklUserToken', f'{value}')

    def update_stored_authorization(self, authorization):
        self.stored_authorization = authorization or {}
        self.simkl_api.user_token.value = self.winprop_simklusertoken = data_dumps(self.stored_authorization) if authorization else ''
        if authorization:
            get_property('SimklIsAuth', set_property='1')

    def delete_stored_authorization(self):
        self.simkl_api.user_token.value = self.winprop_simklusertoken = ''
        self.stored_authorization = {}
        get_property('SimklIsAuth', clear_property=True)
        get_property('SimklUserToken', clear_property=True)
        get_property('SimklActivitiesChecked', clear_property=True)
        get_property('SimklRefreshTimeStamp', clear_property=True)

    def authorization_check(self):
        """ Confirm the stored token still works and set SimklIsAuth window property """
        if not self.access_token:
            return False
        with TimerFunc('Simkl authorization check took', inline=True) as tf:
            if not self.simkl_api.confirm_authorization(self.access_token):
                get_property('SimklIsAuth', clear_property=True)
                kodi_log('Simkl authentication token could not be confirmed.', 1)
                return False
            get_property('SimklIsAuth', set_property='1')
            kodi_log('Simkl authentication token confirmed.', 1)
            if get_setting('startup_notifications'):
                Dialog().notification(
                    'tmdbbingiehelper',
                    f'Simkl authorized in {timer() - tf.timer_a:.3f}s',
                    icon=f'{ADDONPATH}/icon.png')
        return True

    @cached_property
    def authorization(self):
        if not self.access_token:
            return {}
        if self.is_expired:
            return self.refresh() or self.stored_authorization  # Fall back so a 401 surfaces rather than silently logging out
        return self.stored_authorization

    def logout(self):
        head = get_localized(32609)
        text = get_localized(32612) if not self.access_token else get_localized(32611)
        if self.refresh_token or self.access_token:
            self.simkl_api.del_authorisation_token(self.refresh_token or self.access_token)
        self.delete_stored_authorization()
        Dialog().ok(head, text)
