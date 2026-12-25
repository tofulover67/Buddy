"""Windows lock/unlock recovery, with synthetic notifications only."""

import os
import sys
import unittest
from unittest import mock

import _paths  # noqa: F401

HAVE_QT = False
if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    try:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtCore import QByteArray, QEvent
        from PySide6.QtWidgets import QApplication, QLineEdit, QMainWindow
        from core.display_refresh import DisplayRefresh
        from core.shell_window import ShellWindow
        HAVE_QT = True
    except ImportError:  # pragma: no cover
        pass


@unittest.skipUnless(sys.platform == "win32" and HAVE_QT, "Windows with Qt only")
class DisplayRefreshTests(unittest.TestCase):
    def setUp(self):
        class Field(QLineEdit):
            refreshes = 0

            def event(self, event):
                if event.type() == QEvent.DevicePixelRatioChange:
                    self.refreshes += 1
                return super().event(event)

        self.app = QApplication.instance() or QApplication([])
        self.window = QMainWindow()
        self.addCleanup(self.window.deleteLater)
        self.field = Field("Keep this draft")
        self.window.setCentralWidget(self.field)
        self.refresh = self.window._display_refresh = DisplayRefresh(self.window)
        self.window.show()
        self.app.processEvents()
        self.field.refreshes = 0

    def send(self, code, reason=0):
        msg = wintypes.MSG(message=code, wParam=reason)
        result = ShellWindow.nativeEvent(self.window, QByteArray(b"windows_generic_MSG"), ctypes.addressof(msg))
        self.assertEqual(result, (False, 0))

    def test_unlock_and_display_changes_coalesce_into_one_redraw(self):
        geometry = self.window.geometry()
        self.field.setSelection(5, 4)
        self.refresh.setInterval(0)
        self.send(0x02B1, 7)  # lock
        self.send(0x000F)     # paint
        self.assertFalse(self.refresh.isActive())
        self.send(0x02B1, 8)  # unlock
        self.assertTrue(self.refresh.isActive())
        self.send(0x007E)     # display change
        self.send(0x02E0)     # DPI change
        self.assertEqual(self.field.refreshes, 0)
        self.app.processEvents()
        self.assertFalse(self.refresh.isActive())
        self.assertEqual(self.field.refreshes, 1)
        self.assertEqual(self.window.geometry(), geometry)
        self.assertEqual(self.field.selectedText(), "this")

    def test_first_show_and_late_header_load_refresh_visible_window(self):
        self.refresh.setInterval(0)
        with mock.patch.object(ctypes.windll, "wtsapi32"):
            self.refresh.attach()
            self.app.processEvents()
            self.assertEqual(self.field.refreshes, 1)
            self.refresh.header_loaded(True)
            self.app.processEvents()
            self.assertEqual(self.field.refreshes, 2)
            self.refresh.detach()
        self.window.hide()
        self.refresh.header_loaded(True)
        self.assertFalse(self.refresh.isActive())

    def test_register_for_our_session_only_and_cancel_when_hidden(self):
        with mock.patch.object(ctypes.windll, "wtsapi32") as api:
            self.refresh.attach()
            self.refresh.attach()
            register = api.WTSRegisterSessionNotification
            register.assert_called_once()
            hwnd, scope = register.call_args.args
            self.assertEqual((hwnd.value, scope), (int(self.window.winId()), 0))
            self.send(0x007E)
            self.assertTrue(self.refresh.isActive())
            self.refresh.detach()
            self.refresh.detach()
            api.WTSUnRegisterSessionNotification.assert_called_once_with(hwnd)
            self.assertFalse(self.refresh.isActive())

    def test_monitor_changes_work_even_if_registration_fails(self):
        with mock.patch.object(ctypes.windll, "wtsapi32") as api:
            api.WTSRegisterSessionNotification.return_value = 0
            self.refresh.attach()
            self.refresh.stop()
            self.send(0x02E0)
            self.assertTrue(self.refresh.isActive())
            self.refresh.detach()
            api.WTSUnRegisterSessionNotification.assert_not_called()
        self.window.hide()
        self.refresh._redraw()
        self.assertEqual(self.field.refreshes, 0)
        self.assertFalse(self.window.isVisible())
