"""Read-only detection of Prism's windows. Nothing here touches Prism's code or settings.

Prism's dialogs are Python WindowXMLDialogs, so Kodi gives them IDs in the add-on
window range. Every Prism window sets a ``skin.dir`` property pointing inside
plugin.video.prism (or its userdata theme folder). Only the source select window
sets ``instant_close``, which makes it easy to tell apart from the persistent
background and the resolver window.
"""
import xbmc
import xbmcgui

ADDON_WINDOW_START = 13000
ADDON_WINDOW_END = 13100  # exclusive
PRISM_ID = "plugin.video.prism"


def _prop(window_id, name):
    return xbmc.getInfoLabel(f"Window({window_id}).Property({name})")


def is_prism_window(window_id):
    return PRISM_ID in _prop(window_id, "skin.dir").lower()


def is_source_select(window_id):
    return is_prism_window(window_id) and _prop(window_id, "instant_close") != ""


class SourceSelectTracker:
    """Finds the source select window, caching its ID between polls."""

    def __init__(self, rescan_every=3):
        self._cached = None
        self._rescan_every = rescan_every
        self._ticks = 0

    def find(self):
        if self._cached is not None and is_source_select(self._cached):
            return self._cached
        self._cached = None

        top = xbmcgui.getCurrentWindowDialogId()
        if ADDON_WINDOW_START <= top < ADDON_WINDOW_END and is_source_select(top):
            self._cached = top
            return top

        # Fallback scan, throttled, in case Kodi doesn't report the Python dialog as topmost modal.
        self._ticks += 1
        if self._ticks < self._rescan_every:
            return None
        self._ticks = 0
        for window_id in range(ADDON_WINDOW_START, ADDON_WINDOW_END):
            if is_source_select(window_id):
                self._cached = window_id
                return window_id
        return None


def is_topmost(window_id):
    if xbmcgui.getCurrentWindowDialogId() == window_id:
        return True
    return xbmc.getCondVisibility(f"Window.IsTopmost({window_id})")


def is_idle_on_list(window_id):
    """True when the list itself is showing, not mid-resolve or closing."""
    return (
        is_topmost(window_id)
        and _prop(window_id, "resolving") != "true"
        and _prop(window_id, "instant_close") != "true"
    )


def any_prism_window_open():
    return any(is_prism_window(w) for w in range(ADDON_WINDOW_START, ADDON_WINDOW_END))
