# -*- coding: utf-8 -*-
"""Background service:
 - installs/updates/removes theme add-ons into Seren/Prism when Kodi installs, updates or removes them
 - switches the Seren/Prism theme when the Kodi skin changes (optional)
"""
import xbmc

from resources.lib import kodiutils as ku
from resources.lib import themes

SYNC_EVERY = 60      # seconds between checks for new/updated theme add-ons
SKIN_EVERY = 3       # seconds between Kodi skin checks


def addon_signature():
    """Cheap fingerprint of installed theme add-ons (id+version)."""
    return sorted((k, v['version']) for k, v in ku.installed_addons().items()
                  if '.theme.' in k or k.startswith('theme.'))


def run():
    monitor = xbmc.Monitor()
    if monitor.waitForAbort(10):  # let Kodi finish starting
        return
    last_signature = None
    elapsed = SYNC_EVERY
    while not monitor.abortRequested():
        try:
            if elapsed >= SYNC_EVERY:
                elapsed = 0
                signature = addon_signature()
                if signature != last_signature:
                    changes = themes.sync()
                    last_signature = signature
                    if changes:
                        current = xbmc.getSkinDir()
                        names = sorted(set(c[2] for c in changes))
                        ku.notify('%s ready in %s' % (', '.join(names),
                                                      ', '.join(sorted(set(c[1].split('.')[-1].title()
                                                                           for c in changes)))),
                                  heading='Video add-on theme installed')
                        if ku.setting_bool('auto_match', True) and any(c[3] == 'new' for c in changes):
                            themes.apply_kodi_skin(current, fallback=False)

            if ku.setting_bool('auto_match', True):
                current = xbmc.getSkinDir()
                state = themes.load_state()
                if current and current != state.get('last_kodi_skin'):
                    previous = state.get('last_kodi_skin')
                    with themes.Lock():
                        state = themes.load_state()
                        state['last_kodi_skin'] = current
                        themes.save_state(state)
                    if previous is not None:  # don't override the user's choice on first run
                        themes.apply_kodi_skin(current)
        except Exception as exc:  # never let the service die
            ku.log('Service error: %s' % exc, xbmc.LOGERROR)
        if monitor.waitForAbort(SKIN_EVERY):
            break
        elapsed += SKIN_EVERY


if __name__ == '__main__':
    run()
