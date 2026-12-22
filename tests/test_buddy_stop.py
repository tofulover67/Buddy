"""Cancel a pending plan, including while waiting for the first token."""
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import Mock

import _paths  # noqa: F401
from core.safe_http import RequestStop, urlopen


class StopTests(unittest.TestCase):
    def test_disconnect_and_block_retry(self):
        waiting, disconnected = threading.Event(), threading.Event()

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.connection.settimeout(5)
                waiting.set()
                if self.connection.recv(1) == b"":
                    disconnected.set()

        stop = RequestStop()
        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            url = f"http://127.0.0.1:{server.server_port}/"
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.addCleanup(server.shutdown)

            def worker():
                with stop.watching():
                    try:
                        urlopen(url, timeout=10)
                    except OSError:
                        pass

            thread = threading.Thread(target=worker, daemon=True)
            thread.start()
            self.assertTrue(waiting.wait(5))
            stop.cancel()
            self.assertTrue(disconnected.wait(3))
            thread.join(3)
            self.assertFalse(thread.is_alive())
            with stop.watching(), self.assertRaises(InterruptedError):
                urlopen(url, timeout=1)
            server.shutdown()

    def test_late_response_cannot_overwrite_draft_or_finish_next_request(self):
        from pages.buddy_edit.page import BuddyEditPage
        old = Mock()
        view = Mock(_pending=old, draft=["previous"], busy="Planning")
        BuddyEditPage.on_stop(view)
        old.cancel.assert_called_once()
        self.assertFalse(view.busy)
        self.assertIsNone(view._pending)
        view._pending = RequestStop()
        view.busy = "Planning again"
        BuddyEditPage._receive(view, old, ["late"], "", "")
        self.assertEqual(view.busy, "Planning again")
        self.assertEqual(view.draft, ["previous"])
        BuddyEditPage._receive(view, view._pending, ["new"], "", "")
        self.assertEqual(view.draft, ["new"])
        self.assertIsNone(view._pending)

    def test_stop_during_apply_is_ignored(self):
        from pages.buddy_edit.page import BuddyEditPage
        view = Mock(_pending=None, busy="Applying")
        BuddyEditPage.on_stop(view)
        self.assertEqual(view.busy, "Applying")
        view.web_ready.assert_not_called()
