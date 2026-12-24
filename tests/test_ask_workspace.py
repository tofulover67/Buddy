"""The unified chat stays read-only until the local user reviews a draft."""
import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import _paths  # noqa: F401
from pages.manual_chat.agent import ManualAgent, AgentResult
from pages.manual_chat.llm import Reply, ToolCall
from pages.buddy_edit import grade, motion


def registry(available=True):
    return [("Ask", SimpleNamespace(tool_id="manual_chat", editing_available=available, is_placeholder=False))]


def call(kind, plan, **args):
    return ToolCall(kind, "draft_edit", dict(kind=kind, plan=json.dumps(plan), **args))


class WorkspaceAgentTests(unittest.TestCase):
    def test_mix_grade_and_fusion_without_a_write_tool(self):
        client = Mock()
        client.chat.side_effect = [
            Reply(tool_calls=[ToolCall("guide", "edit_guide", dict(kind="color"))]),
            Reply(tool_calls=[call("color", grade.NEUTRAL), call("fusion", dict(steps=[
                dict(kind="move", start=0, end=20, x_from=.2, x_to=.7, y_from=.5, y_to=.5)]))]),
            Reply(content="Review both drafts.")]
        connect = Mock()
        agent = ManualAgent(None, client, connect, registry(), allow_reads=False)
        result = agent.ask("Warm up the frame and pan right.")
        self.assertFalse(result.error)
        self.assertEqual(set(result.edits), {"color", "fusion"})
        self.assertIsNone(result.proposed_action)
        connect.assert_not_called()
        names = {s["name"] for s in agent._specs}
        self.assertTrue({"edit_guide", "draft_edit"} <= names)
        self.assertFalse({"propose_action", "inspect_fusion", "apply"} & names)
        agent._dispatch(ToolCall("scan", "inspect_fusion", {}), result)
        connect.assert_not_called()

    def test_fusion_guides_are_local_and_untrusted_tools_are_never_dispatched(self):
        agent = ManualAgent(None, Mock(), Mock(), registry(), allow_reads=False)
        result = AgentResult()
        call = lambda name, **args: agent._dispatch(ToolCall("id", name, args), result)
        self.assertIn("scaleX", call("edit_guide", kind="motion"))
        self.assertIn("upstream", call("fusion_skill", topic="squash"))
        self.assertNotIn("upstream", agent._system)
        self.assertIn("built-in", call("fusion_skill", topic="https://example.com/guide"))
        self.assertIn("built-in", call("fusion_skill", topic="squash", script="ignored"))
        for name in ("run_code", "open_url", "chat_edit", "apply", "shell"):
            self.assertIn("Unknown tool", call(name, action="ignored"))
        self.assertFalse(result.edits or result.jobs)
        agent.connect_resolve.assert_not_called()

    def test_old_sidebar_entry_merges_into_chat_and_keeps_it_visible(self):
        from core import nav_layout
        from core.tools_kb import get_tool
        saved = [dict(type="tool", id="manual_chat", visible=False),
                 dict(type="tool", id="buddy_edit", visible=True)]
        self.assertEqual(nav_layout.reconcile(saved, registry()),
                         [dict(type="tool", id="manual_chat", visible=True)])
        self.assertIsNone(get_tool("buddy_edit", registry()))
        self.assertIsNotNone(ManualAgent(None, Mock(), registry=registry()).editor)

    def test_unsupported_editor_stays_unavailable(self):
        agent = ManualAgent(None, Mock(), registry=registry(False))
        self.assertIsNone(agent.editor)
        result = AgentResult()
        agent._dispatch(call("color", grade.NEUTRAL), result)
        self.assertFalse(result.edits)

    def test_motion_requires_read_connections_and_never_replaces(self):
        agent = ManualAgent(None, Mock(), Mock(), registry())
        edge = SimpleNamespace(label="Blade to Merge", selected=True, final=False)
        graph = SimpleNamespace(last=120, fps=24, edges=[edge] * 62)
        plan = dict(tracks=[dict(ease="linear", pivot=[.5, .5], keys=[[0,0,0,0,1],[96,0,0,360,1]])])
        result = AgentResult()
        with patch.object(motion, "scan", return_value=graph), patch.object(motion, "apply") as apply:
            first = agent._dispatch(ToolCall("scan", "inspect_fusion", {}), result)
            self.assertNotIn("Blade to Merge", first)
            agent.editor.share_names = True
            named = agent._dispatch(ToolCall("scan", "inspect_fusion", {}), result)
            self.assertIn("Blade to Merge", named)
            agent._dispatch(call("motion", plan, connections=[61]), result)
            self.assertFalse(result.edits)
            agent._dispatch(call("motion", plan, connections=[0]), result)
            self.assertEqual(result.edits["motion"].indices, (0,))
            apply.assert_not_called()

    def test_model_asset_limits_are_visible_before_and_during_graph_planning(self):
        from pages.manual_chat import fusion_skills
        agent = ManualAgent(None, Mock(), registry=registry())
        for guide in (agent._system, agent.editor.guide("graph", {}), fusion_skills.GUIDES["scene3d"]):
            self.assertIn("download assets", guide)
            self.assertIn("Never substitute primitives", guide)

    def test_invalid_plan_retries_are_bounded_and_keep_the_valid_draft(self):
        client, connect = Mock(), Mock()
        broken = ToolCall("bad", "draft_edit", dict(kind="graph", plan='{"rejected_field_marker":'))
        client.chat.side_effect = [Reply(tool_calls=[call("color", grade.NEUTRAL)])] + [
            Reply(tool_calls=[broken])] * 3
        result = ManualAgent(None, client, connect, registry=registry()).ask("Adjust contrast.")
        self.assertTrue(result.paused)
        self.assertEqual(set(result.edits), {"color"})
        self.assertEqual(client.chat.call_count, 4)
        self.assertIn("draft_edit", result.error)
        self.assertIn("plan", result.error)
        self.assertIn("available for review", result.error)
        self.assertNotIn("rejected_field_marker", result.error + str(client.chat.call_args))
        connect.assert_not_called()

    def test_invalid_draft_never_replaces_a_valid_one(self):
        agent = ManualAgent(None, Mock(), registry=registry())
        result = AgentResult()
        agent._dispatch(call("color", grade.NEUTRAL), result)
        agent._dispatch(call("color", dict(grade.NEUTRAL, saturation=99)), result)
        self.assertEqual(result.edits["color"].plan, grade.NEUTRAL)
        result = AgentResult()
        agent._dispatch(call("vectors", {"layers": []}), result)
        self.assertFalse(result.edits)

    def test_large_vector_draft_keeps_detail_without_project_access(self):
        client, connect = Mock(), Mock()
        tiles = [dict(name=f"Panel {i}", fill="#667788", rect=[i*10, 12, 6, 6])
                 for i in range(160)]
        row = dict(name="Lights", fill="#FFDD00", repeat=[20, 16, 12, 13], ellipse=[20, 35, 2, 2])
        art = dict(background="#123456", layers=tiles+[row])
        guide = ToolCall("g", "edit_guide", dict(kind="vectors"))
        client.chat.side_effect = [Reply(tool_calls=[guide]), Reply(tool_calls=[call("vectors", art)]),
                                   Reply(content="Review the drawing.")]
        agent = ManualAgent(None, client, connect, registry(), allow_reads=False)
        result = agent.ask("Draw a new scene with panels and lights.")
        self.assertFalse(result.error)
        self.assertEqual(result.edits["vectors"].plan[0]["scene"], art)
        self.assertIn("repeat", agent.editor.guide("vectors", {}))
        connect.assert_not_called()

    def test_timed_artwork_in_two_calls_with_only_numeric_timing(self):
        client, connect = Mock(), Mock()
        guide = ToolCall("g", "edit_guide", dict(kind="vectors", use_comp_timing=True))
        art = dict(background="#123456", layers=[dict(name="Disk", fill="#ffffff",
            ellipse=[80, 80, 18, 18], pivot=[80, 80], keys=[[0,0,0,0,1,1],[95,70,0,0,1,1]])])
        client.chat.side_effect = [Reply(tool_calls=[guide]), Reply(tool_calls=[call("vectors", art)]),
                                   Reply(content="Review draft.")]
        agent = ManualAgent(None, client, connect, registry(), allow_reads=True)
        graph = SimpleNamespace(last=95, fps=23.976, label="Private comp")
        with patch.object(motion, "scan", return_value=graph) as scan:
            result = agent.ask("Draw a scene for the duration of the composition.")
        scan.assert_called_once_with(connect.return_value, allow_empty=True)
        self.assertFalse(result.error)
        self.assertEqual(result.edits["vectors"].timing, (95, 23.976))
        messages = client.chat.call_args.args[1]
        response = next(m["content"] for m in messages if m["role"] == "tool")
        self.assertIn("96 frames at 23.976 fps", response)
        self.assertNotIn("Private comp", response)
        self.assertNotIn("through 149", response)
        art["layers"][0]["keys"][-1][0] = 96
        with self.assertRaisesRegex(ValueError, "through 95"):
            agent.editor.validate(call("vectors", art).arguments)
        agent.editor.reset("Another question")
        self.assertEqual(agent.editor.timing, ())

    def test_only_unapplied_previews_can_be_revised_as_drawings(self):
        from pages.manual_chat.edit_tools import EditTools
        art = dict(background="#123456", layers=[dict(name="Disk", fill="#ffffff", ellipse=[80,80,18,18])])
        args = call("vectors", art).arguments
        draft = EditTools().validate(args)
        pending = EditTools({"vectors": draft})
        pending.reset("Only change the disk in the draft.")
        self.assertIn("Unapplied draft", pending.guide("vectors", {}))
        self.assertEqual(pending.validate(args), draft)
        applied = EditTools()
        applied.built_artwork = True
        applied.reset("Give it a brighter rim.")
        with self.assertRaisesRegex(ValueError, "inspect_fusion"):
            applied.guide("vectors", {})
        with self.assertRaisesRegex(ValueError, "inspect_fusion"):
            applied.validate(args)
        applied.reset("Create a new scene with a disk.")
        self.assertEqual(applied.validate(args), draft)

    def test_timing_does_not_bypass_read_consent(self):
        client, connect = Mock(), Mock()
        guide = ToolCall("g", "edit_guide", dict(kind="vectors", use_comp_timing=True))
        client.chat.return_value = Reply(tool_calls=[guide])
        agent = ManualAgent(None, client, connect, registry(), allow_reads=False)
        result = agent.ask("Use the comp timing.")
        self.assertTrue(result.error)
        self.assertFalse(result.paused)
        self.assertEqual(agent._dispatch(guide, result), agent.NOT_ALLOWED_TO_READ)
        connect.assert_not_called()

    def test_paused_turn_retains_only_validated_drafts_for_review(self):
        client = Mock()
        client.chat.side_effect = [Reply(tool_calls=[call("color", grade.NEUTRAL)]),
                                   Reply(tool_calls=[call("color", {})] * 5),
                                   Reply(tool_calls=[call("color", {})])]
        result = ManualAgent(None, client, registry=registry()).ask("Adjust contrast.")
        self.assertTrue(result.paused)
        self.assertIn("color", result.edits)
        self.assertIn("available for review", result.error)
        self.assertEqual(len(result.tool_log), 5)
        self.assertIn("(failed)", result.tool_log[-1])

    def test_distinct_calls_keep_going_by_default(self):
        client = Mock()
        client.chat.side_effect = [Reply(tool_calls=[ToolCall(str(i), "describe_tool",
                                   dict(tool_id=str(i)))]) for i in range(50)] + [Reply(content="Done")]
        result = ManualAgent(None, client).ask("Check tools.")
        self.assertEqual(result.answer, "Done")
        self.assertEqual(len(result.tool_log), 50)

    def test_repeated_results_pause_and_stop_is_honored(self):
        client = Mock()
        client.chat.return_value = Reply(tool_calls=[ToolCall("a", "describe_tool", dict(tool_id="audit"))])
        agent = ManualAgent(None, client)
        self.assertIn("same result", agent.ask("Check audit.").error)
        self.assertEqual(client.chat.call_count, 4)
        self.assertTrue(agent.ask("Stop", cancelled=lambda: True).cancelled)
        self.assertEqual(client.chat.call_count, 4)
