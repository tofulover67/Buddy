"""Live vectors publish complete layers only and preserve the last valid checkpoint."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import _paths  # noqa: F401
from pages.buddy_edit import live
from test_buddy_macro import scene


class LiveTests(unittest.TestCase):
    def test_streamed_groups_and_incomplete_tail(self):
        data = scene()
        group = data["layers"][0]
        data["layers"].append(dict(group, name='quoted " }, ]'))
        parts = []
        stream = live.Stream(parts.append)
        for char in "```json\n" + json.dumps(data):
            stream(char)
        self.assertEqual([len(s["layers"]) for s in parts], [1, 2])
        self.assertEqual(parts[-1], data)
        broken = dict(group, fill="untrusted")
        stream = live.Stream(parts.append)
        stream(json.dumps(dict(data, layers=[broken])))
        self.assertEqual(len(parts), 2)

    def test_truncated_scene_continues_after_last_complete_layer(self):
        data = scene()
        parts = []
        new = dict(name="Flag", rect=[60, 20, 20, 10], fill="#123456")
        raw = json.dumps(data)[:-2] + ', {"name": "Fl'

        def reply(prompt, messages, on_text=None):
            if on_text:
                on_text(raw)
                return Mock(content=raw)
            self.assertEqual(json.loads(messages[0]["content"])["existing"], data)
            self.assertIn("through 149", prompt)
            return Mock(content=json.dumps(dict(layers=[new])))

        client = Mock()
        client.chat.side_effect = reply
        steps, _ = live.design(client, "Add a flag", [], "", parts.append, 150)
        self.assertEqual(parts, [data])
        self.assertEqual(steps[0]["scene"]["layers"], data["layers"] + [new])
        self.assertEqual(client.chat.call_count, 2)

    def test_rejects_invalid_or_repeated_additions_and_honors_stop(self):
        from core.safe_http import RequestStop
        data = scene()
        for extra in (data, {"layers": []}, {"layers": data["layers"]},
                      {"layers": [{"name": "invalid"}]}, {"more": True, "layers": data["layers"]}):
            client = Mock()
            client.chat.side_effect = [Mock(content=json.dumps(dict(data, more=True))),
                                       Mock(content=json.dumps(extra))]
            with self.assertRaises(ValueError):
                live.design(client, "Add a flag", [], "", Mock(), 150)
            self.assertEqual(client.chat.call_count, 2)
        client = Mock()
        client.chat.return_value.content = json.dumps(dict(data, more=True))
        stop = RequestStop()
        with stop.watching(), self.assertRaises(InterruptedError):
            stop.cancel()
            live.design(client, "Add a flag", [], "", Mock(), 150)
        self.assertEqual(client.chat.call_count, 1)

    def test_backup_and_recovery(self):
        with tempfile.TemporaryDirectory() as d, patch.object(live, "folder", return_value=Path(d)):
            live.checkpoint(scene())
            with self.assertRaises(ValueError):
                live.checkpoint({})
            self.assertEqual(live.recover()["scene"], scene())

    def test_each_later_layer_uses_previous_branch(self):
        data = scene()
        data["layers"] *= 2
        text, name = live.layer_tools(data, 1, "Test", (1920, 1080), 150)
        self.assertNotIn("Artboard", text)
        self.assertNotIn("MediaOut", text)
        self.assertIn(name + " = Merge", text)
        self.assertIn('SourceOp = "TestV02Card"', text.split(" = Merge")[-1])
        self.assertNotIn('Card" } --', text)
        self.assertNotIn("]==]", text)

    def test_retarget_or_changed_prefix_halts_build(self):
        identity = (("project", "timeline", "clip"), 150, (1920, 1080), "MediaOut1")
        comp, item, out = Mock(), Mock(), Mock()
        out.Input.GetConnectedOutput.return_value = None
        with patch.object(live, "target", return_value=(identity, comp, item, out, "Clip")) as target:
            build = live.Build(Mock())
            build.accept(scene())
            with self.assertRaises(ValueError):
                build.accept(dict(scene(), background="#111111"))
            target.return_value = (("changed",), comp, item, out, "Clip")
            with self.assertRaises(ValueError):
                build.tick(True)
            comp.Execute.assert_not_called()

    def test_permission_revoked_stops_pending_writes(self):
        from pages.buddy_edit.live_page import LiveMixin
        view = Mock()
        view._allowed.return_value = False
        LiveMixin._advance(view)
        view.build.tick.assert_not_called()
        view._finish_live.assert_called_once()
