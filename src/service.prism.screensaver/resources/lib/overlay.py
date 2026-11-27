import random

import xbmcgui

CLOCK_CONTROL = 200
CLOCK_WIDTH = 400
CLOCK_HEIGHT = 120


class BlankOverlay(xbmcgui.WindowXMLDialog):
    """Black full-screen layer over the source list. Any input closes it."""

    def __init__(self, *args, show_clock=True, **kwargs):
        super().__init__(*args, **kwargs)
        self.closed = False
        self._show_clock = show_clock

    def onInit(self):
        self.setProperty("show_clock", "true" if self._show_clock else "false")
        self.move_clock()

    def move_clock(self):
        """Drift the clock so nothing sits still on the panel."""
        if not self._show_clock:
            return
        try:
            control = self.getControl(CLOCK_CONTROL)
        except RuntimeError:
            return
        control.setPosition(
            random.randint(60, 1920 - CLOCK_WIDTH - 60),
            random.randint(60, 1080 - CLOCK_HEIGHT - 60),
        )

    def onAction(self, action):
        self.dismiss()

    def onClick(self, control_id):
        self.dismiss()

    def dismiss(self):
        if not self.closed:
            self.closed = True
            self.close()
