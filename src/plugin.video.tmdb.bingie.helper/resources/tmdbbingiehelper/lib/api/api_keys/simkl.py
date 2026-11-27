from tmdbbingiehelper.lib.addon.permissions import __access__
from tmdbbingiehelper.lib.api.api_keys.tokenhandler import TokenHandler

# Simkl requires a registered app: https://simkl.com/settings/developer/
# Use redirect URI "urn:ietf:wg:oauth:2.0:oob" when registering.
# A client ID can be hard-coded below or entered by the user in
# Settings > Accounts > Simkl API (the setting takes priority).

if __access__.has_access('internal'):
    CLIENT_ID = 'c46db9813408b4e9bafedd23184b837536571bcf20da017d734e30e780e0aa32'
    USER_TOKEN = TokenHandler('simkl_token', store_as='setting')

elif __access__.has_access('simkl'):
    CLIENT_ID = ''
    USER_TOKEN = TokenHandler('simkl_token', store_as='setting')

else:
    CLIENT_ID = ''
    USER_TOKEN = TokenHandler()
