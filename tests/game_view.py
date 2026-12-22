"""Drive the real Games page with a controlled frame clock. No Resolve or audio."""
import os
import time
import unittest

import _paths  # noqa: F401

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QCoreApplication, QEventLoop, QTimer, Qt
from PySide6.QtWidgets import QApplication
from shiboken6 import delete

from pages.games.page import GamesPage
from test_games import Host as GamesHost


class Host(GamesHost):
    def theme_tokens(self):
        from core.theme import get_theme_tokens
        return get_theme_tokens()


class GameView(unittest.TestCase):
    def js(self, code):
        loop, result = QEventLoop(), []
        self.page.view.page().runJavaScript(code, 0, lambda value: (result.append(value), loop.quit()))
        QTimer.singleShot(5000, loop.quit)
        loop.exec()
        self.assertTrue(result)
        return result[0]

    def setUp(self):
        if not QApplication.instance():
            QCoreApplication.setAttribute(Qt.AA_ShareOpenGLContexts)
        self.app = QApplication.instance() or QApplication([])
        self.page = GamesPage(Host())
        self.addCleanup(delete, self.page)
        self.page.resize(900, 700)
        self.page.show()
        end = time.monotonic() + 12
        while not self.js("typeof chess === 'object' && typeof pong === 'object'"):
            self.assertLess(time.monotonic(), end, "Games did not load")
