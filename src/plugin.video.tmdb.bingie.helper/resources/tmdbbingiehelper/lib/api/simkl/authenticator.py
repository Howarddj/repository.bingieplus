# Module: default
# Author: jurialmunkey,matke
# License: GPL v.3 https://www.gnu.org/copyleft/gpl.html
""" Simkl AUTH V2 device authentication (POST /oauth2/device) - mirrors TraktAuthenticator """
from xbmcgui import Dialog, DialogProgress
from bingie.parser import boolean
from bingie.window import get_property
from bingie.ftools import cached_property
from tmdbbingiehelper.lib.addon.plugin import get_localized, ADDONPATH, KeyGetter
from tmdbbingiehelper.lib.addon.logger import kodi_log
from tmdbbingiehelper.lib.api.simkl.token import SimklStoredAccessToken
from tmdbbingiehelper.lib.files.locker import mutexlock
from tmdbbingiehelper.lib.addon.qrlogin import QRCodeLoginMixin


class SimklAuthenticator(QRCodeLoginMixin):

    state = None
    error = None
    progress = 0
    interval_default = 5
    expires_in_default = 900
    verification_url_default = 'https://simkl.com/pin'

    def __init__(self, simkl_api):
        self.simkl_api = simkl_api

    def get_key(self, dictionary, key):
        return KeyGetter(dictionary).get_key(key)

    @property
    def attempted_login(self):
        return self.attempted_login_winprop

    @attempted_login.setter
    def attempted_login(self, value):
        self.attempted_login_winprop = get_property('SimklAttemptedLogin', f'{value}')

    @cached_property
    def attempted_login_winprop(self):
        return boolean(get_property('SimklAttemptedLogin'))

    @cached_property
    def simkl_stored_access_token(self):
        return SimklStoredAccessToken(self.simkl_api)

    @cached_property
    def authorization(self):
        return self.simkl_stored_access_token.authorization

    @property
    def access_token(self):
        return self.get_key(self.authorization, 'access_token')

    @property
    def is_authorized(self):
        return bool(self.access_token)

    def authorize(self, forced=False):
        if not self.is_authorized and forced:
            return False
        return self.is_authorized

    @cached_property
    def code(self):
        return self.simkl_api.get_device_code() or {}

    @cached_property
    def user_code(self):
        return self.get_key(self.code, 'user_code')

    @cached_property
    def device_code(self):
        return self.get_key(self.code, 'device_code')

    @cached_property
    def expires_in(self):
        return self.get_key(self.code, 'expires_in') or self.expires_in_default

    @cached_property
    def interval(self):
        return self.get_key(self.code, 'interval') or self.interval_default

    @cached_property
    def verification_url(self):
        return self.get_key(self.code, 'verification_uri') or self.verification_url_default

    @cached_property
    def verification_url_complete(self):
        return self.get_key(self.code, 'verification_uri_complete')

    qrcode_service = 'Simkl'

    @cached_property
    def qrcode_url(self):
        return self.verification_url_complete or self.verification_url

    @cached_property
    def auth_dialog_head(self):
        return get_localized(32607)

    @cached_property
    def auth_dialog_text(self):
        goto = get_localized(32638 if self.qrcode else 32608).format(self.verification_url)
        text = f'{goto}\n{get_localized(32095)}: [B]{self.user_code}[/B]'
        return f'{text}\n{get_localized(32636)}'

    @cached_property
    def auth_dialog(self):
        self.set_login_properties()  # Set before the dialog opens so the skin can read them on load
        auth_dialog = DialogProgress()
        auth_dialog.create(self.auth_dialog_head, self.auth_dialog_text)
        self.qrcode_create()
        return auth_dialog

    @property
    def auth_dialog_route(self):
        auth_dialog_route = {
            'aborted': self.on_aborted,
            'expired': self.on_expired,
            'success': self.on_success,
            'failed': self.on_failed,
        }
        return auth_dialog_route[self.state]

    @property
    def auth_dialog_progress(self):
        return int((self.progress * 100) / self.expires_in)

    def auth_dialog_update(self):
        self.progress += self.interval
        self.auth_dialog.update(self.auth_dialog_progress)

    def auth_dialog_close(self):
        self.qrcode_close()
        self.auth_dialog.close()
        self.auth_dialog_route()

    @cached_property
    def xbmc_monitor(self):
        from xbmc import Monitor
        return Monitor()

    def on_expired(self):
        """Triggered when the device authentication code has expired"""
        kodi_log(u'Simkl authentication expired!', 1)
        Dialog().ok(get_localized(32607), get_localized(32630))

    def on_failed(self):
        """Triggered when Simkl rejects the device code or client (e.g. invalid_client)"""
        kodi_log(f'Simkl authentication failed: {self.error}', 1)
        Dialog().ok(get_localized(32607), f'{get_localized(32637)}\n{self.error}')

    def on_aborted(self):
        """Triggered when device authentication was aborted"""
        kodi_log(u'Simkl authentication aborted!', 1)

    def on_success(self):
        """Triggered when device authentication has been completed"""
        kodi_log(u'Simkl authenticated successfully!', 1)
        self.simkl_stored_access_token.update_stored_authorization(self.authorization)
        Dialog().notification(self.auth_dialog_head, get_localized(32629), icon=f'{ADDONPATH}/icon.png')

    def poller(self):

        while True:

            if self.xbmc_monitor.abortRequested():
                self.state = 'aborted'
                break

            if self.auth_dialog.iscanceled():
                self.state = 'aborted'
                break

            self.auth_dialog_update()

            if self.expires_in <= self.progress:
                self.state = 'expired'
                break

            self.authorization, self.error = self.simkl_api.get_authorisation_token(self.device_code)

            if self.authorization:
                self.state = 'success'
                break

            if self.error == 'slow_down':
                self.interval += 5
            elif self.error == 'expired_token':
                self.state = 'expired'
                break
            elif self.error not in ('authorization_pending', 'connection_error', 'server_error', 'temporarily_unavailable'):
                self.state = 'failed'  # invalid_client, invalid_grant etc. -- stop polling
                break

            self.xbmc_monitor.waitForAbort(self.interval)

        self.auth_dialog_close()

    mutex_lockname = 'SimklAskingForLogin'

    @mutexlock
    def ask_to_login(self):
        # We only ask once per instance to avoid spamming user with login prompts
        if self.attempted_login:
            return

        x = Dialog().yesnocustom(
            self.simkl_api.dialog_noapikey_header,
            self.simkl_api.dialog_noapikey_text,
            nolabel=get_localized(222),
            yeslabel=get_localized(186),
            customlabel=get_localized(13170)
        )
        routes = {
            1: self.login,  # Yes (OK)
            2: lambda: setattr(self, 'attempted_login', True)  # Custom (Never)
        }

        try:
            return routes[x]()
        except KeyError:
            return

    def login(self):
        if not self.simkl_api.client_id:
            Dialog().ok(get_localized(32607), get_localized(32614))
            return
        if not self.user_code or not self.device_code:
            detail = self.simkl_api.last_error or get_localized(32635)
            kodi_log(f'Simkl authentication failed to get a code: {detail}', 1)
            Dialog().ok(get_localized(32607), f'{get_localized(32634)}\n{detail}')
            return
        self.poller()

    def logout(self, confirmation=True):
        if confirmation and not Dialog().yesno(get_localized(32609), get_localized(32610)):
            return
        return SimklStoredAccessToken(self.simkl_api).logout()
