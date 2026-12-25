"""Walkthroughs cover the shipped tool pages and follow the open tab."""

import os
from pathlib import Path
import re
import time
import unittest

import _paths  # noqa: F401
from core.tool_tours import TOURS

try:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from core.theme import get_theme_tokens
    from pages.essentials.page import EssentialsPage
    HAVE_QT = True
except ImportError:
    HAVE_QT = False


class GuideTests(unittest.TestCase):
    def test_each_tool_page_has_a_guide_and_its_named_targets_exist(self):
        pages = Path(__file__).resolve().parents[1] / "app" / "pages"
        found = set()
        for html in pages.rglob("web/index.html"):
            package = html.parents[1]
            if package.name == "buddy_edit":  # edit cards live inside Ask Buddy
                continue
            source = (package / "page.py").read_text(encoding="utf-8")
            tool = re.search(r'\btool_id = "([^"]+)"', source)[1]
            found.add(tool)
            markup = html.read_text(encoding="utf-8")
            with self.subTest(tool=tool):
                self.assertIn(tool, TOURS)
                self.assertGreater(len(TOURS[tool]), 1)
                for selector, title, paragraph in TOURS[tool]:
                    self.assertTrue(selector and title.strip() and paragraph.strip())
                    for target in re.findall(r"#([\w-]+)", selector):
                        self.assertIn(f'id="{target}"', markup, selector)
        self.assertEqual(found, TOURS.keys())


class Settings(dict):
    def save(self):
        pass


class Host:
    shared_settings = {}
    pages = {}

    def tool_settings(self, tool, defaults):
        return Settings(defaults)

    def theme_tokens(self):
        return get_theme_tokens("Default")


@unittest.skipUnless(HAVE_QT, "PySide6 not installed")
class TourTests(unittest.TestCase):
    def wait(self, predicate, timeout=10):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.app.processEvents()
            if predicate():
                return
            time.sleep(.02)
        self.fail("Timed out waiting for the walkthrough")

    def js(self, surface, expression):
        answers = []
        surface.view.page().runJavaScript(expression, 0, answers.append)
        self.wait(lambda: answers)
        return answers[0]

    def test_tour_tracks_the_active_tab_and_closes_with_its_pane(self):
        self.app = QApplication.instance() or QApplication([])
        page = EssentialsPage(Host())
        self.addCleanup(page.deleteLater)
        self.addCleanup(page.hide)
        page.resize(800, 600)
        page.show()
        self.wait(lambda: page._ready, 90)
        button = "document.querySelector('.tour-heading .tool-tour')"
        self.wait(lambda: self.js(page, f"!!{button}"))
        self.js(page, "document.querySelector('[data-tab=notes]').click()")
        self.js(page, "document.getElementById('notes').value = 'Keep this note'")
        self.js(page, f"{button}.click()")
        self.wait(lambda: page._tool_tour and page._tool_tour._ready, 90)
        tour = page._tool_tour
        self.assertIs(tour.parentWidget(), page)
        self.assertEqual([s["target"] for s in tour.steps], ["#notes-scope", "#notes-follow", "#notes"])
        self.wait(lambda: self.js(tour, "!!document.querySelector('.tour-hole')"))
        self.assertEqual(self.js(tour, "step.number"), 1)
        self.js(tour, "document.getElementById('next').click()")
        self.wait(lambda: self.js(tour, "step.number === 2"))
        self.js(tour, "document.getElementById('back').click()")
        self.wait(lambda: self.js(tour, "step.number === 1"))
        page.resize(680, 500)
        self.assertEqual(tour.size(), page.size())
        self.js(tour, "document.dispatchEvent(new KeyboardEvent('keydown', {key:'Escape'}))")
        self.wait(lambda: page._tool_tour is None)
        self.assertEqual(self.js(page, "document.getElementById('notes').value"), "Keep this note")
        self.js(page, "document.querySelector('[data-tab=timer]').click()")
        self.js(page, f"{button}.click()")
        self.wait(lambda: page._tool_tour and page._tool_tour._ready, 90)
        self.assertEqual(page._tool_tour.steps[0]["target"], "#sw-start")
        page.hide()
        self.assertIsNone(page._tool_tour)
