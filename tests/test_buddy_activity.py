"""Activity is driven by the edit's own request, never by simulated model text."""
import json
import tempfile
import threading
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

import _paths  # noqa: F401
from pages.buddy_edit.activity import ModelRequest, draft_summary
from pages.manual_chat.llm import LLMClient, Reply, ToolCall

try:
    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtWidgets import QApplication
    from pages.buddy_edit.page import BuddyEditPage
    from test_design import Host
except ImportError:
    BuddyEditPage = None


class ActivityTests(unittest.TestCase):
    def test_reset_and_retry_keep_elapsed_time_and_forward_live_stream(self):
        client = Mock(model="Example")
        stream = []
        states = []

        def chat(system, messages, on_text):
            states.append(request.snapshot())
            for piece in ("first", None, "next"):
                on_text(piece)
                states.append(request.snapshot())
            return Reply(content="next")

        client.chat.side_effect = chat
        # Use exact clock readings on both sides of the elapsed-time subtraction.
        with patch("pages.buddy_edit.activity.time") as clock:
            clock.monotonic.return_value = 100.0
            request = ModelRequest(client)
            clock.monotonic.return_value = 165.0
            request.chat("test", [], on_text=stream.append)
            request.chat("retry", [])
        self.assertEqual(stream, ["first", None, "next"])
        self.assertEqual([s["count"] for s in states], [0, 5, 0, 4] * 2)
        self.assertEqual(states[4], dict(seconds=65, request=2, count=0, model="Example",
                                         stage="waiting", quiet=0))

    def test_draft_details_are_bounded_and_work_with_incomplete_json(self):
        partial = '{"layers":[{"name":"Sky","layers":[{"name":"Sun",'
        self.assertIn("Sun", draft_summary(partial))
        self.assertIn("keyframes", draft_summary(partial + '"keys":[[0,'))
        self.assertIn("Sky", draft_summary(partial + '"rect":[0,0,1,1]}],"keys":['))
        self.assertEqual(draft_summary('{"name":"unfinished'), "")
        self.assertEqual(draft_summary('{"name":"' + "x" * 65 + '"}'), "")
        self.assertEqual(draft_summary('{"steps":[{"kind":"transform","start":5,"end":33,'),
                         "Transform · Frames 5–33")
        self.assertEqual(draft_summary('{"exposure":0.25,'), "Drafting exposure · 0.25")
        self.assertIn("Tone curve", draft_summary('{"looks":{"Tone curve":{'))
        self.assertEqual(draft_summary('{"question":"Which frame?"}'), "")

    def test_progress_tool_is_display_only(self):
        request = ModelRequest(LLMClient("codex", "", ""))
        for text in ("", "x" * 161, 4, "line\nbreak"):
            request._report(ToolCall("id", "report_progress", {"update": text}))
            self.assertNotIn("update", request.snapshot())
        request._report(ToolCall("id", "other", {"update": "Unexpected"}))
        self.assertNotIn("update", request.snapshot())

    def test_finished_live_request_only_shows_build_progress(self):
        if BuddyEditPage is None:
            self.skipTest("needs Qt")
        view = Mock(_pending=ModelRequest(Mock(model="Example")), build=Mock(), final_scene=True)
        self.assertIsNone(BuddyEditPage._activity(view))
        view.final_scene = False
        self.assertEqual(BuddyEditPage._activity(view)["model"], "Example")


@unittest.skipIf(BuddyEditPage is None, "needs Qt WebEngine")
class PanelTests(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        self.page = BuddyEditPage(Host())
        self.page.settings["provider"] = "codex"
        self.addCleanup(self.page.deleteLater)
        self.addCleanup(self.page.close)
        self.page.resize(640, 660)
        self.page.show()
        self.until("typeof Buddy !== 'undefined' && document.querySelector('#permissionText').textContent.length > 0")

    def js(self, code):
        loop, result = QEventLoop(), []
        self.page.view.page().runJavaScript(code, 0, lambda value: (result.append(value), loop.quit()))
        QTimer.singleShot(5000, loop.quit)
        loop.exec()
        return result[0] if result else None

    def until(self, condition):
        for _ in range(120):
            if self.js(condition):
                return
            loop = QEventLoop()
            QTimer.singleShot(60, loop.quit)
            loop.exec()
        self.fail(condition)

    def test_permission_banner_on_entry_and_after_settings_changes(self):
        self.until("$('enableChanges').offsetHeight > 0 && !$('enableChanges').disabled")
        self.assertTrue(self.js("$('permission').getBoundingClientRect().bottom <= "
                                "document.querySelector('section').getBoundingClientRect().top"))
        self.assertTrue(self.js("$('permissionText').textContent.includes('Live vectors') && $('liveControls').hidden"))
        self.js("$('color').click()")
        self.until("$('permissionText').textContent.includes('preview grades') && !$('permission').hidden")
        self.page.settings["allow_project_writes"] = True
        self.page.on_shown()
        self.until("$('permission').hidden")
        self.js("$('fusion').click()")
        self.until("!$('liveControls').hidden")
        self.page.settings["allow_project_writes"] = False
        self.page.on_shown()
        self.until("$('enableChanges').offsetHeight > 0 && $('liveControls').hidden")

    def test_saving_without_permission_and_enabling_are_separate(self):
        from pages.buddy_edit import page, vectors
        from test_buddy_macro import scene
        step = vectors.step_for(scene())
        self.page.draft = [step]
        self.page.web_ready()
        self.until("!$('actions').hidden && !$('saveNode').hidden && !$('saveNode').disabled")
        self.assertTrue(self.js("$('apply').hidden && $('enableChanges').offsetHeight > 0"))
        with patch.object(self.page.host, "ensure_connected") as resolve, \
                patch.object(page.WriteConsentDialog, "obtain", return_value=False) as consent, \
                tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "example.json"
            with patch.object(page.QFileDialog, "getSaveFileName", return_value=(str(target), "")):
                self.js("$('saveNode').click()")
                self.until("document.querySelectorAll('.menu-pop button').length === 4")
                self.js("document.querySelector('.menu-pop button:last-child').click()")
                self.until("$('note').textContent.includes('example.json')")
            self.assertEqual(json.loads(target.read_text(encoding="utf-8")), step["scene"])
            self.assertFalse(self.page._allowed())
            consent.assert_not_called()
            self.page.on_clear(None)
            with patch.object(page.QFileDialog, "getOpenFileName", return_value=(str(target), "")):
                self.page.on_open_drawing()
            self.assertEqual(self.page.draft, [step])
            self.until("!$('actions').hidden && $('enableChanges').offsetHeight > 0")
            self.js("$('enableChanges').click()")
            self.until("$('apply').hidden && !$('permission').hidden && !$('saveNode').disabled")
            consent.assert_called_once_with(self.page)
            self.assertFalse(self.page._allowed())
            self.assertEqual(self.page.draft, [step])
            consent.return_value = True
            self.js("$('enableChanges').click()")
            self.until("$('permission').hidden && $('apply').offsetHeight > 0 && !$('apply').disabled")
            self.assertEqual(self.js("$('apply').textContent"), "Apply to open Fusion comp")
            self.assertTrue(self.page._allowed())
            self.assertEqual(self.page.draft, [step])
            resolve.assert_not_called()

    def test_collapsing_does_not_stop_the_timer_or_the_request(self):
        release = threading.Event()
        self.addCleanup(release.set)

        def wait(system, messages, on_text, **kwargs):
            release.wait(15)
            return Reply(content='{"question":"Which frame?"}')

        with patch.object(LLMClient, "chat", side_effect=wait):
            self.page.on_plan("Add a title")
            self.until("!$('thinking').hidden && $('thinking').open && !$('stop').hidden")
            self.assertTrue(self.js("!$('permission').hidden && $('enableChanges').disabled"))
            self.assertEqual(self.js("$('model').textContent"), "Codex (ChatGPT)")
            self.page._pending._status = ("working", self.page._pending.started - 16)
            self.until("!$('quiet').hidden && $('response').textContent.includes('Codex is working')")
            self.js("$('thinking').querySelector('summary').click()")
            self.page.web_ready()
            self.until("$('elapsed').textContent !== '0:00' && !$('thinking').open")
            self.assertTrue(self.page._activity_timer.isActive())
            self.js("$('stop').click()")
            self.until("$('thinking').hidden && $('stop').hidden && $('note').textContent.includes('Stopped')")
            self.assertFalse(self.page._activity_timer.isActive())
            release.set()

    def test_color_stream_shows_public_summary_and_detail_then_finishes(self):
        release = threading.Event()
        self.addCleanup(release.set)

        def stream(system, messages, on_text, tools, dispatch):
            for i in range(5):
                dispatch(ToolCall(str(i), "report_progress", {"update": f"Checking layer {i}"}))
            dispatch(ToolCall("id", "report_progress", {"update": "Preparing <b>neutral</b> tones."}))
            on_text('{"exposure":0.25,')
            release.wait(15)
            return Reply(content=json.dumps(dict(exposure=0, contrast=1, saturation=1, warmth=0, tint=0)))

        with patch.object(LLMClient, "chat", side_effect=stream):
            self.page.on_mode(True)
            self.page.on_plan("Keep it neutral")
            self.until("!$('thinking').hidden && $('workDetail').textContent.includes('0.25')")
            self.assertEqual(self.js("$('workUpdate').textContent"), "Preparing <b>neutral</b> tones.")
            self.assertFalse(self.js("!!$('workUpdate').querySelector('b')"))
            self.assertNotIn('{"exposure"', self.js("$('thinking').innerText"))
            release.set()
            self.until("$('thinking').hidden && !$('plan').hidden")
            self.assertFalse(self.page._activity_timer.isActive())

    def test_motion_panel_separates_local_targets_and_explicit_replacement(self):
        from pages.buddy_edit import motion
        edge = motion.Edge(((("Tile", "Transform"), "Output"), ("Stack", "Merge"), "Foreground"), "Tile (Transform) → Stack.Foreground", None, None, True, False, True)
        graph = Mock(label="Sample", edges=[edge], last=20, fps=24)
        track = dict(ease="smooth", pivot=[.5, .5], keys=[[0, 0, 0, 0, 1], [20, 0, 0, 45, 1]])
        self.page.settings["allow_project_writes"] = True
        with patch.object(self.page.host, "ensure_connected"), patch.object(motion, "scan", return_value=graph), \
                patch.object(LLMClient, "chat", return_value=Reply(content=json.dumps(dict(tracks=[track])))):
            self.assertTrue(self.js("document.querySelectorAll('header nav button').length === 2 && "
                                    "$('fusionTasks').contains($('animateExisting')) && !$('fusionTasks').hidden"))
            self.js("$('prompt').value='Build a dial'; $('animateExisting').click()")
            self.until("!$('motionPanel').hidden && $('motionChoices').querySelector('input:checked') !== null")
            self.assertTrue(self.js("$('liveControls').hidden && $('design').hidden && $('routing').hidden"))
            self.js("$('prompt').value='Turn'; update(); $('send').click()")
            self.until("!$('plan').hidden && !$('replaceChoice').hidden")
            self.assertFalse(self.js("$('replaceMotion').checked"))
            self.assertTrue(self.js("$('steps').innerText.includes('45')"))
            with patch.object(motion, "review", return_value=(graph, [edge])), \
                    patch("pages.buddy_edit.motion_page.confirm", return_value=False), \
                    patch.object(motion, "apply") as apply:
                self.page.on_apply_motion(False)
                apply.assert_not_called()
            self.assertTrue(self.js("!$('picker').open && $('fusion').getAttribute('aria-pressed') === 'true'"))
            self.js("$('prompt').value='Adjust speed'; $('replaceMotion').checked=true; $('color').click()")
            self.until("$('fusionTasks').hidden && !$('grading').hidden")
            self.js("$('prompt').value='Warm shadows'; $('fusion').click()")
            self.until("!$('motionPanel').hidden && $('prompt').value === 'Adjust speed'")
            self.assertFalse(self.js("$('replaceMotion').checked"))
            self.js("$('create').click()")
            self.until("$('motionPanel').hidden && !$('design').hidden && $('prompt').value === 'Build a dial'")
            self.js("$('animateExisting').click()")
            self.until("!$('plan').hidden && $('steps').innerText.includes('45') && $('prompt').value === 'Adjust speed'")
            self.js("$('picker').open = true; $('motionNone').click()")
            self.until("$('plan').hidden && $('send').disabled")
            self.js("$('color').click()")
            self.until("$('prompt').value === 'Warm shadows' && $('fusionTasks').hidden")

    def test_task_controls_fit_a_narrow_pane_and_busy_state_locks_navigation(self):
        self.page.resize(400, 640)
        self.until("innerWidth <= 400 && $('create').offsetHeight > 0")
        self.assertTrue(self.js("['fusionTasks','composeTools','examples'].every(id => "
                                "$(id).scrollWidth <= $(id).clientWidth + 1)"))
        self.page.busy = "Planning"
        self.page.web_ready()
        self.until("$('create').disabled && $('animateExisting').disabled && $('color').disabled")
        self.page.on_animate_existing()
        self.page.on_mode(True)
        self.assertFalse(self.page.animating or self.page.color)
        self.page.busy = ""
        self.page.web_ready()
        self.until("!$('create').disabled && !$('animateExisting').disabled && !$('color').disabled")

    def test_color_template_tracks_the_plan_and_can_be_switched(self):
        self.js("$('color').click()")
        self.until("!$('grading').hidden && $('filename').textContent.includes('4 nodes')")
        self.assertTrue(self.js("$('autoTemplate').hidden && !$('unload').hidden"))
        self.js("document.querySelector('#effects button').click()")
        self.until("$('filename').textContent.includes('5 nodes') && $('nodeOrder').textContent.endsWith('Tone curve')")
        self.js("$('unload').click()")
        self.until("$('unload').hidden && !$('autoTemplate').hidden")
        self.assertEqual(self.page.template, "")
        self.js("$('autoTemplate').click()")
        self.until("$('filename').textContent.includes('5 nodes')")
        self.assertIsNone(self.page.template)
