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
    return [("Ask", SimpleNamespace(tool_id="buddy_edit", is_placeholder=not available))]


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

    def test_invalid_draft_never_replaces_a_valid_one(self):
        agent = ManualAgent(None, Mock(), registry=registry())
        result = AgentResult()
        agent._dispatch(call("color", grade.NEUTRAL), result)
        agent._dispatch(call("color", dict(grade.NEUTRAL, saturation=99)), result)
        self.assertEqual(result.edits["color"].plan, grade.NEUTRAL)
        result = AgentResult()
        agent._dispatch(call("vectors", {"layers": []}), result)
        self.assertFalse(result.edits)

    def test_more_than_twenty_steps_only_in_extended_mode(self):
        for extended in (False, True):
            client = Mock()
            client.chat.side_effect = [Reply(tool_calls=[ToolCall(str(i), "describe_tool",
                                       dict(tool_id=str(i)))]) for i in range(23)] + [Reply(content="Done")]
            result = ManualAgent(None, client, long_tasks=extended).ask("Check tools.")
            if extended:
                self.assertEqual(result.answer, "Done")
            else:
                self.assertIn("tool steps", result.error)

    def test_repeated_results_pause_and_stop_is_honored(self):
        client = Mock()
        client.chat.return_value = Reply(tool_calls=[ToolCall("a", "describe_tool", dict(tool_id="audit"))])
        agent = ManualAgent(None, client, long_tasks=True)
        self.assertIn("same result", agent.ask("Check audit.").error)
        self.assertEqual(client.chat.call_count, 4)
        self.assertTrue(agent.ask("Stop", cancelled=lambda: True).cancelled)
        self.assertEqual(client.chat.call_count, 4)
