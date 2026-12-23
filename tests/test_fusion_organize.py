"""Reviewed flow cleanup on a synthetic, already animated third-party graph."""
import unittest
from unittest.mock import Mock, patch

import _paths  # noqa: F401
import test_buddy_motion as fixture
from test_ask_workspace import call, registry
from pages.buddy_edit import fusion_nodes, fusion_organize as organize, motion
from pages.manual_chat import edit_card
from pages.manual_chat.agent import ManualAgent
from pages.manual_chat.llm import Reply, ToolCall


class OrganizeTests(unittest.TestCase):
    def setUp(self):
        fixture.MotionTests.setUp(self)
        self.flow = self.comp.CurrentFrame.FlowView
        self.points = {n: (i*3+.05, 20-i*3) for i, n in enumerate(self.comp.tools.values())}
        self.flow.GetPosTable.side_effect = lambda t: dict(enumerate(self.points[t], 1))
        self.flow.SetPos.side_effect = self.move
        self.comp.Paste = Mock(side_effect=self.paste)
        self.comp.StartUndo = Mock()
        self.comp.EndUndo = Mock()
        self.overlay = self.comp.AddTool("TextPlus")
        self.points[self.overlay] = (-2, 7)
        self.merge.Foreground.ConnectTo(self.overlay.Output)
        self.scene = fusion_nodes.Inventory(motion.scan(self.controller))
        self.plan = organize.draft(self.scene, {})

    def move(self, tool, x, y):
        self.points[tool] = (x, y)

    def paste(self, data):
        (name, body), = data["Tools"].items()
        self.assertEqual(body["__ctor"], "Underlay")
        self.assertEqual(set(body), {"__ctor", "NameSet", "Colors", "ViewInfo"})
        t = self.comp.AddTool("Underlay")
        t.SetAttrs({"TOOLS_Name": name})
        t.GetData = lambda: None
        t.SaveSettings = lambda: {"Tools": {t.name: body}}

    def apply(self, allowed=lambda: True):
        organize.apply(self.controller, self.scene, self.plan, allowed)

    def test_provider_can_only_request_a_local_draft(self):
        client = Mock()
        client.chat.side_effect = [
            Reply(tool_calls=[ToolCall("s", "inspect_fusion", {})]),
            Reply(tool_calls=[ToolCall("g", "edit_guide", dict(kind="layout"))]),
            Reply(tool_calls=[call("layout", {})]),
            Reply(content="Review the groups.")]
        agent = ManualAgent(None, client, lambda: self.controller, registry(), allow_reads=True)
        result = agent.ask("Organize the nodes in my Fusion comp without changing the image.")
        self.assertFalse(result.error)
        self.assertEqual(result.edits["layout"].plan, self.plan)
        self.assertNotIn(self.overlay.name, agent.editor.guide("layout", result.edits))
        for obj in ({"positions": {}}, {"nodes": []}, {"script": "ignored"}):
            with self.assertRaises(ValueError):
                agent.editor.validate(call("layout", obj).arguments)
        agent.editor.reset("Try again")
        with self.assertRaises(ValueError):
            agent.editor.validate(call("layout", {}).arguments)
        self.item.ExportFusionComp.assert_not_called()
        self.flow.SetPos.assert_not_called()
        self.comp.Paste.assert_not_called()

    def test_cancel_then_apply_preserves_controls_animation_and_routing(self):
        card = Mock(motion_graph=self.scene, draft=self.plan)
        card.host.ensure_connected.return_value = self.controller
        card._allowed.return_value = True
        with patch.object(edit_card, "confirm", side_effect=[False, True]):
            edit_card.EditCard.review_layout(card)
            self.comp.Paste.assert_not_called()
            edit_card.EditCard.review_layout(card)
        self.assertFalse(card.draft)
        self.assertEqual(self.comp.Paste.call_count, 2)
        self.assertEqual(len(self.plan.positions), 5)
        self.assertEqual(len(set(self.plan.positions.values())), 5)
        first, second = self.plan.groups
        self.assertFalse(first[0].intersects(second[0]))
        self.assertNotEqual(first[0].color, second[0].color)
        self.assertIn(self.overlay.name, second[1])
        self.assertIn(self.merge.name, second[1])
        self.assertIn(self.media.name, first[1])
        self.assertIs(self.merge.Foreground.source, self.overlay.Output)
        fixture.MotionTests.assert_intact(self)
        self.item.ExportFusionComp.assert_called_once()
        self.comp.StartUndo.assert_called_once()
        self.comp.EndUndo.assert_called_once_with(True)
        with self.assertRaisesRegex(ValueError, "No ungrouped"):
            organize.draft(fusion_nodes.Inventory(motion.scan(self.controller)), {})

    def test_stale_placement_wiring_and_permissions_fail_before_writes(self):
        with self.assertRaises(ValueError):
            self.apply(lambda: False)
        point = self.points[self.media]
        self.points[self.media] = (100, 100)
        with self.assertRaises(ValueError):
            self.apply()
        self.points[self.media] = point
        self.merge.Foreground.ConnectTo(self.fx.Output)
        with self.assertRaises(ValueError):
            self.apply()
        self.comp.Paste.assert_not_called()
        self.item.ExportFusionComp.assert_not_called()

    def test_partial_failure_restores_every_node_and_removes_only_new_frames(self):
        original = self.comp.tools.copy()
        before = self.points.copy()
        self.flow.SetPos.side_effect = lambda tool, x, y: (
            None if tool is self.merge else self.move(tool, x, y))
        with self.assertRaisesRegex(RuntimeError, "verify"):
            self.apply()
        self.assertEqual(self.comp.tools, original)
        self.assertEqual(before, {n: self.points[n] for n in before})
        fixture.MotionTests.assert_intact(self)
        self.comp.EndUndo.assert_called_once_with(True)

    def test_locked_nodes_and_existing_handmade_frames_remain_fixed(self):
        self.apply()
        extra = self.comp.AddTool("Glow")
        self.points[extra] = (40, 12)
        fixed = self.comp.AddTool("Blur")
        self.points[fixed] = (39, 13)
        attrs = fixed.GetAttrs
        fixed.GetAttrs = lambda key=None: attrs(key) if key else dict(attrs(), TOOLB_Locked=True)
        self.scene = fusion_nodes.Inventory(motion.scan(self.controller))
        self.plan = organize.draft(self.scene, {})
        self.assertEqual(set(self.plan.positions), {extra.name})
        before = self.points.copy()
        self.apply()
        self.assertTrue(all(self.points[t] == before[t] for t in before if t is not extra))

    def test_mask_is_on_a_secondary_lane_and_the_image_runs_straight(self):
        ids = {n: (n, n) for n in ("MediaIn", "EllipseMask", "Blur", "MediaOut")}
        wires = {("EllipseMask", "Mask", "Blur", "EffectMask"),
                 ("MediaIn", "Output", "Blur", "Input"),
                 ("Blur", "Output", "MediaOut", "Input")}
        state = organize.Snapshot(ids, dict.fromkeys(ids, (0, 0)), set(), {}, wires)
        pos = organize._plan(state).positions
        self.assertLess(pos["MediaIn"][0], pos["Blur"][0])
        self.assertLess(pos["Blur"][0], pos["MediaOut"][0])
        self.assertEqual(pos["MediaIn"][1], pos["MediaOut"][1])
        self.assertNotEqual(pos["EllipseMask"][1], pos["Blur"][1])

    def test_local_card_shows_the_actual_colors_and_members(self):
        card = Mock(kind="layout", draft=self.plan, motion_graph=self.scene,
                    build=None, node_draft=None, note="", busy=False)
        card._review_rows.return_value = organize.describe(self.plan)
        edit_card.EditCard.web_ready(card)
        data = card.emit.call_args.args[1]
        self.assertEqual(len(data["rows"]), 1)
        self.assertEqual(data["groups"][0]["nodes"], self.plan.groups[0][1])
        self.assertEqual(data["groups"][0]["rgb"], [121, 168, 208])

    def test_dense_multimerge_layers_stay_by_their_consumer(self):
        ids = {"Plate": ("Plate", "MediaIn")}
        wires = set()
        last = "Plate"
        for i in range(6):
            mix, merge = f"Mix{i}", f"Merge{i}"
            ids[mix], ids[merge] = (mix, "MultiMerge"), (merge, "Merge")
            for j in range(12):
                paint, move = f"Paint{i}_{j}", f"Move{i}_{j}"
                ids[paint], ids[move] = (paint, "Background"), (move, "Transform")
                wires.add((paint, "Output", move, "Input"))
                wires.add((move, "Output", mix, f"Layer{j}.Foreground"))
            wires.add((mix, "Output", merge, "Foreground"))
            wires.add((last, "Output", merge, "Background"))
            last = merge
        state = organize.Snapshot(ids, dict.fromkeys(ids, (0, 0)), set(), {}, wires)
        plan = organize._plan(state)
        self.assertEqual(len(plan.groups), 7)
        self.assertEqual(len(set(plan.positions.values())), len(ids))
        self.assertEqual(organize._conflicts(plan.positions, organize._wires(state, ids)), 0)
        for i, (box, names) in enumerate(plan.groups[1:]):
            self.assertIn(f"Mix{i}", names)
            self.assertIn(f"Merge{i}", names)
            self.assertEqual(len(names), 26)
            self.assertTrue(all(box.contains(plan.positions[n]) for n in names))
            self.assertFalse(any(box.intersects(b) for b, _ in plan.groups if b != box))
        diagram = organize.preview(plan)
        self.assertEqual(len(diagram["frames"]), 7)
        self.assertEqual(len(diagram["lines"]), len(wires))

    def test_sticky_notes_are_protected_and_their_contents_are_not_previewed(self):
        note = self.comp.AddTool("Note")
        self.points[note] = (2, 8)
        note.SaveSettings = lambda: {"Tools": {note.name: {
            "ViewInfo": {"Pos": {1: 220, 2: 264}, "Size": {1: 400, 2: 660}},
            "Inputs": {"Comments": "sample annotation"}}}}
        self.scene = fusion_nodes.Inventory(motion.scan(self.controller))
        self.plan = organize.draft(self.scene, {})
        self.assertNotIn(note.name, self.plan.positions)
        self.assertNotIn("sample annotation", repr(self.plan))
        self.assertTrue(all(b.top > 28 for b, _ in self.plan.groups))
        self.apply()
        self.assertEqual(self.points[note], (2, 8))

    def test_conflict_check_catches_interleaved_wires_and_obstructions(self):
        points = dict(a=(0, 0), b=(4, 4), c=(4, 0), d=(0, 4), e=(2, 2))
        score = organize._conflicts
        self.assertEqual(score(points, [("a", "b"), ("c", "d")]), 1)
        self.assertEqual(score(points, [("a", "b"), ("e", "c")]), 1)
        self.assertEqual(score(points, [("a", "e"), ("e", "b")]), 0)

    def test_disconnected_trees_and_fanout(self):
        ids = {str(n): (str(n), "Transform") for n in range(40)}
        wires = {(str(i), "Output", str(i+1), "Input") for i in range(0, 40, 2)}
        wires.update({("0", "Output", "2", "Input"), ("0", "Output", "4", "Input")})
        plan = organize._plan(organize.Snapshot(ids, dict.fromkeys(ids, (0, 0)), set(), {}, wires))
        self.assertEqual(len(set(plan.positions.values())), len(ids))
        for box, members in plan.groups:
            self.assertFalse(any(box.intersects(b) for b, _ in plan.groups if b != box))
            self.assertTrue(all(box.contains(plan.positions[n]) for n in members))
        self.assertLess(max(y for x, y in plan.positions.values()), 80)
        self.assertLess(plan.positions["0"][0], plan.positions["4"][0])

    def test_shared_source_has_one_home_with_no_duplicate_positions(self):
        self.overlay.EffectMask.ConnectTo(self.fx.Output)
        self.scene = fusion_nodes.Inventory(motion.scan(self.controller))
        plan = organize.draft(self.scene, {})
        owners = [box for box, ns in plan.groups if self.fx.name in ns]
        self.assertEqual(len(owners), 1)
        self.assertIn("Shared", owners[0].name)
        for box, ns in plan.groups:
            self.assertTrue(all(box.contains(plan.positions[n]) for n in ns))
