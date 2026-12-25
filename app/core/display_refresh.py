"""Refresh the Windows shell's drawing surfaces on show and desktop changes.

Unlocking can leave the header, rail and tools pixelated together until
the window is minimised and restored. A monitor can disappear and return
at the same scale in between, so don't rely on Qt seeing a DPI change.
"""

import ctypes
from ctypes import wintypes

from PySide6.QtCore import QCoreApplication, QEvent, QTimer

WM_DISPLAYCHANGE = 0x007E
WM_WTSSESSION_CHANGE = 0x02B1
WM_DPICHANGED = 0x02E0
WTS_SESSION_UNLOCK = 0x8
NOTIFY_FOR_THIS_SESSION = 0
SETTLE_MS = 500


class DisplayRefresh(QTimer):
    """One redraw after the burst of monitor and session notifications."""

    def __init__(self, window):
        super().__init__(window, singleShot=True, interval=SETTLE_MS)
        self.timeout.connect(self._redraw)
        self._hwnd = None

    def attach(self):
        """Only while shown. The next show may have a different handle."""
        self.start()
        if self._hwnd is not None:
            return
        hwnd = wintypes.HWND(int(self.parent().winId()))
        try:
            if ctypes.windll.wtsapi32.WTSRegisterSessionNotification(hwnd, NOTIFY_FOR_THIS_SESSION):
                self._hwnd = hwnd
        except (AttributeError, OSError):
            pass  # Without session notifications, display changes still work.

    def header_loaded(self, ok):
        # The web header can finish its first layout after the show timer.
        if ok and self.parent().isVisible():
            self.start()

    def detach(self):
        self.stop()
        if self._hwnd is not None:
            ctypes.windll.wtsapi32.WTSUnRegisterSessionNotification(self._hwnd)
            self._hwnd = None

    def observe(self, message):
        msg = wintypes.MSG.from_address(int(message))
        if msg.message in (WM_DISPLAYCHANGE, WM_DPICHANGED) or (
                msg.message == WM_WTSSESSION_CHANGE and msg.wParam == WTS_SESSION_UNLOCK):
            self.start()

    def _redraw(self):
        window = self.parent()
        handle = window.windowHandle()
        if handle is None or not window.isVisible() or window.isMinimized():
            return
        # Send to the QWindow, not the widget. Qt propagates this to the
        # child web surfaces and invalidates the window's backing store.
        # No change to the actual scale, window state, focus or page data.
        QCoreApplication.sendEvent(handle, QEvent(QEvent.DevicePixelRatioChange))
