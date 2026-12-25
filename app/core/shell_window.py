#!/usr/bin/env python3
"""
Buddy's main window: one header, one shared Resolve connection row, one
grouped nav rail, one QStackedWidget of tool pages, one Settings dialog -
all the chrome the tools share, owned exactly once, with N independent
tool pages grouped by category.

The header and the rail are web views (core/shell_web.py) and Settings,
Organize sidebar, More tools and the announcements are web windows; this
window lays them out around the panes and keeps everything they show. A
new install's tour is a web view over all of it (core/onboarding.py). What's left in
Qt is the frame itself: the panes, the dual-view divider and its tint,
the busy overlay and the tray.
"""

import os
import sys
import time
import traceback
import weakref

from PySide6.QtCore import QEvent, QEventLoop, QRectF, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QColor, QCursor, QDesktopServices, QIcon, QPainter, QPainterPath, QPixmap, QRegion
from PySide6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QFrame, QStackedWidget, QScrollArea,
    QApplication, QMenu, QSystemTrayIcon, QSplitter, QSplitterHandle,
)

from core.theme import (
    DEFAULT_SIDE_PANE_TINT,
    custom_defaults,
    get_app_theme,
    get_shape_tokens,
    get_theme_tokens,
    pane_radius,
    resolve as resolve_theme,
    side_pane_tint,
    theme_layout,
)
from core import desktop_layout
from core import link_bar
from core.achievements import Achievements
from core.render_watch import RenderWatch
from core import resolve_status
from core.resolve_reader import ResolveCalls
from core import nav_layout
from core import onboarding
from core import quitting
from core import tool_search
from core.more_tools import MoreToolsDialog
from core.announcements_window import AnnouncementsDialog
from core.announcements import SEEN_KEY, AnnouncementChecker
from core import updater
from core.buddy_server import DEFAULT_SERVER_URL
from core.bug_report import BugReportDialog
from core.nav_organizer import NavOrganizerDialog
from core.settings_store import SharedSettings, ToolSettings
from core.resolve_bridge import (
    connect as resolve_connect,
    ResolveConnectionError,
    _PROBE_TIMEOUT_SECONDS,
)
from core.busy_overlay import BusyOverlay
from core.tool_memory import ToolMemory
from core.desk_web import DeskMenu, TaskbarView
from core.desktop_window import DesktopArea
from core.link_bar_web import LinkBarView, LinkDialog
from core.link_peek_web import FolderPeek, PagePreview
if sys.platform != "darwin":
    from core import crash_log      # the crash trail is kept on Windows only
from core.i18n import get_i18n, tr
from core.settings_dialog import SettingsDialog, refresh_open
from core import backup
from core.backup_runner import BackupRunner
from core.shell_web import HeaderView, RailView
from core.message_dialog import alert, confirm
from core import settings_form as sf

# Widest each pane grows in dual view, so two tools side by side on a big
# monitor stay near each other; past that the space is left empty on the
# right. One tool on its own takes the whole width, however wide the
# window is made.
PANE_MAX_WIDTH = 1280
QWIDGETSIZE_MAX = (1 << 24) - 1   # Qt's "no maximum" (PySide6 doesn't export it)
# Gap between the two panes in dual view - the same as between rail and page.
PANE_GAP = 16


def _generate_window_icon(accent_hex):
    size = 64
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setBrush(QColor(accent_hex))
    painter.setPen(Qt.NoPen)
    painter.drawRoundedRect(8, 8, 48, 48, 14, 14)
    painter.end()
    return QIcon(pixmap)


# A web page is drawn out of sight, underneath the one in front, and comes to
# the front once Chromium has a picture of it at the pane's size (_PaneStack).
# Shown straight away, a tool appeared at an old size (640 x 480 the first
# time, or the size before Buddy was maximized) and then jumped to fill the
# pane - or, once Chromium had let a hidden page's picture go, blank.
SETTLE_MS = 150         # drawn before at another size: its old picture isn't trusted for this long
LAYOUT_SETTLE_MS = 150  # never drawn: after Chromium lays it out at the pane's size (its full-size
                        # picture followed 15-120 ms later, measured at 4K)...
FIRST_DRAW_MS = 700     # ...or this long, if Chromium never says
MAX_WAIT_MS = 1200      # however it's going, the page comes to the front by then
POLL_MS = 30            # how often a page waiting underneath is looked at
CONNECT_COVER_MS = 150  # connecting to Resolve for a tool: the busy overlay after this long

# Connect/Reconnect failing (_connection_failed): with "Keep running in tray"
# on, closing the window only hides Buddy (in the menu bar on a Mac, in the
# system tray on Windows), so the first step says how to quit.
RESTART_STEPS_TRAY = (
    "Buddy couldn't reach DaVinci Resolve.\n\n"
    "Make sure Resolve is running with a project open, then try Reconnect again. "
    "If it still fails, Resolve has stopped answering Buddy. To fix it:\n\n"
    "1. Quit Buddy. Closing its window isn't enough while Settings' \"Keep running in tray when window is "
    "closed\" is on: "
    "click Buddy's icon in the menu bar and choose Quit.\n"
    "2. Quit DaVinci Resolve, then open it again.\n"
    "3. Open Buddy again from Workspace > Scripts > Buddy."
) if sys.platform == "darwin" else (
    "Buddy couldn't reach DaVinci Resolve.\n\n"
    "Make sure Resolve is running with a project open, then try Reconnect again. "
    "If it still fails, Resolve has stopped answering Buddy. To fix it:\n\n"
    "1. Quit Buddy. Closing its window isn't enough while Settings' \"Keep running in tray when window is "
    "closed\" is on: "
    "right-click Buddy's icon in the system tray and choose Quit.\n"
    "2. Quit DaVinci Resolve, then open it again.\n"
    "3. Open Buddy again from Workspace > Scripts > Buddy."
)
# The header's project and timeline are read again no more often than this
# (coming to a tool, coming back to Buddy) - a click on it always reads.
STATUS_EVERY_S = 1.0

RESTART_STEPS = (
    "Buddy couldn't reach DaVinci Resolve.\n\n"
    "Make sure Resolve is running with a project open, then try Reconnect again. "
    "If it still fails, Resolve has stopped answering Buddy. To fix it:\n\n"
    "1. Close Buddy.\n"
    "2. Quit DaVinci Resolve, then open it again.\n"
    "3. Open Buddy again from Workspace > Scripts > Buddy."
)


def _web_views(page):
    """The web views a page shows (Media Manager holds two tools: the one on its tab)."""
    # Here, not at the top: core.web_page sets Chromium up before it's imported.
    from PySide6.QtWebEngineWidgets import QWebEngineView
    return [v for v in page.findChildren(QWebEngineView) if v.isVisibleTo(page) and v.width() > 1]


def _has_picture(view) -> bool:
    """Whether Chromium has drawn this view: a page with no picture (never
    drawn, or one Chromium let go while it was hidden) grabs as one flat
    colour. Every Buddy page has text on it somewhere."""
    img = view.grab().toImage()
    w, h = img.width(), img.height()
    if w < 8 or h < 8:
        return False
    first = None
    for gy in range(1, 16):
        for gx in range(1, 24):
            c = img.pixel(gx * w // 24, gy * h // 16)
            if first is None:
                first = c
            elif c != first:
                return True
    return False


def _watch_layout(view):
    """Notes when Chromium lays the view's page out at its width
    (contentsSizeChanged): a page never shown is first laid out at 640 x
    480, then at the view's size - and its picture at that size follows."""
    if getattr(view, "_layout_watched", False):
        return
    view._layout_watched = True
    view._laid_out_at = None
    ref = weakref.ref(view)

    def changed(size):
        v = ref()
        if v is not None and size.width() * v.zoomFactor() >= v.width() - 2:
            v._laid_out_at = time.monotonic()

    view.page().contentsSizeChanged.connect(changed)


def _laid_out_since(view, started):
    """When Chromium last laid the view out at its width, if that was after
    `started` (time.monotonic()); else None."""
    at = getattr(view, "_laid_out_at", None)
    return at if at is not None and at >= started else None


class _PaneStack(QStackedWidget):
    """A stack sized by the page on show. A plain QStackedWidget asks for
    the largest minimum of EVERY page it holds, and the left pane holds all
    the pages not on show - so a narrow tool in dual view scrolled sideways
    for Asset Manager's sake.

    It also brings a web page to the front only once Chromium has a picture
    of it at the pane's size (show_page). A tool is built hidden at Qt's
    default 640 x 480 and Chromium ignores size changes while a page is
    hidden, so shown straight away a tool first appeared at 640 x 480 (or at
    the size it had before Buddy was maximized), then jumped to fill the
    pane; and Chromium lets a hidden page's picture go after a while, so one
    could also come up blank. Instead the page is shown underneath the one
    in front - which stays on screen - until it has a picture.

    Tools aren't drawn ahead of time: every tool drawn keeps ~130 MB of
    images at 4K (in RAM, on integrated graphics) for as long as Buddy
    runs, and drawing all of them in the background cost ~2.4 GB. Painted
    on the GPU (core/web_flags.py), a tool's first showing takes ~60-170 ms."""

    def __init__(self):
        super().__init__()
        self._pending = None          # picked, and on its way to the front
        self._waiting = None          # (page, started, min_ms, size, first) while show_page waits
        self._poll = QTimer(self, interval=POLL_MS, timeout=self._check_pending)
        self.currentChanged.connect(lambda _index: (self.updateGeometry(), self._note_drawn()))

    def _note_drawn(self):
        """The page in front is drawn at the stack's size."""
        page = self.currentWidget()
        if page is not None and self.isVisible():
            page._drawn_size = self.contentsRect().size()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._note_drawn()

    def showEvent(self, event):
        super().showEvent(event)
        self._note_drawn()            # the page Buddy opened on

    def front(self):
        """The page on show - or on its way there."""
        return self._pending or self.currentWidget()

    def _show_underneath(self, page):
        page.setGeometry(self.contentsRect())
        page.show()
        current = self.currentWidget()
        if current is not None and current is not page:
            current.raise_()

    def show_page(self, page):
        """setCurrentWidget - for a web page, once Chromium has a picture of
        it at this size: until then it's drawn underneath the page in front."""
        self._drop_pending(keep=page)
        current = self.currentWidget()
        if page is current or self.indexOf(page) < 0:
            return
        if current is None or not self.isVisible() or not _web_views(page):
            self.setCurrentWidget(page)
            return
        drawn = getattr(page, "_drawn_size", None)
        size = self.contentsRect().size()
        first = drawn is None
        min_ms = 0 if drawn == size else SETTLE_MS if not first else FIRST_DRAW_MS
        started = time.monotonic()
        self._pending = page
        if self._waiting is None or self._waiting[0] is not page:
            self._show_underneath(page)
            for view in _web_views(page):
                _watch_layout(view)
            self._waiting = (page, started, min_ms, size, first)
        self._poll.start()
        QTimer.singleShot(0, self._check_pending)

    def _ready_to_check(self, page, started, min_ms, first, waited):
        """Long enough underneath for its picture to be trusted."""
        if waited >= min_ms:
            return True
        if not first:
            return False
        # Never drawn: once Chromium has laid every view out at its size.
        times = [_laid_out_since(v, started) for v in _web_views(page)]
        if not times or None in times:
            return False
        return (time.monotonic() - max(times)) * 1000 >= LAYOUT_SETTLE_MS

    def _check_pending(self):
        if self._waiting is None:
            self._poll.stop()
            return
        page, started, min_ms, size, first = self._waiting
        if self._pending is not page or self.indexOf(page) < 0:
            self._waiting = None
            self._poll.stop()
            return
        waited = (time.monotonic() - started) * 1000
        if waited < MAX_WAIT_MS:
            if not self._ready_to_check(page, started, min_ms, first, waited):
                return
            views = _web_views(page)
            if views and not all(_has_picture(v) for v in views):
                return
        self._waiting = None
        self._poll.stop()
        self._pending = None
        page._drawn_size = size
        self.setCurrentWidget(page)

    def _drop_pending(self, keep=None):
        """Another tool picked before the last one came to the front."""
        pending, self._pending = self._pending, None
        if pending is not keep:
            self._waiting = None
        if (pending is not None and pending is not keep and pending is not self.currentWidget()
                and self.indexOf(pending) >= 0):
            pending.hide()

    def minimumSizeHint(self):
        page = self.currentWidget()
        return page.minimumSizeHint() if page is not None else super().minimumSizeHint()

    def sizeHint(self):
        page = self.currentWidget()
        return page.sizeHint() if page is not None else super().sizeHint()


class _PaneHandle(QSplitterHandle):
    """The gap between the two panes: nothing but the window behind them,
    so they read as two separate windows - until the pointer is on it, when
    a short grip in the accent shows that's where it's dragged from."""

    def __init__(self, orientation, splitter):
        super().__init__(orientation, splitter)
        self.setAttribute(Qt.WA_Hover, True)

    def paintEvent(self, _event):
        if not (self.underMouse() or self.isSliderDown()):
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(self.splitter().hover_color))
        grip = min(56, self.height() // 3)
        painter.drawRoundedRect(self.width() // 2 - 2, (self.height() - grip) // 2, 4, grip, 2, 2)
        painter.end()

    def isSliderDown(self):
        return QApplication.mouseButtons() & Qt.LeftButton and self.underMouse()

    def event(self, event):
        if event.type() in (QEvent.HoverEnter, QEvent.HoverLeave):
            self.update()
        return super().event(event)


class _PaneSplitter(QSplitter):
    line_color = "#000000"
    hover_color = "#000000"

    def createHandle(self):
        return _PaneHandle(self.orientation(), self)

    def set_line_colors(self, line, hover):
        self.line_color, self.hover_color = line, hover
        for i in range(self.count()):
            self.handle(i).update()


class _TintOverlay(QWidget):
    """A see-through wash over the right-hand pane (Settings > Second pane
    in dual view). Clicks, hovers and scrolls pass straight through to the
    tool underneath; it only changes what the pane looks like."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setFocusPolicy(Qt.NoFocus)
        self._color = None
        self._radius = 0
        parent.installEventFilter(self)

    def set_tint(self, tint, radius=0):
        """(colour, alpha) from theme.side_pane_tint(), or None for none;
        `radius` is the pane card's, so the wash keeps to its corners."""
        self._radius = radius
        if tint is None:
            self._color = None
            self.hide()
            return
        self._color = QColor(tint[0])
        self._color.setAlpha(tint[1])
        self.setGeometry(self.parentWidget().rect())
        self.raise_()
        self.show()
        self.update()

    def eventFilter(self, obj, event):
        if obj is self.parentWidget() and event.type() == QEvent.Resize:
            self.setGeometry(obj.rect())
            self.raise_()
        return False

    def paintEvent(self, _event):
        if self._color is not None:
            painter = QPainter(self)
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setPen(Qt.NoPen)
            painter.setBrush(self._color)
            # Inside the pane card's border, so the wash never hides it.
            r = max(0, self._radius - 1)
            painter.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), r, r)
            painter.end()


class _PaneCard(QScrollArea):
    """A pane's card (theme._pane_rules gives it its border/background/
    radius as a stylesheet). QSS border-radius only clips what Qt itself
    paints - the page inside is a QWebEngineView, which composites its own
    corners square regardless, so under an opaque theme it takes an exact
    padding inset (theme._curve_inset) to keep them just out of sight. That
    inset only works because the page happens to paint the same colour the
    card does; a "glass" theme's page is see-through instead (so the card's
    background/gradient shows through it), and there the WebEngineView's
    real square corners can show past the curve as a hard edge. A real mask
    is exact regardless of what the page underneath paints or matches."""

    def __init__(self):
        super().__init__()
        self._radius = 0

    def set_radius(self, radius):
        self._radius = radius
        self._clip_to_shape()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._clip_to_shape()

    def _clip_to_shape(self):
        if self._radius <= 0:
            self.clearMask()
            return
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()), self._radius, self._radius)
        self.setMask(QRegion(path.toFillPolygon().toPolygon()))


class _ResolveConnectWorker(QThread):
    """Runs resolve_connect() (an 8s-timeout subprocess probe, then the
    in-process bootstrap) off the UI thread, so a slow or absent Resolve
    doesn't freeze the whole shell at startup or on Reconnect."""
    done = Signal(object, object)  # controller or None, error or None

    def run(self):
        try:
            self.done.emit(resolve_connect(), None)
        except Exception as exc:
            self.done.emit(None, exc)


class ShellWindow(QMainWindow):
    def __init__(self, app, registry):
        """`registry` is the list of (category, page_cls) tool entries
        from registry.py, in the order they should appear grouped in the
        nav rail."""
        super().__init__()
        self.app = app
        # The desktop layout's tool windows are native (core/desktop_window.py);
        # without this, making them native would make every widget beside
        # them native too.
        QApplication.setAttribute(Qt.AA_DontCreateNativeWidgetSiblings, True)
        self.registry = registry
        self.shared_settings = SharedSettings()
        # Before any page is built, so each draws in it from the start.
        get_i18n().language = self.shared_settings.get("language", "English")
        get_i18n().language_changed.connect(self._on_language_changed)
        self.controller = None
        self.connected = False
        self._tool_settings_cache = {}
        # Dual view: a second tool beside the one picked in the rail.
        self._split_on = False
        self._side_tool_id = None
        self._split_ratio = 0.5   # the left pane's share of the width
        # "panes" (the rail's tool, and dual view) or "desktop" (floating
        # windows) - the theme's choice (core/theme.py theme_layout).
        self._layout = "panes"
        self.tray_icon = None
        self._quitting = False
        self._pages_told_quitting = False
        self._quit_begun = False
        self._display_refresh = None
        if sys.platform == "win32" and app.platformName() == "windows":
            from core.display_refresh import DisplayRefresh
            self._display_refresh = DisplayRefresh(self)
            app.aboutToQuit.connect(self._display_refresh.detach)

        self.setWindowTitle("Buddy")
        self.resize(1180, 760)
        # 1060: Asset Manager (nav rail + three views + preview panel)
        # needs a real floor. Below this its toolbars wrap onto extra rows,
        # which is fine, but at 900 they clip outright.
        # _center_on_screen() still lowers this minimum to fit a
        # smaller display when it has to.
        self.setMinimumSize(1060, 600)
        self.setWindowFlag(
            Qt.WindowStaysOnTopHint, self.shared_settings.get("stay_on_top", False)
        )

        self.pages = {}
        self._connect_worker = None
        # What's open in Resolve, for the header (core/resolve_status.py); None: not read.
        self._resolve_status = None
        self._status_calls = None
        self._status_asked = 0.0
        # What's been done with the tools, and the badges for it
        # (core/achievements.py) - before the pages, which report to it
        # (ToolPage.achieve) and show it (Pets, Achievements).
        self.achievements = Achievements()
        self.achievements.on_unlock.append(self._on_achievements_unlocked)
        # A new install: a few key tools in the rail, and the tour when the
        # window first shows (core/onboarding.py). The achievements' file is
        # written at every start, so it says Buddy has run here before.
        if onboarding.is_new_install(self.shared_settings, [self.achievements.path]):
            onboarding.set_up_new_install(self.shared_settings, registry)
        self._tour = None
        self._tour_offered = False
        self._init_ui()
        # Not tools: the pet on the desktop and the achievements' page, with
        # pages in Settings (under General) and nowhere else (core/settings_dialog.py
        # tools() takes `extras`).
        from pages.pets.page import Pets
        from pages.achievements.page import AchievementsSettings
        self.pets = Pets(self)
        self.extras = [self.pets, AchievementsSettings(self)]
        # Renders finishing and clips graded in Resolve, read every so often
        # (core/render_watch.py); and a day with Buddy counts, once an hour.
        self.render_watch = RenderWatch(self, self)
        self.achievements.touch_day()
        self._day_timer = QTimer(self, interval=3600 * 1000, timeout=self.achievements.touch_day)
        self._day_timer.start()
        # The orb next to "Buddy" (core/announcements.py): on by default,
        # off with one checkbox in Settings.
        self.announcements = AnnouncementChecker(self.shared_settings, self._network_server_url, self)
        self.announcements.changed.connect(self.push_header)
        # The header's Update button (core/updater.py): once a day, off in Settings.
        self.updates = updater.UpdateChecker(self.shared_settings, self)
        self.updates.changed.connect(self.push_header)
        self.updates.progress.connect(self.set_busy_message)
        self.updates.installed.connect(self._on_update_installed)
        self.updates.failed.connect(self._on_update_failed)
        # Settings > General > Backup: "Back up now…" and the automatic one
        # (core/backup_runner.py), off until it's turned on.
        self.backups = BackupRunner(self.shared_settings, backup.tool_ids(self.registry), self)
        self.backups.changed.connect(lambda: refresh_open("shell"))
        # closeEvent isn't the only way out: app.quit() from elsewhere skips
        # it, and at Windows logoff/shutdown Qt 6 closes no windows at all -
        # it only emits commitDataRequest (session ending) and then
        # aboutToQuit. Either of those still has to flush pages (Time
        # Tracker's open entry especially); _notify_pages_quitting() makes
        # sure that happens once, whichever path gets there first.
        app.aboutToQuit.connect(self._notify_pages_quitting)
        # A QThread destroyed while running crashes the exit.
        app.aboutToQuit.connect(self._shutdown_connect_worker)
        # Where the desktop's windows were is saved a moment after each
        # change; these write it straight away instead.
        app.aboutToQuit.connect(self._save_desk)
        if hasattr(app, "commitDataRequest"):
            app.commitDataRequest.connect(self._on_commit_data_request)
            app.commitDataRequest.connect(lambda _manager: self._save_desk())
        # A tool at work (ToolPage.working_on) gets a spinner beside its name:
        # asked here twice a second, so no tool has to say when it stops.
        self._working_seen = ()
        self._working_timer = QTimer(self, interval=500, timeout=self._check_working)
        self._working_timer.start()
        self._setup_tray_icon()
        self.apply_theme()
        self._center_on_screen()
        self._connect(silent=True)
        self.announcements.start()
        self.updates.start()
        self.backups.start()
        self.render_watch.start()
        load_warnings = list(getattr(self.shared_settings, "load_warnings", None) or [])
        load_warnings += self.achievements.load_warnings
        if load_warnings:
            alert(self, "Settings", "\n\n".join(load_warnings))

    # ----------------------------------------------------------- achievements --
    def record_stat(self, stat, amount=1):
        """A tool did `amount` more of a stat (ToolPage.achieve)."""
        self.achievements.record(stat, amount)

    def record_peak(self, stat, value):
        self.achievements.peak(stat, value)

    def _on_achievements_unlocked(self, unlocked):
        """Badges just earned: a notification (unless Achievements' settings
        turn it off), and the pet celebrates."""
        pets = getattr(self, "pets", None)
        if pets is not None:
            pets.celebrate(unlocked)
        if not self.tool_settings("achievements", {"notify": True}).get("notify", True):
            return
        for a in unlocked[:3]:
            self.notify("Achievement unlocked", f"{tr(a['title'])} – {tr(a['text'])}")

    # ------------------------------------------------------------ ShellHost API --
    def ensure_connected(self):
        """Pages call this right before doing actual Resolve work, so it
        returns a controller or raises - there's no useful "keep going" for
        the caller otherwise. The connecting itself (an up-to-8 s probe,
        then the bootstrap) runs on _connect()'s worker thread while this
        waits in an event loop: the window keeps drawing, under the busy
        overlay after a moment, instead of freezing. A second call while one
        is connecting waits for the same attempt."""
        if not self.controller:
            if QThread.currentThread() is not self.thread():
                self._connect_here()          # off the UI thread: nothing to keep drawing
            else:
                self._connect_and_wait()
        if not self.controller:
            raise ResolveConnectionError(
                "Could not reach DaVinci Resolve.\nMake sure Resolve is running with a project open."
            )
        return self.controller

    def _connect_here(self):
        try:
            self.controller = resolve_connect()
            self._set_connected(True)
        except Exception:
            self.controller = None
            self._set_connected(False)

    def _connect_and_wait(self):
        """The worker's attempt (one already under way, or a new one),
        waited for without blocking the UI thread."""
        if self._connect_worker is None:
            self._connect(silent=True)
        worker = self._connect_worker
        if worker is None:
            return
        # Its answer (done, then finished) comes as queued signals, so the
        # loop runs even if the thread has already ended: done sets the
        # controller, finished - always after it - ends the wait. While
        # _connect_worker is set, finished hasn't been handled yet.
        loop = QEventLoop()
        worker.finished.connect(loop.quit)
        QTimer.singleShot((_PROBE_TIMEOUT_SECONDS + 10) * 1000, loop.quit)     # never forever
        overlay = getattr(self, "busy_overlay", None)
        shown = []

        def cover():
            # Only if it's taking a while - and not over a caller's own overlay.
            if overlay is not None and worker.isRunning() and not overlay.isVisible():
                overlay.start(tr("Connecting to Resolve…"))
                shown.append(True)
        QTimer.singleShot(CONNECT_COVER_MS, cover)
        loop.exec()
        if shown:
            overlay.stop()

    def set_busy(self, is_busy, message=None):
        if is_busy:
            self.busy_overlay.start(message or "Working…")
            QApplication.processEvents()
        else:
            self.busy_overlay.stop()

    def pump_busy(self, message=None):
        if message is not None:
            self.busy_overlay.set_message(message)
        self.busy_overlay.pump()

    def set_busy_message(self, message):
        """Updates the busy overlay caption WITHOUT pumping the event loop.

        For queued worker-signal handlers (e.g. Project Setup's Align tab
        progress callbacks): the loop is already running there and pumping
        from inside a queued handler would deliver the worker's LATER
        signals re-entrantly, in the middle of handling this one."""
        self.busy_overlay.set_message(message)

    def tool_settings(self, tool_id, defaults=None):
        if tool_id not in self._tool_settings_cache:
            self._tool_settings_cache[tool_id] = ToolSettings(tool_id, defaults)
        return self._tool_settings_cache[tool_id]

    def custom_pair(self):
        """(accent, background, panel) for Custom under the ACTIVE theme.

        Falls back to that theme's own palette rather than a global default.
        The panel colour defaults to None, not to a colour: that is what
        tells theme.py to derive it, so someone who never touches the third
        swatch keeps exactly the palette they had.
        """
        theme = self.shared_settings.get("theme", "Default")
        accent_default, bg_default = custom_defaults(theme)
        return (
            self.shared_settings.get(f"accent_{theme}", accent_default),
            self.shared_settings.get(f"background_{theme}", bg_default),
            self.shared_settings.get(f"panel_{theme}", "") or None,
        )

    def theme_tokens(self):
        accent, background, panel = self.custom_pair()
        return get_theme_tokens(
            self.shared_settings.get("theme", "Default"),
            self.shared_settings.get("subtheme"),
            accent,
            background,
            panel,
        )

    # ------------------------------------------------------------ theme --
    def apply_theme(self):
        tokens = self.theme_tokens()
        accent, background, panel = self.custom_pair()
        stylesheet = get_app_theme(
            self.shared_settings.get("theme", "Default"),
            self.shared_settings.get("subtheme"),
            custom_accent=accent,
            custom_bg=background,
            custom_panel=panel,
        )
        self.app.setStyleSheet(stylesheet)
        theme, _subtheme = resolve_theme(self.shared_settings.get("theme", "Default"),
                                         self.shared_settings.get("subtheme"))
        self.desktop.set_theme(tokens, get_shape_tokens(theme))
        self._apply_layout(theme_layout(theme))
        self._relayout_after_theme_change()
        icon = _generate_window_icon(tokens["primary"])
        self.setWindowIcon(icon)
        if self.tray_icon is not None:
            self.tray_icon.setIcon(icon)
        self.busy_overlay.set_accent(tokens["primary"])
        self.busy_overlay.set_text_color(tokens["overlay_text"])
        self.header.on_theme_changed()
        self.rail.on_theme_changed()
        self.taskbar.on_theme_changed()
        if self.desk_menu is not None:
            self.desk_menu.on_theme_changed()
        if getattr(self, "link_bar", None) is not None:      # made later in __init__
            self.link_bar.on_theme_changed()
        # "outline", not the fainter divider colour: that one is near-black
        # in Resolve and all but vanishes on Modern's gradient backdrop.
        self.panes.set_line_colors(tokens["outline"], tokens["primary"])
        radius_px = pane_radius(theme)
        self.main_pane.set_radius(radius_px)
        self.side_pane.set_radius(radius_px)
        self._side_tint.set_tint(side_pane_tint(
            tokens, self.shared_settings.get("split_tint", DEFAULT_SIDE_PANE_TINT)), radius_px)
        for page in self.pages.values():
            page.on_theme_changed()

    def _relayout_after_theme_change(self):
        """Recompute every widget's size after a stylesheet swap.

        A theme can change the font, and Qt does not invalidate cached size
        hints when a stylesheet does that - widgets keep the width they were
        given under the old metrics and clip the new text. Verdana is about
        25% wider than Segoe UI at the same pixel size, which is enough to
        turn "Change..." into "hange." on a dialog that was already open.
        """
        for widget in self.app.allWidgets():
            widget.updateGeometry()
        for window in self.app.topLevelWidgets():
            layout = window.layout()
            if layout is not None:
                layout.invalidate()
                layout.activate()
            # Grow open dialogs to fit; never resize the main window, whose
            # size is the user's own choice.
            if window is not self and window.isVisible():
                window.adjustSize()

    def apply_stay_on_top(self, enabled):
        """Buddy kept over Resolve, or not - and the windows Buddy has open
        go with it. Settings is open when this changes: left as it was, the
        modal dialog sat under the now on-top Buddy, where it couldn't be
        seen and refused every click on Buddy. Windows Buddy opens while on
        top are put on top with it by Windows; on the way back down they're
        taken off it too. A window with its own pin (the mini palette) keeps
        it. The flags go on the windows as they are (QWindow.setFlags),
        not through setWindowFlag, which hides and shows Buddy."""
        enabled = bool(enabled)
        handle = self.windowHandle()
        if handle is None:                    # not shown yet: the flag for when it is
            self.setWindowFlag(Qt.WindowStaysOnTopHint, enabled)
            return
        if bool(self.windowFlags() & Qt.WindowStaysOnTopHint) == enabled:
            return
        owned = [w for w in self.app.topLevelWidgets()
                 if w is not self and w.isVisible() and w.windowHandle() is not None
                 and w.parentWidget() is not None and w.parentWidget().window() is self]
        for window in owned:
            window.windowHandle().setTransientParent(handle)   # kept with Buddy when its flags change
        for window in [self] + owned:
            ours = window is self or window.property("buddy_on_top")
            if window is not self and not ours and window.windowFlags() & Qt.WindowStaysOnTopHint:
                continue                      # pinned on top by its own choice
            flags = window.windowFlags()
            if bool(flags & Qt.WindowStaysOnTopHint) != enabled:
                # ^, not & ~: PySide's ~ on the flag loses the bits it
                # doesn't know - WindowCloseButtonHint among them, which
                # greyed out Buddy's X.
                flags ^= Qt.WindowStaysOnTopHint
            if not enabled and window is not self:
                # Windows put it on top with Buddy behind Qt's back: Qt
                # must see a change to take it off again.
                window.windowHandle().setFlags(flags | Qt.WindowStaysOnTopHint)
            window.overrideWindowFlags(flags)
            window.windowHandle().setFlags(flags)
            if window is not self:
                window.setProperty("buddy_on_top", enabled)
        for window in owned:
            window.raise_()
        QTimer.singleShot(0, lambda: [w.raise_() for w in owned if w.isVisible()])

    # ------------------------------------------------------------ tray --
    # Buddy itself owns tray/background-survival behavior at the shell
    # level, not per-tool - see pages/time_tracker/page.py's own module
    # docstring for why: a background tool like Time Tracker needs to keep
    # polling/recording even with the window closed, and closing one page's
    # view was never a reason for the other eleven tools to stop being
    # reachable either.
    def _setup_tray_icon(self):
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return  # rare, but don't crash the app over a missing tray

        self.tray_icon = QSystemTrayIcon(self)
        # An icon before show() below - apply_theme() (right after this)
        # repaints it, but showing an icon-less tray icon first makes Qt warn
        # "QSystemTrayIcon::setVisible: No Icon set" on every launch.
        self.tray_icon.setIcon(_generate_window_icon(self.theme_tokens()["primary"]))
        self.tray_icon.setToolTip("Buddy")
        self.tray_icon.activated.connect(self._handle_tray_activated)

        menu = QMenu()
        self.tray_show_action = QAction(tr("Hide window"), menu)
        self.tray_show_action.triggered.connect(self._toggle_window_visible)
        menu.addAction(self.tray_show_action)

        menu.addSeparator()
        self.tray_quit_action = QAction(tr("Quit"), menu)
        self.tray_quit_action.triggered.connect(self._quit_app)
        menu.addAction(self.tray_quit_action)

        self.tray_icon.setContextMenu(menu)
        self.tray_icon.show()

    def _handle_tray_activated(self, reason):
        # Trigger = a single left-click on Windows; double-click also fires
        # Trigger there (Windows doesn't distinguish tray double-clicks the
        # way DoubleClick suggests), so this alone covers the normal click.
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self._toggle_window_visible()

    def _toggle_window_visible(self):
        # A minimised window still counts as visible to Qt - hiding it on
        # that click would leave the user no way back but a second click.
        if self.isVisible() and not self.isMinimized():
            self.hide()
            self._update_tray_show_action()
        else:
            self.bring_to_front()

    def bring_to_front(self):
        """Shows, un-minimises and focuses the window. Clearing only the
        minimised flag (not showNormal()) keeps a maximised window maximised.
        Also used by core/single_instance.py when Buddy is launched again."""
        self.setWindowState(self.windowState() & ~Qt.WindowMinimized)
        self.show()
        self.raise_()
        self.activateWindow()
        self._update_tray_show_action()

    # ------------------------------------------------------ announcements --
    def _network_server_url(self) -> str:
        # Buddy Network's own address setting, so a test server is used for both.
        page = self.pages.get("buddy_network")
        url = page.settings.get("server_url") if page is not None else None
        return url or DEFAULT_SERVER_URL

    def open_announcements(self):
        seen = self.shared_settings.get(SEEN_KEY, 0)
        dialog = AnnouncementsDialog(self, self.announcements.items, seen)
        dialog.exec()
        dialog.deleteLater()
        self.announcements.mark_seen()

    def set_announcements_enabled(self, on: bool):
        """Settings' "Show announcements from Buddy" checkbox."""
        self.announcements.set_enabled(on)

    def check_announcements_now(self):
        """Buddy Network's Admin panel, right after the owner posts one."""
        self.announcements.check_now()

    # ------------------------------------------------------------ updates --
    def open_update(self):
        """The header's Update button: the version on offer - or, once one is
        in place, restarting into it."""
        state = self.updates.header_state()
        if state is None:
            return
        if state["kind"] == "restart":
            return self._offer_restart(f"Buddy {state['version']} is in place. Restart Buddy now to start using it?")
        offer = self.updates.offer()
        version, current = offer["version"], self.updates.current
        if offer["missing"]:
            if confirm(self, "Update Buddy",
                       f"Buddy {version} is out, but it needs the installer this time: it adds "
                       f"{', '.join(offer['missing'])}, which Buddy can't install while it's running.\n\n"
                       f"Open the download page?", ok="Open the download page", cancel="Later"):
                QDesktopServices.openUrl(QUrl(offer["page"]))
            return
        size = max(1, round(offer["size"] / 1_000_000))
        # Each sentence translated on its own, the release notes (English, a
        # line each) between them as they are: translating the whole text as
        # one would run the notes' lines together.
        parts = [tr(f"Buddy {version} is ready – you have {current}.")]
        if offer["notes"]:
            parts.append(tr("What's new:") + "\n" + offer["notes"])
        parts.append(tr(f"It's a {size} MB download from GitHub, then Buddy restarts. Your settings and work "
                        f"stay as they are, and Settings can roll it back."))
        if confirm(self, "Update Buddy", "\n\n".join(parts), ok="Update now", cancel="Later"):
            self.set_busy(True, f"Downloading Buddy {version}…")
            self.updates.download_and_install()

    def _on_update_installed(self, version):
        self.set_busy(False)
        self._offer_restart(f"Buddy {version} is installed. Restart Buddy now to start using it?")

    def _on_update_failed(self, why):
        self.set_busy(False)
        alert(self, "Update didn't finish",
              f"{why}\n\nNothing was changed – Buddy {self.updates.current} is still the one installed.")

    def _offer_restart(self, text, parent=None):
        if not updater.CAN_RELAUNCH:
            # macOS: reopened from Resolve's Scripts menu (core/updater.py).
            if confirm(parent or self, "Restart Buddy",
                       f"{tr(text)}\n\n{tr('Buddy quits, and you open it again from Workspace > Scripts > Buddy.')}",
                       ok="Quit Buddy", cancel="Later"):
                self._quit_app()
            return
        if confirm(parent or self, "Restart Buddy", text, ok="Restart now", cancel="Later"):
            self.restart_buddy(parent)

    def restart_buddy(self, parent=None):
        """Quits and starts again (core/updater.py) - or, if there's no Python
        to start it with, says how."""
        if not self.confirm_quit_while_working(parent):
            return
        if updater.relaunch_after_quit(self.updates.launcher_path() or updater.scripts_dir() / updater.LAUNCHER_NAME):
            self._quit_app(confirmed=True)
        else:
            alert(parent or self, "Restart Buddy",
                  "Quit Buddy (its tray icon › Quit) and open it again from Workspace > Scripts > Buddy.")

    def restore_backup(self, path, parent=None):
        """Settings' "Restore from a backup…": the backup staged, then Buddy
        restarts to put it in place (core/backup.py apply_pending)."""
        try:
            manifest = backup.read_manifest(path)
        except backup.BackupError as exc:
            return alert(parent or self, "Restore", str(exc))
        made = tr("Made {made} on {computer}, by Buddy {version}.").format(
            made=manifest.get("made") or "?", computer=manifest.get("computer") or "?",
            version=manifest.get("version") or "?")
        if not confirm(parent or self, "Restore this backup?",
                       made + "\n\n" + tr("Its settings and data replace what's here now. Buddy restarts to put them in place – "
                          "what's here now is kept as before-restore.zip in Buddy's folder first."),
                       ok="Restore and restart", cancel="Cancel", size=(460, 260)):
            return
        try:
            backup.stage_restore(path, backup.tool_ids(self.registry))
        except (backup.BackupError, OSError) as exc:
            return alert(parent or self, "Restore", str(exc))
        refresh_open("shell")
        if not updater.CAN_RELAUNCH:
            if confirm(parent or self, "Restore",
                       tr("Buddy quits, and you open it again from Workspace > Scripts > Buddy – the backup goes "
                          "in as it starts."), ok="Quit Buddy", cancel="Later"):
                self._quit_app()
            return
        self.restart_buddy(parent)

    def show_restored(self, restored):
        """After a restore at start (app/main.py): what came back."""
        if restored.get("error"):
            text = tr("The backup could not be put back: {error}").format(error=restored["error"])
        else:
            m = restored.get("manifest") or {}
            text = tr("Restored the backup made {made} – {files} files. What was here before is in "
                      "before-restore.zip in Buddy's folder.").format(made=m.get("made", ""),
                                                                       files=restored.get("files", 0))
            if restored.get("failed"):
                text += "\n\n" + tr("These couldn't be written:") + "\n" + "\n".join(restored["failed"][:10])
        QTimer.singleShot(800, lambda: alert(self, "Restore", text))

    def set_updates_enabled(self, on: bool):
        """Settings' "Check for Buddy updates" checkbox."""
        self.updates.set_enabled(on)

    def check_updates_now(self, parent):
        """Settings' "Check for updates now"."""
        def answered(error):
            if error:
                alert(parent, "Check for updates", f"Couldn't check for updates: {error}")
            elif self.updates.header_state() is not None:
                self.open_update()
            else:
                alert(parent, "Check for updates", f"Buddy {self.updates.current} is the latest version.")
        self.updates.check_now(answered)

    def roll_back_update(self, parent):
        """Settings' "Roll back to …": the version the last update replaced."""
        previous = self.updates.previous()
        if not previous or not confirm(
                parent, "Roll back",
                f"Go back to Buddy {previous}? The version you have now won't be offered again until you "
                f"check for updates.", ok=f"Roll back to {previous}", cancel="Cancel"):
            return
        try:
            version = self.updates.roll_back()
        except OSError as exc:
            return alert(parent, "Roll back", f"Couldn't roll back: {exc}")
        self._offer_restart(f"Buddy {version} is back in place. Restart Buddy now to go back to it?", parent)

    # --------------------------------------------------------- bug report --
    def open_bug_report(self):
        """The bug button in the header or the taskbar (core/bug_report.py)."""
        dialog = BugReportDialog(self)
        dialog.exec()
        dialog.deleteLater()   # a child of this window: freed, like Settings

    def network_server_url(self) -> str:
        return self._network_server_url()

    def network_connection(self):
        """(client, me): Buddy Network's connection while it's signed in with
        a name - a bug report goes over it, saying who sent it - else (None, None)."""
        page = self.pages.get("buddy_network")
        client, me = getattr(page, "client", None), getattr(page, "me", None)
        if client is not None and client.state == "online" and me and me.get("name"):
            return client, me
        return None, None

    def pages_on_screen(self) -> list:
        """The tools in view: the one in front - and in dual view, the one beside it."""
        if self._layout == "desktop":
            front = self.desktop.front()
            return [self.pages[front]] if front in self.pages else []
        shown = [self.stack.front()]
        if self._split_on and self._side_tool_id in self.pages:
            shown.append(self.pages[self._side_tool_id])
        return [page for page in shown if getattr(page, "display_name", None)]

    def notify(self, title: str, message: str):
        """A tray balloon (Windows notification) - see ShellHost in pages/base.py."""
        if self.tray_icon is not None:
            self.tray_icon.showMessage(tr(title), tr(message), QSystemTrayIcon.Information, 5000)

    def _update_tray_show_action(self):
        if self.tray_icon is not None:
            visible = self.isVisible() and not self.isMinimized()
            self.tray_show_action.setText(tr("Hide window" if visible else "Show window"))

    def _on_language_changed(self, _language=None):
        """Settings' Language: the web views redraw themselves
        (core/web_page.py); the tray menu is Qt's."""
        if self.tray_icon is not None:
            self._update_tray_show_action()
            self.tray_quit_action.setText(tr("Quit"))

    if sys.platform == "win32":
        def nativeEvent(self, event_type, message):
            refresh = getattr(self, "_display_refresh", None)
            if refresh is not None and event_type == b"windows_generic_MSG":
                refresh.observe(message)
            return False, 0                 # let Qt handle the original message

    def hideEvent(self, event):
        if self._display_refresh is not None:
            self._display_refresh.detach()
        super().hideEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        if self._display_refresh is not None:
            self._display_refresh.attach()
        # A new install's tour (core/onboarding.py): when the window first
        # shows - at the start, or from the tray after starting hidden.
        if not getattr(self, "_tour_offered", True) and self.shared_settings.get(onboarding.TOUR_KEY, False):
            self._tour_offered = True
            QTimer.singleShot(onboarding.TOUR_DELAY_MS, self, lambda: self.start_tour(welcome=True))

    # ------------------------------------------------------------ tour --
    def start_tour(self, welcome=False, waited=0):
        """The tour over this window (core/onboarding.py) - on its welcome
        card for a new install, straight to the first step from Settings.
        It waits for the header and rail to have loaded, and for any
        dialog in front to go."""
        if self._tour is not None or self._layout != "panes":
            return
        modal = QApplication.activeModalWidget() is not None
        on_screen = self.isVisible() and not self.isMinimized()
        loaded = self.header._ready and self.rail._ready
        if modal or not on_screen or not loaded:
            # On screen it waits as long as the header and rail take to load
            # (onboarding.LOAD_WAIT_MS); put away, only a while - then it's
            # offered when the window is next shown.
            limit = onboarding.LOAD_WAIT_MS if on_screen else onboarding.READY_WAIT_MS
            if modal or waited < limit:
                QTimer.singleShot(onboarding.READY_POLL_MS, self,
                                  lambda: self.start_tour(welcome, waited + onboarding.READY_POLL_MS))
            elif welcome:
                self._tour_offered = False
            return
        if not welcome:
            self.end_tour_offer()               # taken from Settings: no welcome card at the next start
        ask = "manual_chat" in nav_layout.visible_tool_ids(self.nav_layout)
        tray = None
        if self.tray_icon is not None and self.shared_settings.get("keep_running_in_tray", True):
            tray = "mac" if sys.platform == "darwin" else "win"
        steps = onboarding.tour_steps(ask=ask, more=len(self.more_tool_ids()), tray=tray)
        self._tour = onboarding.TourView(self, steps, start=0 if welcome else 1)

    def end_tour_offer(self):
        """Taken, or Don't show this again: not offered at start-up again."""
        if self.shared_settings.get(onboarding.TOUR_KEY, False):
            self.shared_settings[onboarding.TOUR_KEY] = False
            self.shared_settings.save()

    def close_tour(self):
        tour, self._tour = self._tour, None
        if tour is not None:
            tour.finish()
            self.activateWindow()

    def changeEvent(self, event):
        # Minimising/restoring from the taskbar changes what the tray's
        # Show/Hide entry should say.
        if event.type() == QEvent.WindowStateChange:
            self._update_tray_show_action()
        elif event.type() == QEvent.ActivationChange and getattr(self, "header", None) is not None:
            self.push_header()
            if self.isActiveWindow():
                # Back from Resolve, where another timeline may have been opened.
                self.refresh_resolve_status()
        super().changeEvent(event)

    def _quit_app(self, confirmed=False):
        """The one real, full shutdown path - used by the tray menu's own
        Quit action. self.close() re-enters closeEvent below, which (since
        _quitting is now True) skips the minimize-to-tray branch, gives
        every page a chance to flush background state via on_app_quitting(),
        and accepts the close - this then calls app.quit() itself. A tool
        at work (ToolPage.working_on) asks first, unless that was asked already."""
        if not confirmed and not self.confirm_quit_while_working():
            return
        self._quitting = True
        self._begin_quit()
        self.close()
        self.app.quit()

    def closeEvent(self, event):
        # With a tray icon AND "keep running in tray" on, the window's own
        # [X] should minimize to tray (background tools like Time Tracker
        # keep running - their own timers are independent of window
        # visibility) rather than quit the whole app. Bypassed by
        # _quitting (the tray menu's own Quit action) and by the setting
        # itself being off, in which case the window's own [X] behaves like
        # a normal application's: it really quits.
        keep_in_tray = self.tray_icon is not None and self.shared_settings.get("keep_running_in_tray", True)
        if keep_in_tray and not self._quitting:
            event.ignore()
            self.hide()
            for dialog in SettingsDialog.on_screen():    # Settings goes with the window; the pet stays
                dialog.close()
            self._update_tray_show_action()
            if not self.shared_settings.get("_tray_notice_shown", False):
                self.tray_icon.showMessage(
                    tr("Still running"),
                    tr("Buddy is still running in the background. Click Buddy's icon in the menu bar "
                       "to reopen or quit.") if sys.platform == "darwin" else
                    tr("Buddy is still running in the background. Right-click the tray icon to "
                       "reopen or quit."),
                    QSystemTrayIcon.Information, 5000,
                )
                self.shared_settings["_tray_notice_shown"] = True
                self.shared_settings.save()
            return

        if not self._quitting and not self.confirm_quit_while_working():
            event.ignore()              # the window's [X], really quitting: a tool at work asks first
            return
        self._begin_quit()
        self._notify_pages_quitting()
        event.accept()

        if not self._quitting:
            # Reached via the window's own [X] with "keep running in tray"
            # OFF (or no tray icon at all) - not via _quit_app(), which
            # already calls app.quit() itself right after self.close()
            # returns. quitOnLastWindowClosed(False) means Qt won't do
            # this automatically once a tray icon exists, so it has to
            # happen explicitly here instead.
            self.app.quit()

    def _begin_quit(self):
        """Quitting for real: out of sight at once - the window and the tray
        icon, so nothing is left on screen that no longer answers while the
        pages flush - and the single-instance pipe let go, so opening Buddy
        again from Resolve's Scripts menu starts a new one rather than
        knocking on this one. The watchdog (core/quitting.py) sees that the
        process really ends."""
        if self._quit_begun:
            return
        self._quit_begun = True
        quitting.begin("closing" if not self._quitting else "quitting")
        self.hide()
        for dialog in SettingsDialog.on_screen():
            dialog.close()
        if self.tray_icon is not None:
            self.tray_icon.hide()
        server = getattr(self, "_single_instance_server", None)
        if server is not None:
            server.stop()

    def _notify_pages_quitting(self):
        """Calls every page's on_app_quitting() - at most once per run, since
        a normal quit goes through closeEvent AND aboutToQuit, and a session
        end through commitDataRequest AND aboutToQuit. One page raising must
        not stop the rest from flushing."""
        if self._pages_told_quitting:
            return
        self._pages_told_quitting = True
        for page in [*self.pages.values(), *getattr(self, "extras", [])]:
            try:
                page.on_app_quitting()
            except Exception:
                traceback.print_exc()

    def _on_commit_data_request(self, _session_manager):
        # Windows is logging off/shutting down. Flush now rather than
        # waiting for aboutToQuit: the process may be ended before the
        # event loop ever gets that far.
        self._notify_pages_quitting()

    # ------------------------------------------------------------ UI --
    def _init_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        self._root = root
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(16)

        self.header_slot = QWidget()
        self.header_slot.setFixedHeight(64)
        root.addWidget(self.header_slot)
        self.header = HeaderView(self, self.header_slot)
        if self._display_refresh is not None:
            self.header.view.loadFinished.connect(self._display_refresh.header_loaded)

        body = QHBoxLayout()
        body.setSpacing(16)

        self.rail = RailView(self)

        # The rail's tool on the left; in dual view, a second one on the
        # right (side_stack). A page lives in whichever stack shows it and
        # moves between them as the choice changes (_place_page); every
        # page not on show waits in the left-hand stack.
        self.stack = _PaneStack()
        self.side_stack = _PaneStack()

        # Every page is built, visible in the rail or not - hiding a tab
        # must not stop a background tool (Time Tracker) from running.
        for _category, page_cls in self.registry:
            page = page_cls(self)
            self.pages[page_cls.tool_id] = page
            self.stack.addWidget(page)

        self.panes = _PaneSplitter(Qt.Horizontal)
        self.panes.setObjectName("paneSplitter")   # never a card itself (theme._pane_rules)
        self.panes.setChildrenCollapsible(False)
        self.panes.setHandleWidth(PANE_GAP)
        self.panes.splitterMoved.connect(self._on_divider_dragged)
        self.main_pane = self._pane_scroller(self.stack)
        self.panes.addWidget(self.main_pane)
        self.side_pane = self._pane_scroller(self.side_stack)
        self.panes.addWidget(self.side_pane)
        self.side_pane.setVisible(False)
        self._side_tint = _TintOverlay(self.side_pane)

        # The desktop layout's desk (a theme with "layout": "desktop"): the
        # same pages, in floating windows. Hidden under every other theme.
        self.desktop = DesktopArea(
            central, self.pages, {tid: page.display_name for tid, page in self.pages.items()},
            self._stash_page, self._on_desk_changed)
        self.desktop.load(self.shared_settings.get(desktop_layout.SETTINGS_KEY))
        self._desk_save_timer = QTimer(self, singleShot=True, interval=500)
        self._desk_save_timer.timeout.connect(self._save_desk)

        self._current_tool_id = None
        self.rebuild_nav()
        body.addWidget(self.rail)
        # The width cap goes on a plain holder, not the splitter itself:
        # Qt's stylesheet polish resets a QSplitter's maximum width on
        # show and on every theme change.
        self._panes_holder = QWidget()
        holder_layout = QHBoxLayout(self._panes_holder)
        holder_layout.setContentsMargins(0, 0, 0, 0)
        holder_layout.addWidget(self.panes)
        body.addWidget(self._panes_holder, stretch=1)
        # The desk has no width cap: windows are the user's to place.
        body.addWidget(self.desktop, stretch=1)
        # In dual view, whatever is left past the panes' cap stays empty, on the right.
        body.addStretch(0)
        root.addLayout(body, stretch=1)
        # The desktop layout's taskbar, in place of the header and the rail;
        # its popup menu is made the first time the desktop is.
        self.pins = desktop_layout.load_pins(self.shared_settings.get(desktop_layout.PINS_KEY), set(self.pages))
        self.taskbar = TaskbarView(self)
        root.addWidget(self.taskbar)
        self.taskbar.hide()
        self.desk_menu = None
        # The link bar (core/link_bar.py): the user's own links, along the
        # bottom - the top under the desktop layout. Off until it's asked
        # for, and only made then.
        self.links = link_bar.load_links(self.shared_settings.get(link_bar.LINKS_KEY))
        self.link_bar = None
        if self.shared_settings.get(link_bar.SHOW_KEY, False):
            self.set_link_bar_visible(True)
        self._fit_panes()

        # Before the first switch_tool() below, which calls the starting
        # page's on_shown() - a page is entitled to use host.set_busy()
        # there (pages/base.py documents it), and the overlay has to exist
        # by then or the very first page in the registry crashes the app.
        self.busy_overlay = BusyOverlay(central)
        # Tools out of sight a while give their memory back (core/tool_memory.py).
        self.tool_memory = ToolMemory(self)
        # Native, so it can cover the desktop layout's native tool windows.
        self.busy_overlay.setAttribute(Qt.WA_DontCreateNativeAncestors, True)
        self.busy_overlay.setAttribute(Qt.WA_NativeWindow, True)

        first = sf.start_tool(self.shared_settings, nav_layout.visible_tool_ids(self.nav_layout))
        if first is not None:
            self.switch_tool(first)
        if self.shared_settings.get("split_view", False):
            self.set_split_view(True)

    @staticmethod
    def _pane_scroller(stack):
        """Wraps a pane's stack so a page squeezed below its own minimum
        size (two wide tools side by side on a small screen) scrolls
        instead of pushing the window past the edge of the monitor."""
        scroller = _PaneCard()
        # Each pane is a card of its own (theme._pane_rules).
        scroller.setObjectName("paneCard")
        scroller.setWidgetResizable(True)
        scroller.setFrameShape(QFrame.NoFrame)
        scroller.setWidget(stack)
        return scroller

    # ------------------------------------------------------------ dual view --
    def set_split_view(self, on):
        """The header's dual-view toggle. Remembered across launches, and
        so is the tool last picked for the right-hand side."""
        on = bool(on)
        if on != self.shared_settings.get("split_view", False):
            self.shared_settings["split_view"] = on
            self.shared_settings.save()
        self._split_on = on
        self._show_side(self.shared_settings.get("split_tool") if on else None)
        self.side_pane.setVisible(on)
        self._fit_panes()
        if on:
            # Even halves each time it opens, not wherever the divider was
            # last dragged to. Balanced once the new page has been laid
            # out, since its size isn't final until then.
            self._split_ratio = 0.5
            self._balance_panes()
            QTimer.singleShot(0, self._balance_panes)

    def _on_divider_dragged(self, _pos, _index):
        left, right = self.panes.sizes()
        if left + right > 0:
            self._split_ratio = left / (left + right)

    def _balance_panes(self):
        """Puts the divider where the user last dragged it (halfway by
        default), moved just enough that neither tool is narrower than it
        needs - Time Tracker won't fit in half a 1920 screen - when the
        other side has the room to give. When both can't fit, the squeezed
        side scrolls."""
        if not self._split_on:
            return
        left, right = self.panes.sizes()
        total = left + right
        if total <= 0:
            return
        want = round(total * self._split_ratio)
        need_left = self.stack.minimumSizeHint().width()
        need_right = self.side_stack.minimumSizeHint().width()
        if need_left + need_right <= total:
            want = max(need_left, min(want, total - need_right))
        if want != left:
            self.panes.setSizes([want, total - want])

    def side_choices(self):
        """Tools that can go on the right: every tool in the rail except
        the one already on the left."""
        if not self._split_on:
            return []
        return [tid for tid in nav_layout.visible_tool_ids(self.nav_layout)
                if tid != self._current_tool_id]

    def _place_page(self, page, stack):
        """Moves a page into `stack` if it isn't there already. Pages keep
        running while they move - only their parent changes."""
        if stack.indexOf(page) >= 0:
            return
        other = self.side_stack if stack is self.stack else self.stack
        other.removeWidget(page)
        stack.addWidget(page)

    def _show_side(self, tool_id, remember=True):
        """Puts `tool_id` on the right (falling back to the first choice),
        or empties the right side when dual view is off."""
        choices = self.side_choices()
        if tool_id not in choices and (remember or tool_id not in self.pages):
            tool_id = choices[0] if choices else None
        for i in reversed(range(self.side_stack.count())):
            page = self.side_stack.widget(i)
            if tool_id is None or page is not self.pages[tool_id]:
                self._place_page(page, self.stack)
        self._side_tool_id = tool_id
        if tool_id is not None:
            page = self.pages[tool_id]
            # on_shown() only when it's newly on show: switching the left
            # side mustn't make the right side refresh every time too.
            newly_shown = self.side_stack.indexOf(page) < 0
            self._place_page(page, self.side_stack)
            self.side_stack.setCurrentWidget(page)
            if remember and tool_id != self.shared_settings.get("split_tool"):
                self.shared_settings["split_tool"] = tool_id
                self.shared_settings.save()
            if newly_shown:
                page.on_shown()
        self.push_header()
        self._balance_panes()

    def _fit_panes(self):
        """One tool: the whole width. Dual view: two capped panes."""
        self._panes_holder.setMaximumWidth(2 * PANE_MAX_WIDTH + PANE_GAP if self._split_on else QWIDGETSIZE_MAX)

    # ------------------------------------------------------------ desktop --
    def _apply_layout(self, mode):
        """Swap between the panes and the desktop's floating windows when
        the theme changes which it wants. Pages only change parent - every
        tool keeps running - and each layout comes back as it was left."""
        if mode == self._layout:
            return
        self._layout = mode
        if mode == "desktop":
            if self._split_on:
                # Off for now, not forgotten: the setting stays for the panes.
                self._split_on = False
                self._show_side(None)
                self.side_pane.setVisible(False)
                self._fit_panes()
            self._panes_holder.hide()
            # The whole window is the desk, with the taskbar along the bottom.
            self.header_slot.hide()
            self.header.hide()
            self.rail.hide()
            self._root.setContentsMargins(0, 0, 0, 0)
            self._root.setSpacing(0)
            self.taskbar.show()
            if self.desk_menu is None:
                self.desk_menu = DeskMenu(self)
            self.desktop.show_desk(self._current_tool_id)
        else:
            self.taskbar.hide()
            if self.desk_menu is not None:
                self.desk_menu.hide()
            self._root.setContentsMargins(16, 16, 16, 16)
            self._root.setSpacing(16)
            self.header_slot.show()
            self.header.show()
            self.header.place()
            self.rail.show()
            front = self.desktop.front()
            self.desktop.release_all()
            self._panes_holder.show()
            visible = nav_layout.visible_tool_ids(self.nav_layout)
            tool_id = next((t for t in (front, self._current_tool_id) if t in visible),
                           visible[0] if visible else None)
            if tool_id is not None:
                self.switch_tool(tool_id)
            if self.shared_settings.get("split_view", False):
                self.set_split_view(True)
        self._place_link_bar()
        self.push_header()
        self.push_rail()
        self.push_taskbar()

    def _stash_page(self, page):
        """A page whose window closed waits, still running, in the (hidden)
        left-hand stack - where every page not on show lives."""
        if self.stack.indexOf(page) < 0:
            self.stack.addWidget(page)

    def _on_desk_changed(self, front_id):
        if front_id is not None:
            self._current_tool_id = front_id
        self.push_taskbar()
        self._desk_save_timer.start()

    def _save_desk(self):
        if not hasattr(self, "desktop"):
            return
        self._desk_save_timer.stop()
        data = self.desktop.state.to_dict()
        if data != self.shared_settings.get(desktop_layout.SETTINGS_KEY):
            self.shared_settings[desktop_layout.SETTINGS_KEY] = data
            self.shared_settings.save()

    def arrange_windows(self, how):
        """The taskbar's Cascade / Tile buttons - Tile applies the
        arrangement last chosen - or one picked from Tile's right-click menu
        (desktop_layout.PRESETS)."""
        if self._layout != "desktop":
            return
        if how in desktop_layout.PRESET_IDS:
            self.desktop.arrange(how)
        elif how == "tile":
            self.desktop.tile()
        elif how == "cascade":
            self.desktop.cascade()

    def open_arrange_menu(self, anchor):
        """Tile's right-click: the arrangements, each drawn as it would lay
        out the windows open now."""
        if self._layout != "desktop":
            return
        state = self.desktop.state
        count = max(2, min(6, len(state.open_ids())))
        unit = self.desktop.area()          # drawn for this desk: a grid depends on its shape
        if unit[0] < desktop_layout.MIN_DESK[0] or unit[1] < desktop_layout.MIN_DESK[1]:
            unit = (300, 200)
        items = []
        for preset, label in desktop_layout.PRESETS:
            drawn = [[x / unit[0], y / unit[1], w / unit[0], h / unit[1]]
                     for x, y, w, h in desktop_layout.cells(preset, count, unit)]
            items.append({"action": f"arrange:{preset}", "label": label, "cells": drawn,
                          "checked": preset == state.preset})
        items.append({"action": "arrange:cascade", "label": "Cascade"})
        self.desk_menu.popup("arrange", {
            "mode": "actions", "id": "", "title": "Arrange windows", "items": items,
            "note": "The window in front becomes the main one. Drag a window onto another to swap their places."},
            anchor)

    # ------------------------------------------------------------ taskbar --
    def push_taskbar(self):
        if not hasattr(self, "taskbar") or self._layout != "desktop":
            return
        visible = set(nav_layout.visible_tool_ids(self.nav_layout))
        front = self.desktop.front()
        items = []
        for tool_id, pinned in desktop_layout.taskbar_ids(self.pins, self.desktop.state, visible):
            state = self.desktop.window_state(tool_id) or "closed"
            items.append({
                "id": tool_id, "label": self.pages[tool_id].display_name, "state": state,
                "active": tool_id == front, "pinned": pinned,
                "color": self.desktop.window_color(tool_id) if state != "closed" else "transparent",
                "badge": self._badge(tool_id), "working": self._working(tool_id),
            })
        self.taskbar.show_state({
            "items": items, "connected": self.connected,
            "orb": self.announcements.unseen() if hasattr(self, "announcements") else False,
        })

    def task_clicked(self, tool_id):
        """A taskbar button: open, restore or bring forward - or minimise
        the window already in front, as Windows does."""
        if desktop_layout.task_click(self.desktop.state, tool_id) == "minimize":
            self.desktop.minimize(tool_id)
        else:
            self.switch_tool(tool_id)

    def _programs_state(self):
        """Every tool in the rail's order, grouped under its headings."""
        groups = [{"heading": "", "items": []}]
        for entry in self.nav_layout:
            if entry["type"] == nav_layout.DIVIDER:
                groups.append({"heading": entry["label"] or "", "items": []})
            elif entry["visible"]:
                tool_id = entry["id"]
                groups[-1]["items"].append({
                    "id": tool_id, "label": self.pages[tool_id].display_name,
                    "pinned": tool_id in self.pins,
                    "state": self.desktop.window_state(tool_id) or "closed",
                })
        return {"mode": "programs", "groups": [g for g in groups if g["items"]], "tools": self.search_tools()}

    def open_programs(self, anchor):
        self.desk_menu.popup("programs", self._programs_state(), anchor)

    def open_search(self, query, anchor):
        """The taskbar's Search box: Programs, searching for what was typed -
        or, already open, the typing carried on into it."""
        if self.desk_menu.isVisible() and self.desk_menu._kind == "programs":
            self.desk_menu.emit("query", {"q": query})
            return
        self.desk_menu.popup("programs", {**self._programs_state(), "query": query}, anchor)

    def search_tools(self):
        """What the tool search finds (core/tool_search.py)."""
        return tool_search.entries(self.registry, self.nav_layout)

    def can_open(self, tool_id):
        """A page of its own, or a tool on another page's tab (switch_tool)."""
        return tool_id in self.pages or any(tool_id in getattr(page, "SUB_TOOLS", ()) for page in self.pages.values())

    def open_task_menu(self, tool_id, anchor):
        state = self.desktop.window_state(tool_id)
        if state is None:
            items = [{"action": "open", "label": "Open"}]
        elif state == "min":
            items = [{"action": "open", "label": "Restore"}]
        else:
            maxed = self.desktop.state.windows[tool_id]["max"]
            items = [{"action": "minimize", "label": "Minimise"},
                     {"action": "max", "label": "Restore size" if maxed else "Maximise"}]
        pinned = tool_id in self.pins
        items.append({"action": "unpin" if pinned else "pin",
                      "label": "Unpin from taskbar" if pinned else "Pin to taskbar"})
        if self.has_settings(tool_id):
            items.append({"action": "settings", "label": "Settings…"})
        if state is not None:
            items.append({"action": "close", "label": "Close window", "danger": True})
        self.desk_menu.popup(f"task:{tool_id}", {"mode": "actions", "id": tool_id,
                                                 "title": self.pages[tool_id].display_name, "items": items}, anchor)

    def task_action(self, action, tool_id):
        """A pick from a taskbar button's menu."""
        if tool_id not in self.pages:
            return
        if action == "open":
            self.switch_tool(tool_id)
        elif action == "minimize":
            self.desktop.minimize(tool_id)
        elif action == "max":
            self.desktop.toggle_max(tool_id)
        elif action == "close":
            self.desktop.close(tool_id)
        elif action in ("pin", "unpin"):
            self.set_pinned(tool_id, action == "pin")
        elif action == "settings":
            self.open_settings(tool_id)

    def set_pinned(self, tool_id, on):
        """Pin a tool to the taskbar (at the end) or unpin it."""
        if on and tool_id not in self.pins:
            self.pins.append(tool_id)
        elif not on and tool_id in self.pins:
            self.pins.remove(tool_id)
        else:
            return
        self.shared_settings[desktop_layout.PINS_KEY] = list(self.pins)
        self.shared_settings.save()
        self.push_taskbar()
        if self.desk_menu is not None and self.desk_menu.isVisible() and self.desk_menu._kind == "programs":
            self.desk_menu.refresh(self._programs_state())

    # ------------------------------------------------------------ link bar --
    def set_link_bar_visible(self, on):
        """Settings > Window's "Show the link bar", and the bar's own Hide."""
        on = bool(on)
        if on != self.shared_settings.get(link_bar.SHOW_KEY, False):
            self.shared_settings[link_bar.SHOW_KEY] = on
            self.shared_settings.save()
        if on and self.link_bar is None:
            self.link_bar = LinkBarView(self)
            self._place_link_bar()
        if self.link_bar is not None:
            self.link_bar.setVisible(on)

    def _place_link_bar(self):
        """Last in the window, under everything - or first, above the desk,
        under the desktop layout (its taskbar has the bottom)."""
        bar = self.link_bar
        if bar is None:
            return
        self._root.removeWidget(bar)
        if link_bar.placement(self._layout) == "top":
            self._root.insertWidget(0, bar)
        else:
            self._root.addWidget(bar)
        self.push_link_bar()

    def push_link_bar(self):
        if self.link_bar is not None:
            self.link_bar.show_state({"links": link_bar.view_items(self.links),
                                      "place": link_bar.placement(self._layout)})

    def _save_links(self):
        self.shared_settings[link_bar.LINKS_KEY] = [dict(link) for link in self.links]
        self.shared_settings.save()
        self.push_link_bar()

    def open_link(self, index, where=None):
        """A link clicked: a web page in the user's browser or Buddy's Web tab
        (`where`, or the bar's setting), a file or folder on this PC."""
        if not 0 <= index < len(self.links):
            return
        address = self.links[index]["url"]
        if not link_bar.is_path(address) and (where or link_bar.opens_in(self.shared_settings)) == "buddy" \
                and self.has_browser():
            self.switch_tool("web")
            self.pages["web"].open_tab(address)
            return
        url = QUrl.fromLocalFile(address) if link_bar.is_path(address) else QUrl(address)
        if not QDesktopServices.openUrl(url):
            alert(self, "Couldn't open the link",
                  f"Nothing opened '{address}'. If it's a file or folder, check it's still there.")

    def add_link(self, address=""):
        """The bar's +, or one link dropped on it: name it, then it goes
        on the end."""
        if len(self.links) >= link_bar.MAX_LINKS:
            alert(self, "Link bar", f"The link bar holds up to {link_bar.MAX_LINKS} links.")
            return
        dialog = LinkDialog(self, {"name": "", "url": address} if address else None)
        if dialog.exec() and dialog.link is not None:
            self.links.append(dialog.link)
            self._save_links()
        dialog.deleteLater()

    def edit_link(self, index):
        if not 0 <= index < len(self.links):
            return
        dialog = LinkDialog(self, self.links[index], editing=True)
        if dialog.exec() and dialog.link is not None and index < len(self.links):
            self.links[index] = dialog.link
            self._save_links()
        dialog.deleteLater()

    def peek_link(self, index):
        """A folder link's contents, in a small window of its own beside
        Resolve (core/link_peek_web.py)."""
        if 0 <= index < len(self.links) and os.path.isdir(self.links[index]["url"]):
            FolderPeek(self, self.links[index]["url"], self.links[index]["name"]).show()

    def preview_link(self, index):
        """A still picture of a web link's page (core/link_peek_web.py)."""
        if 0 <= index < len(self.links) and not link_bar.is_path(self.links[index]["url"]):
            PagePreview(self, self.links[index]["url"], self.links[index]["name"]).show()

    def remove_link(self, index):
        if 0 <= index < len(self.links):
            del self.links[index]
            self._save_links()

    def move_link(self, index, to):
        if link_bar.move(self.links, index, to):
            self._save_links()

    def drop_links(self, addresses):
        """Links dragged from a browser, files and folders from Explorer or the Finder:
        one is named first, several go straight on the end."""
        if len(addresses) == 1:
            self.add_link(addresses[0])
            return
        room = link_bar.MAX_LINKS - len(self.links)
        added = [link for link, _why in (link_bar.make_link("", a) for a in addresses) if link][:max(0, room)]
        if added:
            self.links.extend(added)
            self._save_links()

    def has_browser(self):
        """True if the Web tab is the real browser (not a placeholder)."""
        return hasattr(self.pages.get("web"), "open_tab")

    def open_link_menu(self, index):
        """A link's right-click menu (index -1: the bar itself)."""
        menu = QMenu(self)
        if 0 <= index < len(self.links):
            menu.addAction(tr("Open")).triggered.connect(lambda: self.open_link(index))
            address = self.links[index]["url"]
            if not link_bar.is_path(address) and self.has_browser():
                if link_bar.opens_in(self.shared_settings) == "buddy":
                    menu.addAction(tr("Open in your browser")).triggered.connect(
                        lambda: self.open_link(index, "browser"))
                else:
                    menu.addAction(tr("Open in Buddy's Web tab")).triggered.connect(
                        lambda: self.open_link(index, "buddy"))
            if not link_bar.is_path(address):
                menu.addAction(tr("Preview")).triggered.connect(lambda: self.preview_link(index))
            elif os.path.isdir(address):
                menu.addAction(tr("Peek")).triggered.connect(lambda: self.peek_link(index))
            menu.addAction(tr("Edit…")).triggered.connect(lambda: self.edit_link(index))
            menu.addAction(tr("Remove")).triggered.connect(lambda: self.remove_link(index))
            menu.addSeparator()
        menu.addAction(tr("Add link…")).triggered.connect(lambda: self.add_link())
        menu.addAction(tr("Hide link bar")).triggered.connect(lambda: self.set_link_bar_visible(False))
        menu.exec(QCursor.pos())
        menu.deleteLater()

    # -------------------------------------------------------- web chrome --
    def push_header(self):
        self.header.show_state({
            "connected": self.connected,
            # The open project and timeline, once read (refresh_resolve_status).
            "where": getattr(self, "_resolve_status", None) if self.connected else None,
            # A tool's running timer (Time Tracker's), shown whatever tool is in front.
            "timer": ShellWindow._header_timer(self),
            "orb": self.announcements.unseen() if hasattr(self, "announcements") else False,
            "update": self.updates.header_state() if hasattr(self, "updates") else None,
            "split": self._split_on, "side": self._side_tool_id,
            "choices": [{"id": tid, "label": self.pages[tid].display_name} for tid in self.side_choices()],
            # Off-world's cursor blinks only while Buddy is in use: each blink
            # redraws the header, ~4% of a core for as long as Buddy runs.
            "active": self.isActiveWindow(),
        })
        # The desktop layout's taskbar shows the connection and the orb too.
        self.push_taskbar()

    def push_rail(self):
        items = []
        for entry in nav_layout.rail_rows(self.nav_layout):
            if entry["type"] == nav_layout.DIVIDER:
                items.append({"type": "heading", "label": entry["label"]} if entry["label"] else {"type": "line"})
            else:
                tool_id = entry["id"]
                items.append({"type": "tool", "id": tool_id, "label": self.pages[tool_id].display_name,
                              "active": tool_id == self._current_tool_id, "badge": self._badge(tool_id),
                              "working": self._working(tool_id)})
        self.rail.show_items(items, more=len(self.more_tool_ids()), tools=self.search_tools())

    def more_tool_ids(self):
        """Tools hidden from the rail that More tools can put back (a
        placeholder has nothing to add)."""
        return [tid for tid in nav_layout.hidden_tool_ids(self.nav_layout)
                if tid in self.pages and not self.pages[tid].is_placeholder]

    def open_more_tools(self):
        """The rail's More tools (core/more_tools.py)."""
        dialog = MoreToolsDialog(self)
        dialog.exec()
        if dialog.open_tool is not None:
            self.switch_tool(dialog.open_tool)
        elif dialog.organize:
            self.open_nav_organizer(self)

    def add_to_rail(self, tool_id):
        """More tools' Add: shown in the rail again, and saved."""
        layout = [dict(entry) for entry in self.nav_layout]
        if nav_layout.show_tool(layout, tool_id) == "":
            nav_layout.save(self.shared_settings, layout)
            self.rebuild_nav()

    def _badge(self, tool_id):
        try:
            return self.pages[tool_id].rail_badge()
        except Exception:  # noqa: BLE001 - a tool's bug never breaks the rail
            return None

    def _working(self, tool_id):
        """What the tool is busy with (ToolPage.working_on), in the user's
        language - or None."""
        try:
            what = self.pages[tool_id].working_on()
        except Exception:  # noqa: BLE001
            return None
        return tr(what) if what else None

    def _header_timer(self):
        """The first tool's header_status that has one: {"tool_id",
        "project", "seconds", "running", "away"}, or None."""
        for tool_id, page in getattr(self, "pages", {}).items():
            if getattr(page, "is_placeholder", False) or not hasattr(page, "header_status"):
                continue
            try:
                status = page.header_status()
            except Exception:  # noqa: BLE001 - a tool's bug never breaks the header
                status = None
            if isinstance(status, dict):
                return {"tool_id": tool_id, "project": str(status.get("project") or ""),
                        "seconds": int(status.get("seconds") or 0), "running": bool(status.get("running")),
                        "away": bool(status.get("away"))}
        return None

    def header_timer_action(self, action):
        """The header timer's buttons: "toggle" pauses or resumes it, "open"
        brings its tool to the front."""
        timer = ShellWindow._header_timer(self)
        if timer is None:
            return
        if action == "open":
            self.switch_tool(timer["tool_id"])
        elif action == "toggle":
            try:
                self.pages[timer["tool_id"]].header_action("toggle")
            except Exception:  # noqa: BLE001
                traceback.print_exc()
            now = ShellWindow._header_timer(self)
            self._timer_seen = (now["project"], now["running"], now["away"]) if now else None
            self.push_header()

    def _check_working(self):
        # The header's timer counts by itself between these looks (header.js):
        # it's sent again only when it starts, stops, pauses or changes project.
        timer = ShellWindow._header_timer(self)
        seen = (timer["project"], timer["running"], timer["away"]) if timer else None
        if seen != getattr(self, "_timer_seen", None):
            self._timer_seen = seen
            self.push_header()
        now = tuple((tool_id, self._working(tool_id)) for tool_id in getattr(self, "pages", {}))
        if now != self._working_seen:
            self._working_seen = now
            self.refresh_badges()

    def working_tools(self):
        """[(tool name, what it's doing)] for every tool at work right now."""
        out = []
        for tool_id, page in self.pages.items():
            what = self._working(tool_id)
            if what:
                out.append((tr(page.display_name or tool_id), what))
        # The busy overlay up is work too: a long Resolve job runs in the
        # reader's process behind it (core/busy_job.py), the UI thread free -
        # so Quit can be chosen meanwhile, and would stop it halfway.
        overlay = getattr(self, "busy_overlay", None)
        if not out and overlay is not None and overlay.isVisible():
            stack = getattr(self, "stack", None)
            page = stack.currentWidget() if stack is not None else None
            name = getattr(page, "display_name", None) or "Buddy"
            out.append((tr(name), tr(overlay.message)))
        return out

    def confirm_quit_while_working(self, parent=None):
        """True if nothing's at work, or they chose to quit anyway - a
        proxy render or a removal stopped halfway is work to do again."""
        busy = self.working_tools()
        if not busy:
            return True
        lines = "\n".join(f"•  {name} – {what}" for name, what in busy)
        text = (f"{tr('These are still working:')}\n\n{lines}\n\n"
                f"{tr('Quitting now stops them, and what they were doing is lost.')}")
        return confirm(parent or self, "Quit Buddy?", text, ok="Quit anyway", cancel="Keep working", danger=True,
                       size=(460, 240 + 22 * len(busy)))

    def refresh_badges(self):
        """A tool's mark beside its name changed (ToolPage.rail_badge)."""
        self.push_rail()
        self.push_taskbar()

    def badge_media(self, tool_id):
        """The pause / play button beside a tool's mark (ToolPage.rail_media)."""
        if tool_id in self.pages:
            self.pages[tool_id].rail_media()

    # ------------------------------------------------------------ nav rail --
    def rebuild_nav(self):
        """(Re)draw the rail from the saved layout (core/nav_layout.py).

        Pages are untouched - only buttons, headings and lines are replaced.
        If the page on screen just lost its button, the first visible tool
        takes over, so the rail and the page never disagree.
        """
        self.nav_layout = nav_layout.load(self.shared_settings, self.registry)
        self.push_rail()

        if self._layout == "desktop":
            # A tool taken out of the rail loses its window and its taskbar
            # button too.
            self.desktop.keep_only(set(nav_layout.visible_tool_ids(self.nav_layout)))
            self.push_taskbar()
            return
        if self._current_tool_id is not None:
            visible = nav_layout.visible_tool_ids(self.nav_layout)
            if self._current_tool_id not in visible and visible:
                self.switch_tool(visible[0])
        if self._split_on:
            # The right-hand tool may have just been hidden from the rail.
            self._show_side(self._side_tool_id)

    def open_nav_organizer(self, parent=None):
        """Settings > Window > Organize sidebar... - edits a copy, applies on
        Save only."""
        dialog = NavOrganizerDialog(
            parent or self,
            self.nav_layout,
            {tid: page.display_name for tid, page in self.pages.items()},
            self.theme_tokens(),
            placeholder_ids=[tid for tid, page in self.pages.items() if page.is_placeholder],
        )
        dialog.set_default(nav_layout.default_layout(self.registry))
        accepted, layout = dialog.exec(), dialog.result_layout
        dialog.deleteLater()
        if accepted and layout is not None:
            nav_layout.save(self.shared_settings, layout)
            self.rebuild_nav()

    def _center_on_screen(self):
        """Centre the window on the screen the pointer is currently on.

        Nothing persists Buddy's geometry, so without this the window
        manager decides where it opens - and on a machine that has had a
        second monitor attached that can be completely outside the current
        desktop. The title bar goes off-screen with it, so the window then
        can't be dragged back either.

        Also shrinks to fit a display smaller than the default 1180x760,
        lowering the minimum size when it has to: a minimum larger than the
        screen would put part of the window out of reach all over again.
        """
        screen = QApplication.screenAt(QCursor.pos()) or QApplication.primaryScreen()
        if screen is None:
            return
        available = screen.availableGeometry()

        width = min(self.width(), available.width())
        height = min(self.height(), available.height())
        if (width, height) != (self.width(), self.height()):
            self.setMinimumSize(min(self.minimumWidth(), width),
                                min(self.minimumHeight(), height))
            self.resize(width, height)

        frame = self.frameGeometry()
        frame.moveCenter(available.center())
        # Clamp instead of trusting moveCenter: a frame taller than the work
        # area would start above it, hiding the title bar off the top edge.
        x = max(available.left(), min(frame.left(), available.right() - width + 1))
        y = max(available.top(), min(frame.top(), available.bottom() - height + 1))
        self.move(x, y)

    def show_with_chat(self, tool_id, payload=None):
        """Use the live tool beside Ask without saving a different layout."""
        holder = self.pages.get(tool_id) or next(
            (p for p in self.pages.values() if tool_id in getattr(p, "SUB_TOOLS", ())), None)
        if holder is None or holder.is_placeholder or holder.tool_id == "manual_chat":
            return False
        if self._layout == "desktop" or self._current_tool_id != "manual_chat":
            return self.switch_tool(tool_id, payload)
        target = holder
        if tool_id != holder.tool_id:
            holder.show_tool(tool_id)
            target = next((p for p in holder.by_tab.values() if p.tool_id == tool_id), None)
        self._split_on = True
        self._show_side(holder.tool_id, remember=False)
        self.side_pane.setVisible(True)
        self._fit_panes()
        self._balance_panes()
        QTimer.singleShot(0, self._balance_panes)
        return self._hand_over(target, payload)

    def switch_tool(self, tool_id, payload=None):
        """Bring a tool to the front. With `payload` (a dict), the tool is
        handed it to start from once it's there - ToolPage.handoff, which
        only ever shows it. True when a payload was taken."""
        target = self.pages.get(tool_id)
        if tool_id not in self.pages:
            # A tool that's a tab on another page (Media Relink on Media
            # Manager): that page, on its tab.
            holder = next((page for page in self.pages.values()
                           if tool_id in getattr(page, "SUB_TOOLS", ())), None)
            if holder is None:
                return False
            holder.show_tool(tool_id)
            target = next((page for page in getattr(holder, "by_tab", {}).values()
                           if getattr(page, "tool_id", None) == tool_id), None)
            tool_id = holder.tool_id
        if sys.platform != "darwin":
            crash_log.trail("shown", tool_id)
        ShellWindow._remember_tool(self, tool_id)
        ShellWindow.refresh_resolve_status(self)
        if self._layout == "desktop":
            # Open its window, bring it back from minimised, or to the front.
            self._current_tool_id = tool_id
            self.desktop.open(tool_id)
            return ShellWindow._hand_over(target, payload)
        previous = self._current_tool_id
        page = self.pages[tool_id]
        # Picking the tool that's on the right (dual view) swaps the two
        # sides, rather than leaving the right side empty.
        swap = self._split_on and tool_id == self._side_tool_id and previous is not None
        self._place_page(page, self.stack)
        if swap:
            self.stack.setCurrentWidget(page)     # the old front page moves to the right at once
        else:
            self.stack.show_page(page)
        self._current_tool_id = tool_id
        self.push_rail()
        page.on_shown()
        if self._split_on:
            self._show_side(previous if swap else self._side_tool_id)
        return ShellWindow._hand_over(target, payload)

    @staticmethod
    def _hand_over(page, payload):
        if not payload or page is None or getattr(page, "is_placeholder", False):
            return False
        try:
            return bool(page.handoff(dict(payload)))
        except Exception:  # noqa: BLE001 - the tool is open either way
            traceback.print_exc()
            return False

    def _remember_tool(self, tool_id):
        """For "Open Buddy on: the tool you used last" (settings_form.start_tool)."""
        shared = getattr(self, "shared_settings", None)
        if shared is not None and shared.get(sf.LAST_TOOL_KEY) != tool_id:
            shared[sf.LAST_TOOL_KEY] = tool_id
            shared.save()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._balance_panes()
        if self.busy_overlay.isVisible():
            self.busy_overlay.setGeometry(self.centralWidget().rect())

    # ------------------------------------------------------------ connection --
    def _set_connected(self, connected):
        changed = connected != self.connected
        self.connected = connected
        if not connected:
            self._resolve_status = None
        self.push_header()
        if connected:
            self.refresh_resolve_status(force=True)     # also Reconnect: another project may be open
        if changed:
            for page in self.pages.values():
                page.on_connection_changed(connected)

    def refresh_resolve_status(self, force=False):
        """Read which project and timeline are open, for the header - on
        connecting (force), and on coming to a tool or back to Buddy. Asked of the Resolve reader's
        process, so a timeline playing never holds the window up; the
        header changes when the answer comes."""
        if not getattr(self, "connected", False) or getattr(self, "controller", None) is None:
            return
        if not hasattr(self, "_status_asked"):
            return                              # not a whole shell (a test's stand-in)
        now = time.monotonic()
        if not force and now - self._status_asked < STATUS_EVERY_S:
            return
        if self._status_calls is None:
            self._status_calls = ResolveCalls(self)
        if self._status_calls.busy():
            return
        self._status_asked = now
        controller = self.controller
        self._status_calls.call("resolve.status", {}, lambda: resolve_status.status(controller),
                                self._on_resolve_status)

    def _on_resolve_status(self, result, error):
        status = result if error is None and isinstance(result, dict) and self.connected else None
        if status != self._resolve_status:
            self._resolve_status = status
            self.push_header()

    def reconnect(self):
        """The header's Connect (Reconnect once connected)."""
        self._connect(silent=False)

    def _connect(self, silent=False):
        if self._connect_worker is not None:
            return  # already connecting; let it finish rather than overlap
        worker = _ResolveConnectWorker(self)
        worker.done.connect(lambda controller, error: self._on_connect_done(controller, error, silent))
        worker.finished.connect(lambda: self._forget_connect_worker(worker))
        self._connect_worker = worker
        worker.start()

    def _on_connect_done(self, controller, error, silent):
        self.controller = controller
        self._set_connected(controller is not None)
        if controller is None and not silent:
            self._connection_failed(error)

    def _connection_failed(self, error):
        """Connect/Reconnect couldn't reach Resolve. Once Resolve stops taking
        scripting connections (Blackmagic's own fuscript gets nothing either),
        only restarting it brings them back - with Buddy quit first, and
        opened again after."""
        if not isinstance(error, ResolveConnectionError):
            alert(self, "Connection failed", str(error))
            return
        keep_in_tray = self.tray_icon is not None and self.shared_settings.get("keep_running_in_tray", True)
        if confirm(self, "Connection failed", RESTART_STEPS_TRAY if keep_in_tray else RESTART_STEPS,
                   ok="Quit Buddy", cancel="Later", size=(460, 400 if keep_in_tray else 340)):
            self._quit_app()

    def _forget_connect_worker(self, worker):
        if self._connect_worker is worker:
            self._connect_worker = None

    def _shutdown_connect_worker(self):
        """For quitting: a QThread destroyed while running crashes the exit."""
        worker = self._connect_worker
        if worker is None:
            return
        try:
            worker.done.disconnect()
            worker.finished.disconnect()
        except (RuntimeError, TypeError):
            pass
        worker.wait(_PROBE_TIMEOUT_SECONDS * 1000 + 2000)
        self._connect_worker = None

    # ------------------------------------------------------------ settings --
    def open_settings(self, tool_id=None, here=True):
        """The Settings window - on a tool's own page (its right-click
        Settings), else on the page of the tool that's on screen (opened
        from Ask Buddy, it opens on Ask Buddy's), else on General: a tool
        with no page of its own, or here=False (the tour, which goes where
        it means to). A window of its own rather than a modal one: the pet
        can still be dragged about, and Buddy used, while it's open (what
        changes there applies as it's changed). Asked for again while open,
        the one on screen comes to the front - and stays on its page unless
        a tool's was asked for."""
        here = here and tool_id is None             # asked for by name, a tool with no page gets General
        tool_id = tool_id if ShellWindow.has_settings(self, tool_id) else None
        open_now = next(iter(SettingsDialog.on_screen()), None)
        if open_now is not None:
            open_now.open_page(tool_id)
            return
        current_page = (self.pages.get(self._current_tool_id) if self._layout == "desktop"
                        else self.stack.front())
        if here:
            on_screen = getattr(current_page, "tool_id", None)
            tool_id = on_screen if ShellWindow.has_settings(self, on_screen) else None
        dialog = SettingsDialog(self, self.shared_settings, self._on_settings_applied, current_page, open_tool=tool_id)
        # A child of this window: without this, every Settings ever opened
        # stays behind, hidden, with a live web view, until Buddy quits.
        dialog.finished.connect(dialog.deleteLater)
        dialog.show()

    def has_settings(self, tool_id):
        """True if a tool has a page of its own in Settings."""
        page = self.pages.get(tool_id) or next((e for e in getattr(self, "extras", []) if e.tool_id == tool_id), None)
        if page is None:
            return False
        try:
            return bool(page.settings_pages())
        except Exception:  # noqa: BLE001 - a tool's bug never breaks the menu
            return False

    def open_tool_menu(self, tool_id):
        """A tool's right-click menu in the sidebar."""
        if tool_id not in self.pages:
            return
        menu = QMenu(self)
        settings = menu.addAction(tr("Settings…"))
        settings.triggered.connect(lambda: self.open_settings(tool_id))
        settings.setEnabled(self.has_settings(tool_id))
        menu.addSeparator()
        menu.addAction(tr("Organize sidebar…")).triggered.connect(lambda: self.open_nav_organizer(self))
        menu.exec(QCursor.pos())
        menu.deleteLater()

    def _on_settings_applied(self):
        self.apply_theme()
        self.apply_stay_on_top(self.shared_settings.get("stay_on_top", False))
