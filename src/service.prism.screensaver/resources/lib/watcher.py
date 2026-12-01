"""Service loop: let the screensaver work on Prism's source select screen without closing it.

Kodi draws dialogs above normal windows. An add-on screensaver opens as a normal
window, so with Prism's source list (and the persistent background behind it) open,
it ends up underneath them and you never see it. This service makes Prism's dialogs
invisible while the screensaver runs, and puts the list back when you wake it. The
list itself never closes.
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

MODE_SCREENSAVER_OVER_LIST = 0
MODE_BLANK_KEEP_LIST = 1
MODE_OFF = 2

# Kodi draws these over everything already, so they work on the list as-is.
OVERLAY_SCREENSAVERS = {"screensaver.xbmc.builtin.dim", "screensaver.xbmc.builtin.black"}

POLL_SECONDS = 1
LEAD_SECONDS = 4             # act this long before Kodi's own timeout
START_GRACE_SECONDS = 5      # how long to wait for the screensaver to report it started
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
        self.hidden_id = None        # source list we made invisible
        self.hidden_at = None

    # --- Kodi callbacks -------------------------------------------------

    def onScreensaverActivated(self):
        # Kodi got there before our early trigger: hide the dialogs now so the
        # screensaver underneath them becomes visible.
        if ADDON.getSettingInt("mode") != MODE_SCREENSAVER_OVER_LIST or self.hidden_id is not None:
            return
        window_id = self.tracker.find()
        if window_id is None or prism_windows.is_resolving(window_id):
            return
        mode, _ = screensaver_config()
        if not mode or mode in OVERLAY_SCREENSAVERS:
            return
        log("screensaver started by Kodi over the source list; hiding the list")
        self.hide_list(window_id)

    def onScreensaverDeactivated(self):
        # Kodi swallows the wake-up key press itself, so restore everything here.
        self.restore_list()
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
        self.restore_list()
        self.close_overlay()
        log("stopped", xbmc.LOGINFO)

    def tick(self):
        if self.hidden_id is not None:
            self.check_hidden_list()
            return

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
            return  # onScreensaverActivated handles this case
        if idle < max(self.timeout - LEAD_SECONDS, 5):
            return

        if mode == MODE_SCREENSAVER_OVER_LIST:
            if self.screensaver_mode in OVERLAY_SCREENSAVERS:
                return  # Dim and Black already draw over the list; let Kodi do it
            self.handled_this_idle = True
            log("idle on source select: hiding the list and starting the screensaver", xbmc.LOGINFO)
            self.hide_list(window_id)
            xbmc.executebuiltin("ActivateScreensaver")
        elif mode == MODE_BLANK_KEEP_LIST:
            self.handled_this_idle = True
            self.show_overlay(window_id)

    # --- screensaver over the list ---------------------------------------

    def hide_list(self, window_id):
        self.hidden_id = window_id
        self.hidden_at = time.monotonic()
        prism_windows.hide_source_select(window_id)
        # The persistent background has no switch to hide it, so close it. Prism
        # reopens it itself when it needs it (around resolving), and the source list
        # draws its own full background, so nothing looks different on return.
        for other in prism_windows.other_prism_windows(window_id):
            log(f"closing Prism background window {other}")
            prism_windows.close_window(other)

    def check_hidden_list(self):
        window_id = self.hidden_id
        if not prism_windows.is_source_select(window_id):
            log("source list went away while hidden")
            self.hidden_id = None
            return
        if xbmc.getCondVisibility("System.ScreenSaverActive"):
            return
        # Hidden but no screensaver running: it never started, or the wake-up was
        # missed. Don't leave an invisible list on screen.
        if time.monotonic() - self.hidden_at >= START_GRACE_SECONDS:
            log("no screensaver running; showing the list again", xbmc.LOGWARNING)
            self.restore_list()

    def restore_list(self):
        window_id, self.hidden_id = self.hidden_id, None
        if window_id is None:
            return
        if prism_windows.is_source_select(window_id) and prism_windows.is_hidden(window_id):
            log("showing the source list again")
            prism_windows.show_source_select(window_id)

    # --- black overlay ----------------------------------------------------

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
