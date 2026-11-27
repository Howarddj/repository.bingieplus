# Module: default
# Author: jurialmunkey,matke
# License: GPL v.3 https://www.gnu.org/copyleft/gpl.html
""" Simkl API client (https://api.simkl.org) used as an alternative to Trakt """
from bingie.ftools import cached_property
from tmdbbingiehelper.lib.addon.plugin import get_localized, get_setting, ADDON
from tmdbbingiehelper.lib.addon.logger import kodi_log
from tmdbbingiehelper.lib.api.api_keys.simkl import CLIENT_ID, USER_TOKEN
from tmdbbingiehelper.lib.api.simkl.authenticator import SimklAuthenticator


API_URL = 'https://api.simkl.com'
OAUTH_DEVICE_URL = 'https://api.simkl.com/oauth2/device'
OAUTH_TOKEN_URL = 'https://api.simkl.com/oauth2/token'
OAUTH_REVOKE_URL = 'https://api.simkl.com/oauth2/revoke'
OAUTH_SCOPE = 'media:read media:write'
DEVICE_GRANT_TYPE = 'urn:ietf:params:oauth:grant-type:device_code'
APP_NAME = 'tmdbbingiehelper'
REQUEST_TIMEOUT = 20


class SimklAPI:

    req_api_name = 'SimklAPI'
    user_token = USER_TOKEN
    last_error = ''

    def __init__(self, client_id=None, user_token=None, login_if_required=False, force=False):
        self._client_id = client_id
        SimklAPI.user_token = user_token or self.user_token
        self.login_if_required = login_if_required
        self.login() if force else self.authorize()

    """
    Client / app identification
    """
    @cached_property
    def client_id(self):
        return (self._client_id or get_setting('simkl_client_id', 'str') or CLIENT_ID or '').strip()

    @cached_property
    def app_version(self):
        try:
            return ADDON.getAddonInfo('version')
        except Exception:
            return '1.0'

    @property
    def params_base(self):
        """ Simkl requires client_id, app-name and app-version on every request """
        return {
            'client_id': self.client_id,
            'app-name': APP_NAME,
            'app-version': self.app_version,
        }

    @property
    def headers_base(self):
        return {
            'Content-Type': 'application/json',
            'User-Agent': f'{APP_NAME}/{self.app_version}',
            'simkl-api-key': self.client_id,
        }

    def get_headers(self, access_token=None):
        headers = {}
        headers.update(self.headers_base)
        headers.update({'Authorization': f'Bearer {access_token}'} if access_token else {})
        return headers

    @property
    def headers(self):
        return self.get_headers(self.access_token)

    """
    Requests
    """
    @cached_property
    def session(self):
        import requests
        return requests.Session()

    def get_request_url(self, *args):
        path = '/'.join([f'{i}'.strip('/') for i in args if i not in (None, '')])
        if path.startswith('http'):
            return path
        return f'{API_URL}/{path}'

    def get_api_request(self, *args, params=None, postdata=None, formdata=None, method=None, headers=None, authorized=True, retry_refresh=True):
        """ Make a request to Simkl. Returns requests.Response or None on connection failure """
        if not self.client_id:
            kodi_log(f'{self.req_api_name} no client_id set!', 1)
            self.last_error = 'No client ID'
            return
        import requests
        method = method or ('post' if postdata is not None or formdata is not None else 'get')
        request_url = self.get_request_url(*args)
        request_params = {}
        request_params.update(self.params_base)
        request_params.update(params or {})
        request_headers = dict(headers or (self.headers if authorized else self.get_headers()))
        if formdata is not None:
            request_headers.pop('Content-Type', None)  # requests sets application/x-www-form-urlencoded
        try:
            response = self.session.request(
                method.upper(), request_url,
                params=request_params,
                json=postdata if formdata is None else None,
                data=formdata,
                headers=request_headers,
                timeout=REQUEST_TIMEOUT)
        except requests.exceptions.RequestException as exc:
            kodi_log(f'{self.req_api_name} request failed: {request_url}\n{exc}', 1)
            self.last_error = f'{exc.__class__.__name__}: {exc}'[:300]
            return
        self.last_error = '' if response.status_code < 400 else self.get_error_text(response)
        if response.status_code == 401 and authorized and headers is None and retry_refresh and self.authenticator.access_token:
            kodi_log(f'{self.req_api_name} 401 Unauthorized: trying token refresh', 1)
            if self.authenticator.simkl_stored_access_token.refresh(forced=True):
                self.refresh_authenticator()
                return self.get_api_request(
                    *args, params=params, postdata=postdata, formdata=formdata, method=method,
                    headers=headers, authorized=authorized, retry_refresh=False)
        if response.status_code == 401 and authorized and self.authenticator.access_token:
            kodi_log(f'{self.req_api_name} 401 Unauthorized: token rejected. Re-authenticate Simkl.', 1)
            from bingie.window import get_property
            get_property('SimklIsAuth', clear_property=True)
        elif response.status_code >= 400 and not (request_url == OAUTH_TOKEN_URL and 'authorization_pending' in response.text):
            kodi_log(f'{self.req_api_name} HTTP {response.status_code}: {request_url}\n{response.text[:500]}', 1)
        return response

    @staticmethod
    def get_error_text(response):
        detail = ''
        try:
            data = response.json()
            if isinstance(data, dict):
                detail = data.get('error_description') or data.get('message') or data.get('error') or ''
        except ValueError:
            detail = (response.text or '')[:200]
        return f'HTTP {response.status_code} {detail}'.strip()

    @staticmethod
    def get_json(response):
        if response is None:
            return
        try:
            return response.json()
        except ValueError:
            return

    def get_response(self, *args, **kwargs):
        return self.get_api_request(*args, **kwargs)

    def get_response_json(self, *args, **kwargs):
        response = self.get_api_request(*args, **kwargs)
        if response is None or response.status_code not in (200, 201):
            return
        return self.get_json(response)

    def post_response(self, *args, postdata=None, response_method='post', **kwargs):
        return self.get_api_request(*args, postdata=postdata or {}, method=response_method, **kwargs)

    def delete_response(self, *args, **kwargs):
        return self.get_api_request(*args, method='delete', **kwargs)

    """
    Authentication (PIN / device flow)
    """
    @cached_property
    def authenticator(self):
        return SimklAuthenticator(self)

    def refresh_authenticator(self):
        self.authenticator = SimklAuthenticator(self)

    @property
    def access_token(self):
        return self.authenticator.access_token

    @cached_property
    def dialog_noapikey_header(self):
        return f'{get_localized(32007)} {self.req_api_name} {get_localized(32011)}'

    @cached_property
    def dialog_noapikey_text(self):
        return get_localized(32613)

    def get_device_code(self):
        """ POST /oauth2/device -> {device_code, user_code, verification_uri, verification_uri_complete, expires_in, interval} """
        response = self.get_api_request(
            OAUTH_DEVICE_URL, authorized=False,
            formdata={'client_id': self.client_id, 'scope': OAUTH_SCOPE})
        data = self.get_json(response) if response is not None else None
        kodi_log(f'{self.req_api_name} device code request: HTTP {getattr(response, "status_code", None)} '
                 f'{ {k: v for k, v in (data or {}).items() if k != "device_code"} if isinstance(data, dict) else data}', 1)
        if not isinstance(data, dict) or response.status_code not in (200, 201) or not data.get('user_code') or not data.get('device_code'):
            if response is not None and not self.last_error:
                self.last_error = self.get_error_text(response)
            return
        return data

    @staticmethod
    def get_token_from_response(data):
        from tmdbbingiehelper.lib.addon.tmdate import get_datetime_now
        return {
            'access_token': data['access_token'],
            'refresh_token': data.get('refresh_token'),
            'token_type': data.get('token_type') or 'bearer',
            'expires_in': data.get('expires_in') or 604800,
            'scope': data.get('scope') or '',
            'created_at': int(get_datetime_now().timestamp()),
        }

    def get_authorisation_token(self, device_code):
        """
        POST /oauth2/token (device_code grant)
        Returns (token_dict, None) on success or (None, error_code) while pending / on failure
        """
        response = self.get_api_request(
            OAUTH_TOKEN_URL, authorized=False,
            formdata={'grant_type': DEVICE_GRANT_TYPE, 'client_id': self.client_id, 'device_code': device_code})
        if response is None:
            return None, 'connection_error'
        data = self.get_json(response) or {}
        if response.status_code == 200 and data.get('access_token'):
            token = self.get_token_from_response(data)
            if 'media:write' not in token['scope'].split():
                kodi_log(f'{self.req_api_name} token granted without media:write scope ({token["scope"]}) - sync/scrobble will fail', 1)
            return token, None
        error = data.get('error') or f'http_{response.status_code}'
        kodi_log(f'{self.req_api_name} device token poll: {error}', 1)
        return None, error

    def set_authorisation_token(self, refresh_token):
        """ POST /oauth2/token (refresh_token grant). Refresh tokens are non-rotating. """
        response = self.get_api_request(
            OAUTH_TOKEN_URL, authorized=False,
            formdata={'grant_type': 'refresh_token', 'client_id': self.client_id, 'refresh_token': refresh_token})
        data = self.get_json(response) if response is not None else None
        if response is None or response.status_code != 200 or not isinstance(data, dict) or not data.get('access_token'):
            kodi_log(f'{self.req_api_name} token refresh failed: {self.last_error or getattr(response, "status_code", None)}', 1)
            return
        token = self.get_token_from_response(data)
        token['refresh_token'] = token.get('refresh_token') or refresh_token
        return token

    def del_authorisation_token(self, token):
        """ POST /oauth2/revoke -- revokes the whole grant (always returns 200) """
        return self.get_api_request(
            OAUTH_REVOKE_URL, authorized=False,
            formdata={'client_id': self.client_id, 'token': token})

    def confirm_authorization(self, access_token=None):
        """ Check token against an authorised endpoint """
        response = self.get_api_request('users/settings', headers=self.get_headers(access_token or self.access_token))
        try:
            return response.status_code == 200
        except AttributeError:
            return False

    @property
    def is_authorized(self):
        return self.authorize(forced=True)

    def authorize(self, forced=False):
        return self.authenticator.authorize(forced or self.login_if_required)

    def logout(self):
        self.refresh_authenticator()
        self.authenticator.logout()

    def login(self):
        self.refresh_authenticator()
        self.authenticator.login()

    """
    Sync data
    """
    @cached_property
    def simkl_syncdata(self):
        return self.get_simkl_syncdata()

    def get_simkl_syncdata(self):
        if not self.is_authorized:
            return
        from tmdbbingiehelper.lib.api.simkl.sync import SimklSyncData
        return SimklSyncData(self)

    """
    Helpers for building sync / scrobble payloads
    """
    @staticmethod
    def get_media_key(tmdb_type):
        return 'movies' if tmdb_type == 'movie' else 'shows'

    @staticmethod
    def get_ids(tmdb_id):
        try:
            return {'tmdb': int(tmdb_id)}
        except (TypeError, ValueError):
            return {'tmdb': f'{tmdb_id}'}

    def get_sync_item(self, tmdb_type, tmdb_id, season=None, episode=None, **kwargs):
        item = {'ids': self.get_ids(tmdb_id)}
        item.update(kwargs)
        if tmdb_type == 'movie' or season is None:
            return item
        season_item = {'number': int(season)}
        if episode is not None:
            season_item['episodes'] = [{'number': int(episode)}]
        item['seasons'] = [season_item]
        return item

    def get_sync_postdata(self, tmdb_type, tmdb_id, season=None, episode=None, **kwargs):
        return {self.get_media_key(tmdb_type): [self.get_sync_item(tmdb_type, tmdb_id, season, episode, **kwargs)]}
