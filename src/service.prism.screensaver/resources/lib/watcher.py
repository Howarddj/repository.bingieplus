"""Service loop: spot Prism's source select screen and stop Kodi falling back to Dim there.

Kodi's idle timer keeps running while the source select dialog is open, but when it
expires Kodi starts Dim instead of the user's screensaver because a modal dialog is
up. On a screen that's already nearly black, Dim is barely visible. This service acts
a few seconds before Kodi would, while nothing is dimmed yet.
"""
import json
import time

import xbmc
import xbmcaddon

from resources.lib import prism_windows
from resources.lib.overlay import BlankOverlay

ADDON = xbmcaddon.Addon()
ADDON_ID = ADDON.getAddonInfo("id")
ADDON_PATH = ADDON.getAddonInfo("path")

MODE_CLOSE_AND_SCREENSAVER = 0
MODE_BLANK_KEEP_LIST = 1
MODE_OFF = 2

POLL_SECONDS = 1
LEAD_SECONDS = 4          # act this long before Kodi's own timeout
CLOSE_WAIT_SECONDS = 10   # how long to wait for Prism to finish closing its windows
CLOCK_MOVE_SECONDS = 60


def log(msg, level=xbmc.LOGDEBUG):
    if level == xbmc.LOGDEBUG and ADDON.getSettingBool("debug"):
        level = xbmc.LOGINFO
    xbmc.log(f"[{ADDON_ID}] {msg}", level)


def kodi_setting(name):
    request = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "Settings.GetSettingValue",
        "params": {"setting": name},
    }
    try:
        return json.loads(xbmc.executeJSONRPC(json.dumps(request)))["result"]["value"]
    except (KeyError, TypeError, ValueError):
        return None


def screensaver_config():
    """(screensaver add-on id or '', timeout in seconds or None)."""
    mode = kodi_setting("screensaver.mode") or ""
    minutes = kodi_setting("screensaver.time")
    try:
        seconds = int(minutes) * 60
    except (TypeError, ValueError):
        seconds = None
    return mode, seconds


class Watcher(xbmc.Monitor):
    def __init__(self):
        super().__init__()
        self.tracker = prism_windows.SourceSelectTracker()
        self.overlay = None
        self.handled_this_idle = False
        self.screensaver_mode = ""
        self.timeout = None
        self.window_id = None

    # --- Kodi callbacks -------------------------------------------------

    def onScreensaverDeactivated(self):
        # Kodi swallows the wake-up key press itself, so close the overlay here too.
        # That way one press brings the source list back.
        self.close_overlay()

    def onSettingsChanged(self):
        self.timeout = None  # re-read on next poll

    # --- main loop ------------------------------------------------------

    def run(self):
        log("started", xbmc.LOGINFO)
        while not self.abortRequested():
            try:
                self.tick()
            except Exception as exc:  # never let the service die
                log(f"tick failed: {exc!r}", xbmc.LOGERROR)
            if self.waitForAbort(POLL_SECONDS):
                break
        self.close_overlay()
        log("stopped", xbmc.LOGINFO)

    def tick(self):
        mode = ADDON.getSettingInt("mode")
        if mode == MODE_OFF:
            return

        window_id = self.tracker.find()
        if window_id is None:
            if self.window_id is not None:
                log("source select closed")
            self.window_id = None
            self.handled_this_idle = False
            return

        if window_id != self.window_id:
            self.window_id = window_id
            self.handled_this_idle = False
            self.screensaver_mode, self.timeout = screensaver_config()
            log(
                f"source select open (window {window_id}); "
                f"screensaver={self.screensaver_mode or 'none'} timeout={self.timeout}s"
            )
        elif self.timeout is None:
            self.screensaver_mode, self.timeout = screensaver_config()

        idle = xbmc.getGlobalIdleTime()
        if idle < POLL_SECONDS * 2:
            self.handled_this_idle = False  # user is active again

        if self.handled_this_idle:
            return
        if not self.screensaver_mode or not self.timeout:
            return  # the user has no screensaver set, so leave it alone
        if not prism_windows.is_idle_on_list(window_id):
            return
        if xbmc.getCondVisibility("System.ScreenSaverActive"):
            return  # too late, Kodi got there first; nothing safe to do
        if idle < max(self.timeout - LEAD_SECONDS, 5):
            return

        self.handled_this_idle = True
        if mode == MODE_CLOSE_AND_SCREENSAVER:
            self.close_list_and_start_screensaver(window_id)
        elif mode == MODE_BLANK_KEEP_LIST:
            self.show_overlay(window_id)

    # --- actions --------------------------------------------------------

    def close_list_and_start_screensaver(self, window_id):
        log("idle on source select: closing it and starting the screensaver", xbmc.LOGINFO)
        # Send Back to the source list so Prism closes it through its own cancel path.
        xbmc.executebuiltin("Action(Back)")

        deadline = time.monotonic() + CLOSE_WAIT_SECONDS
        while time.monotonic() < deadline:
            if self.waitForAbort(0.25):
                return
            if not prism_windows.any_prism_window_open():
                break
        else:
            log("Prism windows still open after Back; not starting screensaver", xbmc.LOGWARNING)
            return

        if self.waitForAbort(0.5):
            return
        if not xbmc.getCondVisibility("System.ScreenSaverActive"):
            xbmc.executebuiltin("ActivateScreensaver")

    def show_overlay(self, window_id):
        log("idle on source select: blanking the screen", xbmc.LOGINFO)
        self.overlay = BlankOverlay(
            "prism-screensaver-overlay.xml",
            ADDON_PATH,
            "Default",
            "1080i",
            show_clock=ADDON.getSettingBool("show_clock"),
        )
        self.overlay.show()

        last_move = time.monotonic()
        while self.overlay is not None and not self.overlay.closed:
            if self.waitForAbort(0.5):
                break
            # If Prism closes the list underneath us, don't leave a black screen behind.
            if not prism_windows.is_source_select(window_id):
                log("source select went away under the overlay")
                break
            if time.monotonic() - last_move >= CLOCK_MOVE_SECONDS:
                self.overlay.move_clock()
                last_move = time.monotonic()
        self.close_overlay()

    def close_overlay(self):
        overlay, self.overlay = self.overlay, None
        if overlay is not None:
            overlay.dismiss()
            del overlay


def run():
    Watcher().run()
