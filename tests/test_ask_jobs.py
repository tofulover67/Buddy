"""Agent operations never acquire a page reference or an apply capability."""
import json
import unittest
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch

import _paths  # noqa: F401
from pages.manual_chat import operations as ops, tool_jobs
from pages.manual_chat.agent import ManualAgent, AgentResult
from pages.manual_chat.llm import ToolCall, Reply


class JobTests(unittest.TestCase):
    def agent(self, *keys, reads=True, writes=True, client=None):
        registry = [("test", NS(tool_id=ops.OPS[k].tool)) for k in keys]
        return ManualAgent(None, client or Mock(), Mock(), registry, allow_reads=reads,
                           allow_writes=writes, operations=ops.OPS)

    def ask(self, agent, key, **opts):
        self.result = AgentResult()
        return agent._dispatch(ToolCall("1", "use_buddy_tool", dict(
            operation=key, options=json.dumps(opts))), self.result)

    def test_calculations_need_no_project(self):
        agent = self.agent("contrast", reads=False)
        result = self.ask(agent, "contrast", text="#ffffff", background="#000000")
        self.assertEqual(json.loads(result)["wcag"], 21)
        colors = self.ask(agent, "harmony", base="#2188AB", count=4, rule="Analogous")
        self.assertEqual(len(json.loads(colors)), 4)
        agent.connect_resolve.assert_not_called()

    def test_reads_stop_at_consent(self):
        agent = self.agent("chapters", reads=False)
        self.assertEqual(self.ask(agent, "chapters"), agent.NOT_ALLOWED_TO_READ)
        agent.connect_resolve.assert_not_called()

    def test_chapters_use_the_tool_without_raw_notes(self):
        agent = self.agent("chapters")
        markers = {0: {"name": "Opening", "note": "private"}, 500: {"name": "End"}}
        with patch("pages.youtube_chapters.resolve_ext.read_current", return_value=(markers, 25, 900, "Title")):
            result = self.ask(agent, "chapters")
        self.assertIn("00:20 - End", result)
        self.assertNotIn("private", result)
        self.assertFalse(self.result.jobs)

    def test_no_hidden_commands_paths_or_replacement(self):
        agent = self.agent("graph", "design")
        for op, params in [("send", {}), ("images", {"bin_name": "Art"}),
                           ("counter", dict(start=0, end=4, seconds=2, replace=True)),
                           ("graph", dict(rows=[dict(label="A", value=-1)], seconds=2, shape="bars")),
                           ("design", dict(layers=[dict(kind="image", path="photo.png")], seconds=2))]:
            self.ask(agent, op, **params)
            self.assertFalse(self.result.jobs, op)

    def test_full_round_trip_proposes_but_cannot_dispatch(self):
        client = Mock()
        opts = dict(start=10, end=42, seconds=4)
        call = ToolCall("call", "use_buddy_tool", dict(operation="counter", options=json.dumps(opts)))
        client.chat.side_effect = [Reply(tool_calls=[call, call]), Reply(content="Ready to review.")]
        agent = self.agent("counter", client=client)
        with patch("pages.data_graphics.place.counter") as place:
            result = agent.ask("Draw a counter.")
            self.assertFalse(result.error)
            self.assertEqual(len(result.jobs), 1)
            place.assert_not_called()
            agent.connect_resolve.assert_not_called()
        self.assertIn("disabled", self.ask(self.agent("counter", writes=False), "counter", **opts))
        self.assertFalse(self.result.jobs)

    def test_new_graphics_are_additive(self):
        for key, options, module in [
                ("graph", dict(shape="bars", rows=[dict(label="A", value=12)]), "data_graphics.place.bars"),
                ("counter", dict(start=0, end=42), "data_graphics.place.counter"),
                ("design", dict(layers=[dict(kind="text", text="Hello", x=5, y=10, w=400, h=80,
                                             color="#abcdef")]), "design.place.add")]:
            req = ops.validate(ops.OPS, key, dict(options, seconds=2))
            with patch("pages." + module, return_value=dict(start=0, track=4)) as place:
                self.assertIn("V4", tool_jobs.run_resolve(None, key, req.options, {}, {}))
                self.assertIs(place.call_args.kwargs["replace"], False)

    def test_private_defaults_unavailable_steps_and_overwrites_are_not_advertised(self):
        spec = dict(id="transcribe", label="Make subtitles", options=[
            dict(key="language", kind="select", choices=[dict(id="en")]),
            dict(key="replace", kind="check"), dict(key="folder", kind="folder", default="private")])
        catalog = ops.catalog_for(NS(pages=dict(transcribe=NS(automation_steps=lambda: [spec]),
                                              audit=NS(is_placeholder=True))))
        self.assertEqual(set(catalog), {"transcribe"})
        guide = ops.guide(catalog, "transcribe")
        for field in ("private", "folder", "replace"):
            self.assertNotIn(field, guide)
        for bad in ({"replace": True}, {"language": "missing"}, {"folder": "elsewhere"}):
            with self.assertRaises(ValueError):
                ops.validate(catalog, "transcribe", bad)

    def test_save_workflow_refuses_arbitrary_page_methods(self):
        for op in ("open_file", "save_workflow", "tracking"):
            with self.assertRaises(ValueError):
                ops.validate(ops.OPS, "save_workflow", dict(name="Test", steps=[dict(operation=op, options={})]))

    def test_animation_creates_one_new_comp_and_preserves_inspector_and_existing_work(self):
        from test_motion_presets import Item, chain
        from pages.manual_chat import media_jobs
        item = Item(Pan=87, ZoomX=1.25)
        original = item.GetProperty()
        options = dict(preset="pop", way="both")
        ops.validate(ops.OPS, "animate", options)
        item.GetUniqueId = lambda: "clip"
        item.GetStart = lambda: 0
        item.GetEnd = item.GetDuration = lambda: 120
        item.GetTrackTypeAndIndex = lambda: ("video", 1)
        item.GetMediaPoolItem = lambda: NS(GetClipProperty=lambda k: "Video")
        timeline = NS(GetSelectedClips=lambda: [item], GetIsTrackLocked=lambda *_: False, GetSetting=lambda *_: "24")
        controller = NS(current_project=lambda: NS(GetCurrentTimeline=lambda: timeline))
        snapshot = {"Clip": media_jobs.animation_clip(timeline)[1]}
        media_jobs.animate(controller, options, snapshot)
        self.assertEqual(chain(item.comps[0]), ["MediaOut1", "BuddyMotion", "MediaIn1"])
        self.assertEqual(item.GetProperty(), original)
        with self.assertRaises(ValueError):
            media_jobs.animate(controller, options, snapshot)
        self.assertEqual(item.GetProperty(), original)
        self.assertEqual(len(item.comps), 1)

    def test_relink_skips_online_and_ambiguous_and_refuses_changed_file(self):
        import tempfile
        from pathlib import Path
        from test_media_relink import Clip
        from pages.manual_chat import media_jobs
        from pages.media_relink import resolve_ext as media
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "two").mkdir()
            for name in ("one.mov", "ambiguous.mov", "two/ambiguous.mov", "online.mov"):
                (root / name).touch()
            clips = [(Clip(name, str(root / "old" / name)), "Takes") for name in ("one.mov", "ambiguous.mov")]
            clips.append((Clip("online.mov", str(root / "online.mov")), "Takes"))
            with patch.object(media, "scan_current_bin", return_value=clips):
                plan = media_jobs.relink_plan(None, folder, lambda: False)
                self.assertEqual([r["name"] for r in plan["rows"]], ["one.mov"])
                (root / "one.mov").write_bytes(b"changed")
                with self.assertRaises(ValueError):
                    media_jobs.relink(None, {"Files": plan})
                self.assertIn("old", clips[0][0].path)

    def test_beat_grid_respects_bounds_and_existing_markers(self):
        from pages.manual_chat import media_jobs
        timeline = NS(GetStartFrame=lambda: 100, GetEndFrame=lambda: 150,
                      GetSetting=lambda _: 24, GetMarkers=lambda: {12: {"name": "keep"}})
        card = NS(request=ops.Request("grid", {}), options=dict(bpm=120, count=10))
        snapshot = {}
        media_jobs.targets(None, timeline, card, snapshot)
        self.assertEqual(snapshot["Markers"]["frames"], [0, 24, 36, 48])

    def test_saved_workflows_cannot_ask_to_overwrite_subtitles(self):
        spec = dict(id="transcribe", label="Make subtitles", options=[
            dict(key="replace", kind="check", default=True), dict(key="place", kind="check", default=True)])
        host = NS(pages={"transcribe": NS(automation_steps=lambda: [spec])})
        page = Mock(host=host)
        page.catalog.return_value = {("transcribe", "transcribe"): spec}
        page.automations.return_value = []
        tool_jobs.save_workflow(page, dict(name="Captions", steps=[dict(operation="transcribe", options={})]))
        self.assertIs(page.automations()[0]["steps"][0]["options"]["replace"], False)
        page._start.assert_not_called()

    def test_web_cannot_receive_a_model_destination(self):
        from pages.manual_chat.agent import PREFILL_TOOLS
        self.assertNotIn("web", PREFILL_TOOLS)
        self.assertNotIn("browse", ops.OPS)
        with self.assertRaises(ValueError):
            ops.validate(ops.OPS, "show_web", {"query": "https://example.com"})
        page = Mock()
        tool_jobs.run_interactive(Mock(), page, "show_web", {})
        page.prefill.assert_not_called()

    def test_supported_tools_are_covered(self):
        from core.tools_kb import load_tools
        from registry import REGISTRY
        keys = {t.tool_id for t in load_tools(REGISTRY) if t.is_available}
        covered = {op.tool for op in ops.OPS.values()} | set(ops.AUTOMATION)
        required = {c.tool_id for _, c in REGISTRY if not c.is_placeholder} - {"manual_chat", "buddy_edit"}
        self.assertFalse(required - (keys & covered))
