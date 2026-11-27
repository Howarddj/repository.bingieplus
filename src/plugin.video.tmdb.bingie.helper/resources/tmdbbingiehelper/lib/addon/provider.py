# Module: default
# Author: jurialmunkey,matke
# License: GPL v.3 https://www.gnu.org/copyleft/gpl.html
""" Helpers for choosing between Trakt and Simkl as the sync provider """
from tmdbbingiehelper.lib.addon.plugin import get_setting

PROVIDER_TRAKT = 'trakt'
PROVIDER_SIMKL = 'simkl'


def get_sync_provider():
    """ Returns 'simkl' or 'trakt' depending on the sync_provider setting (defaults to trakt) """
    if get_setting('sync_provider', 'str') == PROVIDER_SIMKL:
        return PROVIDER_SIMKL
    return PROVIDER_TRAKT


def is_simkl():
    return get_sync_provider() == PROVIDER_SIMKL


def is_trakt():
    return get_sync_provider() == PROVIDER_TRAKT
