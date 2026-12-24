"""Ask Buddy's page (app/pages/manual_chat/page.py) around one answer: it
streams, can be stopped, regenerated or asked again in other words; it
comes with its sources, a note on pages cited but never read, and
questions to ask next. Plus pinned chats, a tool opened with what the
model handed over, and exporting. No model and no thread: the worker is a
stand-in whose signals the test fires itself."""

import os
import tempfile
import unittest
from unittest import mock

import _paths  # noqa: F401
from pages.manual_chat.agent import AgentResult
from pages.manual_chat.conversation import SUMMARY_BATCH, YOU
from pages.manual_chat.retrieval import Passage

try:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QCoreApplication, Qt
    from PySide6.QtWidgets import QApplication, QFileDialog
    from shiboken6 import delete
    from pages.manual_chat import page as chat_page
    from pages.manual_chat.page import ManualChatPage
    HAVE_QT = True
except ImportError:
    HAVE_QT = False


class Signal:
    def connect(self, slot):
        self.slot = slot


class Worker:
    """What the page starts for a question - never run."""

    made = []

    def __init__(self, agent, question, history, images=None, stream=False, summary="", fold=0):
        self.question, self.history, self.images = question, list(history), images
        self.stream, self.summary, self.fold = stream, summary, fold
        self.done, self.progress, self.delta, self.finished = Signal(), Signal(), Signal(), Signal()
        self.stopped = False
        Worker.made.append(self)

    def start(self):
        pass

    def stop(self):
        self.stopped = True

    def wait(self, _ms):
        pass

    def deleteLater(self):
        pass


class Settings(dict):
    def save(self):
        pass


class Tool:
    is_placeholder = False

    def __init__(self):
        self.got = []

    def prefill(self, text):
        self.got.append(text)
        return True


class Host:
    connected = False
    shared_settings = {"theme": "Resolve"}

    def __init__(self):
        self.settings = None
        self.pages, self.opened = {"footage_search": Tool(), "media_relink": Tool()}, []

    def tool_settings(self, _tool, defaults):
        self.settings = Settings(defaults)
        return self.settings

    def theme_tokens(self):
        from core.theme import get_theme_tokens
        return get_theme_tokens("Resolve")

    def switch_tool(self, tool_id):
        self.opened.append(tool_id)


@unittest.skipUnless(HAVE_QT, "PySide6 not installed")
class AnswerTests(unittest.TestCase):
    def setUp(self):
        QCoreApplication.setAttribute(Qt.AA_ShareOpenGLContexts)
        self.app = QApplication.instance() or QApplication([])
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        Worker.made = []
        for target, name, value in ((ManualChatPage, "ask_folder", self.folder),
                                    (chat_page, "_AgentWorker", Worker),
                                    (ManualChatPage, "_build_agent", lambda page, prefetch_focus=False: object()),
                                    (ManualChatPage, "_ask_to_read_project", lambda page: None)):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.host = Host()
        self.page = ManualChatPage(self.host)
        self.addCleanup(delete, self.page)
        self.page._retriever = mock.Mock(tier="bundle-bm25", bundle_dir=None)
        self.page._retriever.describe_tier.return_value = "Keyword search."
        self.events = []
        self.page.emit = lambda name, value=None: self.events.append((name, value))

    def last(self, name):
        return [value for event, value in self.events if event == name][-1]

    def ask(self, text="How do I add a window?", **more):
        self.page.on_send({"text": text, **more})
        return Worker.made[-1]

    def answer(self, text="Open the Window palette (Chapter 3, p. 10).", **more):
        result = AgentResult(answer=text, **more)
        self.page._on_done(result)
        return self.page.chats.blocks[-1]

    def test_the_status_line_only_speaks_when_something_is_off(self):
        self.page._push_status()
        self.assertEqual(self.last("status"), {"text": "Keyword search."})      # not at its best: says so
        self.page._retriever.tier = "hybrid"
        self.page._push_status()
        self.assertEqual(self.last("status"), {"text": ""})                     # all well: nothing under the box
        self.page._chat_store_error = "Saving is disabled to protect the file."
        self.page._push_status()
        self.assertEqual(self.last("status"), {"text": "Saving is disabled to protect the file."})

    # ------------------------------------------------------- one answer

    def test_an_answer_arrives_as_its_written_then_whole(self):
        worker = self.ask()
        self.assertTrue(worker.stream)
        self.assertTrue(self.last("controls")["can_stop"])
        self.assertTrue(self.page.chats.blocks[-1]["asked"])
        self.page._on_delta("Let me look")
        self.page._on_delta(None)                                # it went to a tool instead
        self.page._push_stream()
        self.assertEqual(self.last("stream"), {"html": ""})
        for piece in ("Open the **Window**", " palette.\n\nFollow-ups: How do I sof"):
            self.page._on_delta(piece)
        self.page._push_stream()
        self.assertEqual(self.last("stream"), {"html": "<p>Open the <b>Window</b> palette.</p>"})   # no half follow-up
        block = self.answer(passages=[Passage("To add a window…", 10, 3, "Windows")],
                            followups=["How do I soften it?"])
        self.assertEqual(self.last("stream"), {"html": ""})      # the draft gives way to the answer
        self.assertEqual((block["answer"], block["sources"][0]["page"], block["unverified"]), (True, 10, []))
        self.assertEqual(self.last("suggestions"), {"items": ["How do I soften it?"], "raw": True})
        self.assertEqual(self.last("controls")["redo"], {"q": 1, "a": 2})
        self.assertFalse(self.last("controls")["can_stop"])
        self.assertEqual(len(self.page.chats.history), 2)

    def test_a_cited_page_buddy_never_read_is_flagged(self):
        self.ask()
        block = self.answer("Windows (Chapter 3, p. 10). Tracking (Chapter 8, p. 777).",
                            passages=[Passage("…", 10, 3, "Windows")])
        self.assertEqual(block["unverified"], ["777"])
        self.ask("And softness?")                                # a follow-up may cite what an earlier answer read
        block = self.answer("Same palette (Chapter 3, p. 10).")
        self.assertEqual(block["unverified"], [])

    def test_followups_can_be_switched_off(self):
        self.host.settings["suggest_followups"] = False
        self.ask()
        self.answer(followups=["Next?"])
        self.assertEqual(self.last("suggestions")["items"], [])

    # ------------------------------------------------------------- stop

    def test_stop_keeps_what_was_written_and_lets_go_of_the_rest(self):
        worker = self.ask()
        self.page._on_delta("Open the Window pal")
        self.page.on_stop()
        self.assertTrue(worker.stopped)
        block = self.page.chats.blocks[-1]
        self.assertEqual((block["body"], block["stopped"], block["answer"]), ("Open the Window pal", True, True))
        self.assertEqual(self.page.chats.history, [])            # half an answer is never re-sent as a whole one
        self.assertFalse(self.last("controls")["sending"])
        self.assertEqual(self.last("stream"), {"html": ""})
        self.page.sender = lambda: worker                        # ...and its answer, when it comes, is nobody's
        self.answer("The whole answer, too late.")
        self.assertEqual(self.page.chats.blocks[-1]["body"], "Open the Window pal")
        self.page._clear_worker()
        self.assertEqual(self.page._stopped, [])

    def test_stop_before_a_word_and_then_ask_again(self):
        self.ask()
        self.page.on_stop()
        self.assertEqual(self.page.chats.blocks[-1]["body"], "Stopped before there was an answer.")
        self.assertEqual(self.last("controls")["redo"], {"q": 1, "a": 2})
        self.page.on_stop()                                      # nothing to stop: nothing happens
        self.page.on_regenerate()
        self.assertEqual([b["body"] for b in self.page.chats.blocks][1:], ["How do I add a window?"])
        self.assertEqual(len(Worker.made), 2)

    def test_interrupt_revises_one_turn_and_ignores_superseded_replies(self):
        self.ask("First question")
        self.answer("First answer")
        old = self.ask("Make a winter forest.", focus=True)
        self.page._on_delta("Ignore this draft")
        token = self.last("controls")["request"]
        update = dict(request=token, text="Use pines only.")
        with mock.patch.object(self.page, "_build_agent", return_value=object()) as build:
            self.page.on_interrupt(update)
            build.assert_called_once_with(prefetch_focus=True)
        current = self.page._worker
        self.assertTrue(old.stopped)
        self.assertEqual(self.last("stream"), {"html": ""})
        self.assertEqual(self.last("interrupted")["request"], token)
        self.assertEqual(current.history, old.history)
        self.assertIn("Make a winter forest.", current.question)
        self.assertTrue(current.question.endswith("Use pines only."))
        self.page.on_interrupt(update)
        self.page.on_stop({"request": token})
        self.assertIs(self.page._worker, current)
        self.page.sender = lambda: old
        self.page._on_delta("Late text")
        self.answer("Late answer", proposed_action=object(), edits={"graph": object()})
        self.page._clear_worker()
        self.assertIs(self.page._worker, current)
        self.assertEqual(self.page._draft, "")
        self.assertIsNone(self.page._proposal)
        self.page.sender = lambda: current
        self.answer("Pines.")
        self.assertEqual(len(self.page.chats.blocks), 5)
        self.assertEqual([m["content"] for m in self.page.chats.history],
                         ["First question", "First answer", current.question, "Pines."])
        self.page.on_regenerate()
        self.assertEqual(Worker.made[-1].question, current.question)

    def test_interrupt_keeps_original_visuals_and_accepts_more(self):
        clip = chat_page.pictures.Picture("AAAA", 20, 20, "preview", video=[3000, 12])
        still = chat_page.pictures.Picture("BBBB", 20, 20, "still")
        self.page.pictures = [clip]
        self.ask("Compare these.")
        self.page.pictures = [still]
        for text in ("", "Focus on color."):
            self.page.on_interrupt(dict(request=self.last("controls")["request"], text=text))
        current = self.page._worker
        self.assertEqual(current.images, [clip.for_model(), still.for_model()])
        self.assertEqual(current.question.count("00:03.000"), 1)
        self.assertIn("Focus on color.", current.question)
        self.assertEqual(self.page.pictures, [])
        self.assertEqual(self.page.chats.blocks[-1]["images"], ["preview", "still"])
        self.answer("Similar.")
        self.assertIn("one video", self.page.chats.history[0]["content"])
        self.assertEqual(self.page._pending_images, [])

    def test_invalid_interrupt_leaves_the_original_running(self):
        first = self.ask()
        token = self.last("controls")["request"]
        for value in ("  ", None, [], False):
            self.page.on_interrupt(dict(request=token, text=value))
        with mock.patch.object(self.page, "_build_agent", return_value=mock.Mock()):
            self.page.on_interrupt(dict(request=token, text="Only on the original model"))
        self.page.pictures = [mock.Mock()] * 5
        self.page.on_interrupt(dict(request=token, text="Too many attachments"))
        self.assertFalse(first.stopped)
        self.assertEqual(len(self.page.pictures), 5)
        self.answer("Finished.")
        self.page.on_interrupt(dict(request=token, text="Too late"))
        self.assertEqual(Worker.made, [first])
        self.assertFalse(any(k == "interrupted" for k, _ in self.events))

    # ------------------------------------------------ regenerate, edit

    def test_dropped_video_previews_and_retries_keep_only_timestamped_samples(self):
        from PIL import Image
        from pages.manual_chat import video
        clip = video._sheet([(0, Image.new("RGB", (320, 180), "blue")),
                             (1, Image.new("RGB", (320, 180), "red"))], 2)
        with mock.patch.object(video, "prepare", return_value=clip):
            self.page.on_files_dropped(["example.MOV"])
        self.assertTrue(self.last("pictures")["items"][0]["video"])
        self.page.on_preview_attachment({"index": 0})
        self.assertTrue(self.last("lightbox")["url"].endswith(clip.data))
        request = self.ask("")
        self.assertIn("00:02.000", request.question)
        self.assertNotIn("example.MOV", request.question)
        self.assertEqual(request.images, [clip.for_model()])
        self.assertEqual(self.last("pictures")["items"], [])
        self.answer("Blue then red.")
        self.assertIn("one video", self.page.chats.history[0]["content"])
        self.assertNotIn("example.MOV", str(self.page.chats.to_data()))
        self.page._views.clear()
        self.page.on_regenerate()
        self.assertEqual(Worker.made[-1].question, request.question)
        self.assertEqual(Worker.made[-1].images, request.images)

    def test_one_video_with_four_sheets_survives_interrupt_reload_and_retry(self):
        from pages.manual_chat import chat_store
        import base64
        def picture(n):
            raw = bytes([n]) * 3
            data = base64.b64encode(raw).decode("ascii")
            return chat_page.pictures.Picture(data, 10, 10, "data:image/jpeg;base64," + data, raw)
        clip = picture(0)
        clip.source = "example.mp4"
        clip.more = tuple(picture(i) for i in range(1, 4))
        clip.video = [4000, 96, 0, 4000, [round(i*1000/24) for i in range(96)], [1, 3, 0]]
        clip.detailed = True
        self.page.pictures = [clip]
        original = self.ask("Match movement")
        self.assertEqual(len(original.images), 4)
        self.page.pictures = [picture(4)]
        self.page.on_interrupt({"request": self.page._active_request(), "text": "Use this color"})
        revised = self.page._worker
        self.assertEqual(len(revised.images), 5)
        self.assertEqual((self.page._pending_pictures, self.page._pending_videos), (1, 1))
        self.answer("Done.")
        self.page.chats, _ = chat_store.load(self.folder)
        self.page._views.clear()
        question = self.page.chats.blocks[-2]
        self.assertNotIn("example.mp4", str(self.page.chats.to_data()))
        self.assertEqual(len(question["views"]), 5)
        self.page.on_open_picture({"i": 1, "n": 0})
        self.assertEqual(len(self.last("lightbox")["more"]), 3)
        self.assertEqual(self.page._sent_picture({"i": 1, "n": 1})[0], picture(4).view)
        self.page.on_regenerate()
        self.assertEqual(Worker.made[-1].images, revised.images)
        self.assertEqual(Worker.made[-1].question, revised.question)

    def test_resampling_uses_only_the_pending_source_and_keeps_it_on_cancel(self):
        clip = chat_page.pictures.Picture("AAAA", 20, 20, "preview",
                                         video=[1000, 1, 0, 1000, [0], []], source="sample.mp4")
        self.page.pictures = [clip]
        options = {"index": 0, "start": 100, "end": 900, "detailed": True, "path": "other.mp4"}
        with mock.patch.object(chat_page.video, "prepare", side_effect=InterruptedError) as prepare:
            self.page.on_resample_video(dict(options, end=2000))
            prepare.assert_not_called()
            self.page.on_resample_video(options)
            prepare.assert_called_once_with("sample.mp4", mock.ANY, start_ms=100, end_ms=900, detailed=True)
        self.assertIs(self.page.pictures[0], clip)
        self.page.on_preview_attachment({"index": 0})
        self.assertNotIn("sample.mp4", str(self.last("lightbox")))

    def test_video_cancellation_and_removal_leave_no_attachment(self):
        with mock.patch.object(chat_page.video, "prepare", side_effect=InterruptedError):
            self.page.on_files_dropped(["cancel.mp4"])
        self.assertEqual(self.page.pictures, [])
        with mock.patch.object(chat_page.video, "prepare", return_value=chat_page.pictures.Picture(
                "AAAA", 20, 20, "preview", video=[3000, 12])):
            self.page.on_files_dropped(["short.MXF"])
        self.page.on_remove_picture({"index": 0})
        self.assertEqual(self.last("pictures")["items"], [])

    def test_regenerate_asks_again_without_the_old_answer(self):
        self.ask("First?")
        self.answer("One.")
        self.ask("Second?")
        self.answer("Two.")
        self.page._proposal = object()
        self.page.chats.current.offer = {"tool_id": "media_relink", "label": "Open Media Relink", "reason": ""}
        self.page.on_regenerate()
        worker = Worker.made[-1]
        self.assertEqual(worker.question, "Second?")
        self.assertEqual([m["content"] for m in worker.history], ["First?", "One."])
        self.assertEqual([b["body"] for b in self.page.chats.blocks][1:], ["First?", "One.", "Second?"])
        self.assertIsNone(self.page._proposal)                   # what hung on the old answer goes with it
        self.assertIsNone(self.page.chats.current.offer)
        self.page.on_regenerate()                                # one on its way already
        self.assertEqual(len(Worker.made), 3)

    def test_edit_puts_the_question_back_and_sending_replaces_the_turn(self):
        self.ask("How do I add a widnow?")
        self.answer("A what?")
        self.page.on_edit_last()
        self.assertEqual(self.last("compose"), {"text": "How do I add a widnow?", "replace": True})
        self.assertEqual(len(self.page.chats.blocks), 3)         # nothing removed until it's sent
        worker = self.ask("How do I add a window?", replace=True)
        self.assertEqual((worker.question, worker.history), ("How do I add a window?", []))
        self.assertEqual([b["body"] for b in self.page.chats.blocks][1:], ["How do I add a window?"])

    def test_old_budget_errors_use_normal_retry(self):
        self.ask("New graphic")
        self.page._on_done(AgentResult(error="Codex reached the tool-call budget. Try a narrower question."))
        self.page.on_regenerate()
        self.assertEqual(Worker.made[-1].question, "New graphic")

    def test_pause_keeps_validated_drafts_but_other_errors_do_not(self):
        for paused in (True, False):
            self.ask()
            result = AgentResult(error="Paused", paused=paused, edits={"vectors": object()},
                                 tool_log=["edit_guide", "draft_edit"])
            with mock.patch.object(self.page, "_show_edits") as show:
                self.page._on_done(result)
                self.assertEqual(show.called, paused)
            self.assertEqual(self.page.chats.blocks[-1]["trace"], result.tool_log)

    def test_a_failed_question_can_be_tried_again(self):
        self.ask()
        self.page._on_done(AgentResult(error="Gemini: HTTP 503"))
        self.assertEqual(self.last("controls")["redo"], {"q": 1, "a": None})
        self.page.on_regenerate()
        self.assertEqual([b["who"] for b in self.page.chats.blocks][1:], [YOU])

    def test_help_and_a_checkup_are_not_turns_to_redo(self):
        self.page.on_send({"text": "help"})
        self.assertIsNone(self.last("controls")["redo"])
        self.page.on_regenerate()
        self.assertEqual(Worker.made, [])

    # ---------------------------------------------------------- summary

    def test_turns_past_the_limit_are_sent_to_be_folded_and_the_summary_kept(self):
        self.host.settings["history_turns"] = 1
        for n in range(SUMMARY_BATCH + 1):
            worker = self.ask(f"q{n}")
            self.assertEqual(worker.fold, 0)
            self.answer(f"a{n}")
        worker = self.ask("one more")
        self.assertEqual(worker.fold, SUMMARY_BATCH * 2)
        self.assertEqual(len(worker.history), SUMMARY_BATCH * 2 + 2)
        self.page._on_done(AgentResult(answer="ok", summary="They asked q0 to q2."))
        chat = self.page.chats.current
        self.assertEqual((chat.summary, chat.overflow), ("They asked q0 to q2.", [{"role": "user", "content": f"q{SUMMARY_BATCH}"},
                                                                                {"role": "assistant", "content": f"a{SUMMARY_BATCH}"}]))
        self.assertEqual(self.ask("next").summary, "They asked q0 to q2.")

    # ------------------------------------------------------------ extras

    def test_an_offered_tool_starts_with_what_was_handed_over(self):
        self.ask("Find me a drone shot")
        result = AgentResult(answer="Footage Search can.", offered_tool=("footage_search", "It searches by description"),
                             offered_prefill="a drone shot over water")
        self.page._on_done(result)
        self.assertEqual(self.last("offer")["prefill"], "a drone shot over water")
        self.page.on_open_tool({"tool_id": "footage_search", "prefill": "something the page made up"})
        self.assertEqual(self.host.opened, ["footage_search"])
        self.assertEqual(self.host.pages["footage_search"].got, ["a drone shot over water"])
        self.page.on_open_tool({"tool_id": "media_relink"})      # not the offered one: opened as it is
        self.assertEqual(self.host.pages["media_relink"].got, [])

    def test_pinned_chats_lead_the_list(self):
        self.page._append(YOU, "First chat")
        self.page.on_new_chat(None)
        self.page._append(YOU, "Second chat")
        self.page.on_pin_chat({"index": 0, "on": True})
        self.assertEqual([(i["title"], i["pinned"]) for i in self.last("chat_list")["items"]],
                         [("First chat", True), ("Second chat", False)])
        self.page.on_pin_chat({"index": "x"})                    # nonsense from the view: ignored

    def test_a_checkup_offers_what_to_ask_about_what_it_found(self):
        issues = [{"kind": "format", "details": ["frame rate 29.97 vs timeline 24"]},
                  {"kind": "missing_path", "details": ["source file path is not found on this computer"]}]
        asks = self.page._checkup_followups(issues)
        self.assertEqual(asks, [chat_page.CHECKUP_FOLLOWUPS["frame_rate"], chat_page.CHECKUP_FOLLOWUPS["missing_path"]])
        self.host.settings["allow_project_writes"] = True
        self.assertIn(chat_page.CHECKUP_FOLLOWUPS["flag"], self.page._checkup_followups(issues))
        self.assertEqual(self.page._checkup_followups([]), [chat_page.CHECKUP_FOLLOWUPS["clean"]])

    def test_export_is_markdown_unless_the_file_says_text(self):
        self.ask()
        self.answer("Open the **Window** palette.")
        for ending, expected in ((".md", "**Window**"), (".txt", "Open the Window palette.")):
            path = os.path.join(self.folder, "chat" + ending)
            with mock.patch.object(QFileDialog, "getSaveFileName", return_value=(path, "")):
                self.page.on_export(None)
            with open(path, encoding="utf-8") as f:
                self.assertIn(expected, f.read())


class SlowModel:
    """A model that writes one word at a time, until told to stop."""

    local, destination, label, provider = True, "127.0.0.1", "Fake", "fake"

    def __init__(self, words, pause=0.02):
        self.words, self.pause = words, pause
        self.written = 0

    def validate(self):
        return ""

    def chat(self, system, messages, tools, on_text=None, cancelled=None):
        import time
        from pages.manual_chat.llm import LLMCancelled, Reply
        for word in self.words:
            if cancelled is not None and cancelled():
                raise LLMCancelled("Stopped.")
            time.sleep(self.pause)
            self.written += 1
            if on_text is not None:
                on_text(word + " ")
        return Reply(" ".join(self.words))


@unittest.skipUnless(HAVE_QT, "PySide6 not installed")
class ThreadTests(unittest.TestCase):
    """The same, with the real worker on its own thread: the pieces and the
    answer cross to the page by signal, and Stop lets go of a thread that
    is still running."""

    def setUp(self):
        QCoreApplication.setAttribute(Qt.AA_ShareOpenGLContexts)
        self.app = QApplication.instance() or QApplication([])
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patch = mock.patch.object(ManualChatPage, "ask_folder", folder.name)
        patch.start()
        self.addCleanup(patch.stop)
        self.page = ManualChatPage(Host())
        self.addCleanup(delete, self.page)
        self.addCleanup(self.page.on_app_quitting)
        self.page._retriever = mock.Mock(tier="bundle-bm25", bundle_dir=None)
        self.page._retriever.describe_tier.return_value = "Keyword search."
        self.events = []
        self.page.emit = lambda name, value=None: self.events.append((name, value))

    def model(self, words, pause=0.02):
        model = SlowModel(words, pause)
        patch = mock.patch.object(chat_page, "llm_client_from_settings", lambda settings, **kw: model)
        patch.start()
        self.addCleanup(patch.stop)
        return model

    def until(self, done, seconds=10):
        import time
        end = time.monotonic() + seconds
        while not done() and time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.005)
        self.assertTrue(done(), "timed out")

    def test_the_answer_streams_in_and_then_stands_whole(self):
        self.model("Open the Window palette and pick a shape".split())
        self.page.on_send({"text": "How do I add a window?"})
        self.until(lambda: not self.page._sending)
        drafts = [value["html"] for name, value in self.events if name == "stream" and value["html"]]
        self.assertTrue(drafts)                                  # it was drawn on the way
        self.assertTrue(drafts[0].startswith("<p>Open"))
        self.assertEqual(self.page.chats.blocks[-1]["body"], "Open the Window palette and pick a shape")
        self.assertEqual([value for name, value in self.events if name == "stream"][-1], {"html": ""})
        self.until(lambda: self.page._worker is None)            # and its thread is tidied away

    def test_interrupt_replaces_a_live_stream_and_retires_both_threads(self):
        old = self.model(["old"] * 400)
        self.page.on_send({"text": "Tell me everything"})
        self.until(lambda: len(self.page._draft) > 20)
        self.model(["Short", "answer."])
        self.page.on_interrupt({"request": self.page._active_request(), "text": "Keep it short"})
        self.until(lambda: self.page._worker is None and not self.page._stopped)
        self.assertLess(old.written, 400)
        self.assertEqual(self.page.chats.blocks[-1]["body"], "Short answer.")
        self.assertEqual(len(self.page.chats.history), 2)
        self.assertIn("Keep it short", self.page.chats.history[0]["content"])

    def test_stop_ends_a_real_answer_part_way(self):
        model = self.model(["word"] * 400)
        self.page.on_send({"text": "Tell me everything"})
        self.until(lambda: len(self.page._draft) > 20)
        self.page.on_stop()
        block = self.page.chats.blocks[-1]
        self.assertTrue(block["stopped"])
        self.assertTrue(block["body"].startswith("word word"))
        self.until(lambda: not self.page._stopped)               # the thread saw the flag and ended
        self.assertLess(model.written, 400)
        self.app.processEvents()
        self.assertIs(self.page.chats.blocks[-1], block)         # nothing arrived after it
        self.assertEqual(self.page.chats.history, [])


if __name__ == "__main__":
    unittest.main()


class Ui:
    """Settings' side of a page's fields (core/settings_dialog.py)."""
    parent = None

    def __init__(self):
        self.said, self.refreshed = [], 0

    def status(self, text, tone=""):
        self.said.append((text, tone))

    def refresh(self):
        self.refreshed += 1


@unittest.skipUnless(HAVE_QT, "PySide6 not installed")
class ManualFolderTests(unittest.TestCase):
    """Settings > AI > Manual search: Choose folder… points Ask Buddy at
    manual data kept elsewhere; Use Buddy's own goes back."""

    def setUp(self):
        QCoreApplication.setAttribute(Qt.AA_ShareOpenGLContexts)
        self.app = QApplication.instance() or QApplication([])
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        for target, name, value in ((ManualChatPage, "ask_folder", os.path.join(self.folder, "ask")),
                                    (chat_page.chat_store, "load", lambda _folder: (chat_page.ChatSessions(), [])),
                                    (ManualChatPage, "_reload_manual", lambda page, _result=None: self.reloads.append(1))):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        from pages.manual_chat import settings_panel
        self.panel = settings_panel
        patch = mock.patch.object(settings_panel, "default_data_paths", lambda: ("", ""))
        patch.start()
        self.addCleanup(patch.stop)
        self.reloads = []
        self.page = ManualChatPage(Host())
        self.addCleanup(delete, self.page)
        self.ui = Ui()

    def make(self, *parts):
        path = os.path.join(self.folder, *parts)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        open(path, "w").close()
        return os.path.dirname(path)

    def choose(self, folder):
        with mock.patch.object(self.panel.QFileDialog, "getExistingDirectory", return_value=folder):
            self.page.on_settings_action("choose_manual", self.ui)

    def buttons(self):
        return [action for _label, action in self.page._manual_buttons()]

    def test_with_no_manual_there_is_a_folder_to_choose_and_a_pdf_to_build_from(self):
        self.assertEqual(self.buttons(), ["choose_manual", "rebuild_manual"])

    def test_choosing_the_bundle_folder_or_the_one_above_it(self):
        bundle = self.make("Shared", "bundle", "chunks.jsonl")
        self.choose(os.path.dirname(bundle))                    # the folder holding bundle/
        self.assertEqual(os.path.normpath(self.page.settings["bundle_dir"]), os.path.normpath(bundle))
        self.assertEqual(self.page.settings["text_path"], "")
        self.assertEqual((len(self.reloads), self.ui.refreshed, self.ui.said[-1][1]), (1, 1, "success"))
        self.assertEqual(self.buttons(), ["choose_manual", "open_manual_folder", "reset_manual", "rebuild_manual"])
        self.assertIn(os.path.normpath(bundle), os.path.normpath(self.page.manual_summary_text()))
        self.choose(bundle)                                     # the bundle itself
        self.assertEqual(os.path.normpath(self.page.settings["bundle_dir"]), os.path.normpath(bundle))

    def test_a_folder_with_only_the_manual_as_text(self):
        folder = self.make("Text only", "manual.txt")
        self.choose(folder)
        self.assertEqual(self.page.settings["bundle_dir"], "")
        self.assertEqual(os.path.basename(self.page.settings["text_path"]), "manual.txt")
        self.assertIn("plain text", self.page.manual_summary_text())

    def test_a_folder_without_manual_data_changes_nothing(self):
        self.choose(self.make("Holiday photos", "beach.jpg"))
        self.assertEqual((self.page.settings["bundle_dir"], self.page.settings["text_path"]), ("", ""))
        self.assertEqual((self.reloads, self.ui.said[-1][1]), ([], "danger"))
        self.choose("")                                         # the dialog was cancelled
        self.assertEqual(len(self.ui.said), 1)

    def test_use_buddys_own_goes_back(self):
        self.choose(self.make("Shared", "chunks.jsonl"))
        self.page.on_settings_action("reset_manual", self.ui)
        self.assertEqual((self.page.settings["bundle_dir"], self.page.settings["text_path"]), ("", ""))
        self.assertEqual(len(self.reloads), 2)
        self.assertNotIn("reset_manual", self.buttons())
