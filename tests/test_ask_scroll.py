"""Ask Buddy's transcript while an answer is being written: it follows the
newest line until the reader scrolls up - by however little - and then
stays where they put it until they come back down. The real page in an
offscreen web view; no model, no Resolve."""

import json
import os
import tempfile
import time
import unittest
from unittest import mock

import _paths  # noqa: F401

try:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QCoreApplication, QEventLoop, Qt, QTimer
    from PySide6.QtWidgets import QApplication
    from shiboken6 import delete
    from pages.manual_chat.page import ManualChatPage
    HAVE_QT = True
except ImportError:
    HAVE_QT = False

GAP = "(transcript.scrollHeight - transcript.scrollTop - transcript.clientHeight)"


class Host:
    connected = False
    shared_settings = {"theme": "Resolve"}

    def tool_settings(self, _tool, defaults):
        return defaults

    def theme_tokens(self):
        from core.theme import get_theme_tokens
        return get_theme_tokens("Resolve")


@unittest.skipUnless(HAVE_QT, "PySide6 not installed")
class ScrollTests(unittest.TestCase):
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
        self.page.resize(700, 500)
        self.page.show()
        deadline = time.monotonic() + 15
        while not self.js("typeof scrollToBottom === 'function' && typeof Buddy === 'object'"):
            if time.monotonic() > deadline:
                self.skipTest("the page didn't load")
        self.settle(1000)                                   # what Python sends a page that has just loaded

    def js(self, code):
        loop, result = QEventLoop(), {}
        self.page.view.page().runJavaScript(code, 0, lambda value: (result.update(value=value), loop.quit()))
        QTimer.singleShot(5000, loop.quit)
        loop.exec()
        return result.get("value")

    def settle(self, ms=250):
        """Long enough for the frames in which the page scrolls and hears of it."""
        loop = QEventLoop()
        QTimer.singleShot(ms, loop.quit)
        loop.exec()

    def write(self, lines):
        html = "".join(f"<p>Line {n}</p>" for n in range(lines))
        # The page, once loaded, is sent where the conversation stands - no
        # draft - and on a slow runner that can land after this one: again.
        deadline = time.monotonic() + 10
        while True:
            self.js(f"Buddy.receive('stream', {json.dumps({'html': html})})")
            self.settle()
            if not self.js("document.getElementById('draft').hidden") or time.monotonic() > deadline:
                break

    def test_scrolling_up_while_an_answer_is_written_stays_put(self):
        self.write(80)
        self.assertTrue(self.js("following"))
        self.assertLess(self.js(GAP), 3)                    # following: the newest line is in view

        # A nudge up, well inside what used to count as "still at the bottom".
        self.js("transcript.style.scrollBehavior = 'auto'; transcript.scrollTop -= 25")
        self.settle()
        self.assertFalse(self.js("following"))
        top = self.js("transcript.scrollTop")
        self.write(120)                                     # the answer goes on
        self.assertEqual(self.js("transcript.scrollTop"), top)
        self.assertGreater(self.js(GAP), 25)

        # Back down to the newest line: following again.
        self.js("transcript.scrollTop = transcript.scrollHeight")
        self.settle()
        self.assertTrue(self.js("following"))
        self.write(160)
        self.assertLess(self.js(GAP), 3)

    def test_the_wheel_stops_the_following_at_once(self):
        self.write(80)
        self.js("transcript.dispatchEvent(new WheelEvent('wheel', {deltaY: -40}))")
        self.assertFalse(self.js("following"))

    def test_a_draft_taken_back_is_not_the_reader_scrolling_up(self):
        self.write(80)
        self.write(60)                                      # shorter: the transcript moves up with it
        self.assertTrue(self.js("following"))
        self.write(100)
        self.assertLess(self.js(GAP), 3)

    def test_job_review_and_apply_are_bound_to_the_original_target(self):
        from pages.manual_chat import operations as ops
        from types import SimpleNamespace
        page = self.page
        page.host.pages = {"data_graphics": SimpleNamespace()}
        page.settings["allow_project_writes"] = True
        controller = mock.Mock()
        page.host.ensure_connected = lambda: controller
        project = controller.current_project.return_value
        timeline = project.GetCurrentTimeline.return_value
        timeline.GetUniqueId.return_value = "a"
        timeline.GetName.return_value = "Timeline"
        timeline.GetCurrentTimecode.return_value = "01:00:10:00"
        project.GetName.return_value = "Project"
        project.GetUniqueId.return_value = "p"
        req = ops.validate(ops.OPS, "counter", dict(start=0, end=5, seconds=1))
        self.assertTrue(self.js("!$('toolsToggle') && !$('toolShelf') && !!$('shareNames')"))
        click = "$('jobs').querySelector('button.accent').click()"
        with mock.patch("pages.manual_chat.tool_jobs.run_resolve", return_value="Added.") as run:
            for case in ("switch", "revoke", "apply"):
                page.settings["allow_project_writes"] = True
                page._show_jobs([req])
                self.settle()
                self.js(click)
                self.settle()
                self.assertEqual(page._jobs[0].stage, "ready")
                self.assertIn("Timeline", self.js("$('jobs').innerText"))
                stale = dict(id=page._jobs[0].serial, action="run")
                if case == "revoke":
                    page.settings["allow_project_writes"] = False
                    page._on_writes_revoked()
                    page.on_chat_job(stale)
                    run.assert_not_called()
                    continue
                if case == "switch":
                    timeline.GetUniqueId.return_value = "b"
                self.js(click)
                self.settle()
                page.on_chat_job(stale)
                if case == "switch":
                    self.assertEqual(page._jobs[0].stage, "failed")
                    run.assert_not_called()
                else:
                    run.assert_called_once()
                    self.assertEqual(page._jobs[0].stage, "done")
            page.on_new_chat(None)
            self.assertFalse(page._jobs)

    def test_automation_runs_in_chat_with_overwrite_disabled(self):
        from pages.manual_chat import operations as ops
        page = self.page
        subtitles = mock.Mock(is_placeholder=False)
        subtitles.automation_steps.return_value = [dict(id="transcribe", label="Transcribe", options=[
            dict(key="replace", kind="check", default=True), dict(key="place", kind="check", default=True)])]
        subtitles.run_automation_step.side_effect = lambda key, opts, step: step.done("Finished.")
        page.host.pages = {"transcribe": subtitles}
        page.host.ensure_connected = mock.Mock()
        page.settings["allow_project_writes"] = True
        page._show_jobs([ops.Request("transcribe", {})])
        card = page._jobs[0]
        page.on_chat_job(dict(id=card.serial, action="review"))
        self.settle()
        self.assertEqual(card.stage, "ready")
        self.assertIs(card.options["replace"], False)
        page.on_chat_job(dict(id=card.serial, action="run", options={"replace": True}))
        self.settle()
        self.assertEqual(card.stage, "done")
        self.assertEqual(card.note, "Finished.")
        self.assertIs(subtitles.run_automation_step.call_args.args[1]["replace"], False)
        self.assertFalse(page._sending)

    def test_live_inspector_moves_the_same_preview_and_keeps_typed_text(self):
        from pages.manual_chat.edit_tools import Draft
        from pages.buddy_edit import grade
        page = self.page
        page.settings["allow_project_writes"] = True
        page._show_edits({"color": Draft("color", grade.NEUTRAL)})
        self.settle()
        self.js("window.oldCard = document.querySelector('.editCard'); $('input').value='Keep this draft'")
        self.assertTrue(self.js("!!oldCard && transcript.contains(oldCard)"))
        for width in (980, 400):
            page.resize(width, 690)
            self.js("$('inspectorToggle').click()")
            self.settle()
            self.assertTrue(page.settings["chat_inspector"])
            self.assertTrue(self.js("$('inspector').contains(oldCard) && $('input').value==='Keep this draft'"))
            self.assertTrue(self.js("$('workspace').scrollWidth <= $('workspace').clientWidth + 1"))
            self.js("$('inlineChat').click()")
            self.settle()
            self.assertTrue(self.js("transcript.contains(oldCard) && $('inspector').hidden"))
        self.js("$('longTasks').click()")
        self.settle()
        self.assertTrue(page.settings["long_tasks"])

    def test_node_edit_is_bound_to_local_confirmation(self):
        from pages.manual_chat.edit_tools import Draft
        from pages.buddy_edit import fusion_nodes
        page = self.page
        page.settings["allow_project_writes"] = True
        page.host.ensure_connected = mock.Mock()
        scene = mock.Mock()
        scene.graph.label = "Sample comp"
        scene.key.return_value = ("Shape", "EllipseMask")
        scene.details = {0: {"editable": {"Width": {"value": .2}}}}
        draft = Draft("nodes", [dict(node=0, control="Width", value=.3)], scene)
        with mock.patch.object(fusion_nodes, "review", return_value=scene), \
                mock.patch("pages.manual_chat.edit_card.confirm", side_effect=[False, True]) as confirm, \
                mock.patch.object(fusion_nodes, "apply") as apply:
            page._show_edits({"nodes": draft})
            self.settle()
            self.assertIn("Shape", self.js("$('editCards').innerText"))
            self.assertIn("Width", self.js("$('editCards').innerText"))
            apply.assert_not_called()
            click = "document.querySelector('[data-kind=nodes] [data-op=review]').click()"
            self.js(click)
            self.settle()
            confirm.assert_called_once()
            apply.assert_not_called()
            self.js(click)
            self.settle()
            apply.assert_called_once()
            self.assertTrue(self.js("!!document.querySelector('[data-kind=nodes] [data-op=dismiss]')"))
            self.assertFalse(page._sending)
            self.assertIsNotNone(page._fusion_focus)
            page.on_new_chat(None)
            self.assertIsNone(page._fusion_focus)

    def test_dismiss_finished_edits_while_streaming(self):
        from pages.manual_chat.edit_tools import Draft
        from pages.buddy_edit import grade
        page = self.page
        page.settings["allow_project_writes"] = True
        page._show_edits({"motion": Draft("motion", []), "color": Draft("color", grade.NEUTRAL)})
        motion = page._edit_cards["motion"]
        color = page._edit_cards["color"]
        motion.note = "Motion added."
        motion.web_ready()
        page._set_sending(True)
        self.settle()
        dismiss = "document.querySelector('[data-kind=motion] .shelfHead button')"
        self.assertFalse(self.js(dismiss + ".disabled"))
        self.assertTrue(self.js("document.querySelector('[data-kind=color] [data-op=discard]').disabled"))
        self.assertTrue(self.js("document.querySelector('[data-kind=color] [data-op=review]').disabled"))
        for op in ("discard", "dismiss"):
            page.on_chat_edit(dict(kind="color", id=color.serial, op=op))
        self.assertIs(page._edit_cards["color"], color)
        self.js(dismiss + ".click()")
        self.settle()
        self.assertNotIn("motion", page._edit_cards)
        self.assertFalse(self.js("!!document.querySelector('[data-kind=motion]')"))
        self.assertTrue(page._sending)
        self.assertTrue(self.js("sending"))

        # A later result in the inspector survives a delayed click on the old one.
        self.js("$('inspectorToggle').click()")
        page._show_edits({"motion": Draft("motion", [])})
        replacement = page._edit_cards["motion"]
        stale = dict(kind="motion", id=motion.serial, op="dismiss")
        page.on_chat_edit(stale)
        self.assertIs(page._edit_cards["motion"], replacement)
        replacement.busy = "Working"
        replacement.web_ready()
        self.settle()
        self.assertTrue(self.js(dismiss + ".disabled"))
        page.on_chat_edit(dict(stale, id=replacement.serial))
        self.assertIs(page._edit_cards["motion"], replacement)
        replacement.busy = ""
        replacement.web_ready()
        self.settle()
        self.assertTrue(self.js("$('inspector').contains(" + dismiss + ")"))
        self.js(dismiss + ".click()")
        self.settle()
        self.assertNotIn("motion", page._edit_cards)
        self.assertTrue(page._sending)
        page._set_sending(False)
        self.settle()
        self.assertFalse(self.js("document.querySelector('[data-kind=color] [data-op=review]').disabled"))

    def test_close_finished_job_while_streaming_keeps_pending_job(self):
        from pages.manual_chat import operations as ops
        from types import SimpleNamespace
        page = self.page
        page.host.pages = {"data_graphics": SimpleNamespace()}
        page.settings["allow_project_writes"] = True
        req = ops.validate(ops.OPS, "counter", dict(start=0, end=5, seconds=1))
        page._show_jobs([req, req])
        finished, pending = page._jobs
        finished.stage = "done"
        page._set_sending(True)
        page._push_jobs()
        self.settle()
        self.assertTrue(self.js("$('jobs').querySelector('button.accent').disabled"))
        for action in ("discard", "close"):
            page.on_chat_job(dict(id=pending.serial, action=action))
        self.js("$('jobs').querySelector('button').click()")
        self.settle()
        self.assertEqual(page._jobs, [pending])
        self.assertTrue(page._sending)
        page._set_sending(False)

    def test_review_reaches_confirm_and_cannot_apply_a_stale_card(self):
        from pages.manual_chat.edit_tools import Draft
        from pages.buddy_edit import grade, color_page
        page = self.page
        page.settings["allow_project_writes"] = True
        draft = {"color": Draft("color", grade.NEUTRAL)}
        page._show_edits(draft)
        old = page._edit_cards["color"].serial
        page._show_edits(draft)
        self.settle()
        with mock.patch.object(page.host, "ensure_connected", create=True), \
                mock.patch.object(color_page.color_resolve, "target", return_value=(mock.Mock(), (), "Clip")), \
                mock.patch.object(color_page, "confirm", return_value=False) as confirm, \
                mock.patch.object(color_page.color_resolve, "apply") as apply:
            page.on_chat_edit(dict(kind="color", id=old, op="review"))
            confirm.assert_not_called()
            self.js("document.querySelector('[data-kind=color] [data-op=review]').click()")
            self.settle()
            confirm.assert_called_once()
            apply.assert_not_called()
            self.assertFalse(page._sending)
            page._on_writes_revoked()
            self.settle()
            self.assertFalse(page._edit_cards)
            self.assertFalse(self.js("!!document.querySelector('.editCard')"))


if __name__ == "__main__":
    unittest.main()
