# Module: default
# Author: jurialmunkey,matke
# License: GPL v.3 https://www.gnu.org/copyleft/gpl.html
""" QR code for device-code logins (Simkl, Trakt) shown inside the progress dialog """
from bingie.window import get_property
from bingie.ftools import cached_property
from tmdbbingiehelper.lib.addon.logger import kodi_log


class QRCodeLoginMixin:
    """
    Mixin for authenticators that show a device code in a DialogProgress.

    The class using it provides:
        qrcode_service     short name used for files/properties, e.g. 'Simkl' or 'Trakt'
        qrcode_url         address encoded in the QR (ideally with the code already filled in)
        user_code          code shown to the user
        verification_url   address shown to the user

    Same approach as the TMDb user login: qrcode module -> PNG in addon_data/qrcode, added as a
    ControlImage to the progress dialog. The code, url and image path are also set as window
    properties while the dialog is open, so a skin can lay the login out itself:
        Window(Home).Property(TMDbBingieHelper.<Service>Login.QRCode / .UserCode / .URL / .Active)
    A skin that draws the QR itself sets Skin.SetBool(TMDbBingieHelper.SkinDraws<Service>QR)
    and the plugin then does not add its own image control.
    """

    qrcode_service = 'Login'

    """
    Where the QR goes in the progress dialog (DialogConfirm.xml), in skin coordinates (x, y, size).
    skin.bingie: panel spans x -60..1940 (screen edge 1920), y 335..745. The text starts at x 665 and the
    progress dialog only shows the Cancel button (x 658..960), so the QR sits at the right end of the
    panel, 40px in from the screen edge and centred vertically.
    Other skins: top-left, same as the TMDb login QR.
    """
    qrcode_positions = {
        'skin.bingie': (1600, 400, 280),
    }
    qrcode_position_default = (0, 0, 280)

    @property
    def qrcode_winprop_prefix(self):
        return f'{self.qrcode_service}Login'

    @cached_property
    def qrcode_filename(self):
        if not self.user_code:
            return
        import hashlib
        hashed = hashlib.md5(str(self.user_code).encode(errors='surrogatepass')).hexdigest()
        return f'{self.qrcode_service.lower()}_{hashed}'

    @cached_property
    def qrcode(self):
        if not self.qrcode_filename or not self.qrcode_url:
            return
        try:
            from tmdbbingiehelper.lib.files.futils import create_qrcode
            return create_qrcode(self.qrcode_url, self.qrcode_filename)
        except Exception as exc:
            kodi_log(f'{self.qrcode_service} QR code could not be created: {exc}', 1)
            return

    def delete_qrcode(self):
        if not self.qrcode_filename:
            return
        try:
            from tmdbbingiehelper.lib.files.futils import delete_qrcode
            delete_qrcode(self.qrcode_filename)
        except Exception as exc:
            kodi_log(f'{self.qrcode_service} QR code could not be deleted: {exc}', 1)

    def set_login_properties(self):
        prefix = self.qrcode_winprop_prefix
        get_property(f'{prefix}.QRCode', set_property=self.qrcode or '')
        get_property(f'{prefix}.UserCode', set_property=self.user_code or '')
        get_property(f'{prefix}.URL', set_property=self.verification_url or '')
        get_property(f'{prefix}.Active', set_property='True')

    def clear_login_properties(self):
        prefix = self.qrcode_winprop_prefix
        for i in ('QRCode', 'UserCode', 'URL', 'Active'):
            get_property(f'{prefix}.{i}', clear_property=True)

    @cached_property
    def skin_draws_qrcode(self):
        from xbmc import getCondVisibility
        return bool(getCondVisibility(f'Skin.HasSetting(TMDbBingieHelper.SkinDraws{self.qrcode_service}QR)'))

    @cached_property
    def qrcode_window(self):
        try:
            from xbmcgui import Window, getCurrentWindowDialogId
            window_id = getCurrentWindowDialogId()
            return Window(window_id) if window_id else None
        except RuntimeError:
            return

    @cached_property
    def qrcode_position(self):
        from xbmc import getSkinDir
        skin = getSkinDir()
        for k, v in self.qrcode_positions.items():
            if skin.startswith(k):
                return v
        return self.qrcode_position_default

    @cached_property
    def qrcode_image(self):
        if not self.qrcode:
            return
        try:
            from xbmcgui import ControlImage
            x, y, size = self.qrcode_position
            return ControlImage(x, y, size, size, self.qrcode, aspectRatio=2)  # 2 = keep
        except RuntimeError:
            return

    def qrcode_create(self):
        if self.skin_draws_qrcode or not self.qrcode_image or not self.qrcode_window:
            return
        try:
            self.qrcode_window.addControl(self.qrcode_image)
        except RuntimeError:
            self.qrcode_image = None

    def qrcode_close(self):
        if not self.skin_draws_qrcode and self.qrcode_image and self.qrcode_window:
            try:
                self.qrcode_window.removeControl(self.qrcode_image)
            except RuntimeError:
                pass
        self.clear_login_properties()
        self.delete_qrcode()
