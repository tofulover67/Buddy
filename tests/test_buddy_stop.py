"""Cancel a pending plan, including while waiting for the first token."""
import json
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import Mock

import _paths  # noqa: F401
from core.safe_http import RequestStop, model_reply, urlopen
from pages.manual_chat import llm


class StopTests(unittest.TestCase):
    def test_silent_before_headers_and_during_reply(self):
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                time.sleep(.4)
                if "tools" in payload:  # Settings ping should already have timed out.
                    return
                self.send_response(200)
                self.end_headers()
                if payload.get("stream"):
                    self.wfile.write(b'data: {"choices":[{"delta":{"content":"Hi"}}]}\n\ndata: {"choices":')
                    time.sleep(.4)
                    self.wfile.write(b'[{"delta":{"content":"!"}}]}\n\ndata: [DONE]\n\n')
                else:
                    time.sleep(.4)
                    self.wfile.write(b'{"choices":[{"message":{"content":"Hi!"}}]}')

        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                url = f"http://127.0.0.1:{server.server_port}/v1"
                client = llm.LLMClient(llm.PROVIDER_OPENAI, "", "example", url, timeout=.2)
                messages = [{"role": "user", "content": "Hello"}]
                self.assertEqual(client.chat("", messages).content, "Hi!")
                pieces = []
                with RequestStop().watching():
                    reply = client.chat("", messages, on_text=pieces.append)
                    self.assertEqual(reply.content, "Hi!")
                    self.assertEqual(pieces, ["Hi", "!"])
                    self.assertIn("timed out", client.test()[1])
            finally:
                server.shutdown()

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
                with stop.watching(), model_reply():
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

    def test_stop_mid_reply_does_not_need_server_disconnect(self):
        sent, release = threading.Event(), threading.Event()

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{')
                self.wfile.flush()
                sent.set()
                release.wait(8)

        errors = []
        stop = RequestStop()

        def worker():
            with stop.watching():
                try:
                    client.chat("", [{"role": "user", "content": "Hello"}])
                except llm.LLMError as exc:
                    errors.append(exc)

        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            url = f"http://127.0.0.1:{server.server_port}/v1"
            client = llm.LLMClient(llm.PROVIDER_OPENAI, "", "example", url)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            thread = threading.Thread(target=worker, daemon=True)
            thread.start()
            try:
                self.assertTrue(sent.wait(3))
                time.sleep(.4)
                stop.cancel()
                thread.join(2)
                self.assertFalse(thread.is_alive())
                self.assertEqual(len(errors), 1)
                self.assertIsInstance(errors[0], llm.LLMCancelled)
            finally:
                release.set()
                server.shutdown()

    def test_translation_stop_interrupts_the_current_batch(self):
        from core.safe_http import request_stopped
        from pages.transcribe.jobs import AITranslateJob

        client = Mock()
        job = AITranslateJob(client, "Example", [Mock(text="Hello")], "en", ["de"], "", 40, 2, "example", ".")
        errors, stopped = [], []
        job.failed.connect(errors.append)

        def reply(*args):
            job.cancel()
            stopped.append(request_stopped())
            raise OSError("Connection closed")

        client.chat.side_effect = reply
        job.run()
        client.chat.assert_called_once()
        self.assertEqual(stopped, [True])
        self.assertEqual(errors, ["Stopped."])
        self.assertFalse(request_stopped())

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
