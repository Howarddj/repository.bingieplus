import sys

import xbmcgui

from resources.lib import list_editor

ref = list_editor.ref_from_listitem(sys.listitem)
if ref:
    list_editor.manage(ref)
else:
    xbmcgui.Dialog().notification(list_editor.NAME, list_editor.t(32214))
