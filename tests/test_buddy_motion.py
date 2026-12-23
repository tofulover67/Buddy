"""Synthetic non-Buddy graph with a shared, already animated image."""
from contextlib import ExitStack
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import _paths  # noqa: F401
from pages.buddy_edit import motion
from test_buddy_edit import Graph
from test_motion_presets import Input, Output, Tool

TRACK = dict(ease="linear", pivot=[.3, .6], keys=[[0, 0, 0, 0, 1], [8, .1, -.2, 25, 1.1],
                                                [19, 0, 0, 0, 1]])


def output_attrs(port, field=None):
    data = {"OUTS_ID": port.name, "OUTS_DataType": "Image" if port.name == "Output" else "Number"}
    return data[field] if field else data


def pin_attrs(pin, field=None):
    if field is None:
        return dict(INPS_ID=pin.name, INPS_DataType=pin_attrs(pin, "INPS_DataType"),
                    INPB_External=True, INPID_InputControl="SliderControl")
    return {"INPS_ID": pin.name, "INPS_DataType": "Point" if pin.name in ("Center", "Pivot") else "Image" if pin.name in (
        "Foreground", "Background", "Input") else "Number"}[field]


class MotionTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        for cls, name, method in [(Output, "GetAttrs", output_attrs), (Input, "GetAttrs", pin_attrs),
                                  (Tool, "GetOutputList", lambda t: {1: t.Output})]:
            stack.enter_context(patch.object(cls, name, method, create=True))
        original = Tool.GetAttrs

        def attrs(t, key=None):
            return None if key == "TOOLH_GroupParent" else original(t, key)

        stack.enter_context(patch.object(Tool, "GetAttrs", attrs))
        self.folder = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.object(motion.live, "folder", return_value=self.folder))
        c = self.comp = Graph(frames=20)
        c.GetAttrs = lambda: {"COMPN_RenderStart": 101, "COMPN_RenderEnd": 120}
        c.GetPrefs = lambda key: 24
        c.CurrentFrame = Mock()
        c.CurrentFrame.FlowView.GetPosTable.return_value = {1: 1, 2: 1}
        self.media = c.FindTool("MediaIn1")
        self.fx = c.AddTool("Transform")
        self.fx.Input.ConnectTo(self.media.Output)
        self.curve = c.AddTool("BezierSpline")
        self.curve.SetKeyFrames({101: {1: 5}, 108: {1: 10}}, True)
        self.fx.Angle.ConnectTo(self.curve.Value)
        self.fx.Size.SetExpression("1 + time / 100")
        self.merge = c.AddTool("Merge")
        self.merge.Foreground.ConnectTo(self.fx.Output)
        self.merge.Background.ConnectTo(self.fx.Output)
        self.out = c.FindTool("MediaOut1")
        self.out.Input.ConnectTo(self.merge.Output)
        tools = c.GetToolList
        c.GetToolList = lambda selected: {1: self.merge} if selected else tools(False)
        ctrl = self.controller = Mock()
        ctrl.resolve.GetCurrentPage.return_value = "fusion"
        ctrl.resolve.Fusion.return_value.GetCurrentComp.return_value = c
        timeline = ctrl.current_project().GetCurrentTimeline()
        self.item = timeline.GetCurrentVideoItem()
        self.item.GetFusionCompCount.return_value = 2
        self.item.GetFusionCompByIndex.side_effect = lambda i: c if i == 2 else None
        self.item.ExportFusionComp.side_effect = lambda path, i: Path(path).write_text("sample")
        self.graph = motion.scan(ctrl)
        self.ix = next(i for i, e in enumerate(self.graph.edges) if e.selected)
        self.initial = set(c.tools)

    def apply(self, ids=None, replace=False, allowed=lambda: True):
        ids = [self.ix] if ids is None else ids
        return motion.apply(self.controller, self.graph, ids, [TRACK]*len(ids), replace, allowed)

    def assert_intact(self):
        self.assertIs(self.fx.Angle.source, self.curve.Value)
        self.assertEqual(self.curve.keyframes, {101: {1: 5}, 108: {1: 10}})
        self.assertEqual(self.fx.Size.GetExpression(), "1 + time / 100")
        self.assertIs(self.merge.Background.source, self.fx.Output)
        self.assertIs(self.out.Input.source, self.merge.Output)
        self.assertEqual(self.comp.locked, 0)

    def test_merge_selection_protects_other_consumers_and_original_curves(self):
        self.assertEqual([e.pin for e in self.graph.edges if e.selected], [self.merge.Foreground])
        self.assertTrue(self.graph.edges[0].final)
        names = self.apply()
        self.assertEqual(self.item.ExportFusionComp.call_args.args[1], 2)
        self.assertTrue(list(self.folder.glob("*.comp")))
        node = self.comp.FindTool(names[0])
        self.assertIs(node.Input.source, self.fx.Output)
        self.assertIs(self.merge.Foreground.source, node.Output)
        self.assertEqual(node.Pivot.value, {1: .3, 2: .6})
        self.assertEqual(set(node.Angle.source.tool.keyframes), {101, 109, 120})
        self.assertAlmostEqual(node.Center.source.tool.X.source.tool.keyframes[109][1], .6)
        self.assert_intact()

    def test_bypass_only_with_explicit_single_transform_choice(self):
        with self.assertRaises(ValueError):
            self.apply([0], True)
        with self.assertRaises(ValueError):
            self.apply([self.ix, 0], True)
        self.apply(replace=True)
        self.assertIs(self.merge.Foreground.source.tool.Input.source, self.media.Output)
        self.assert_intact()

    def test_permission_and_backup_gate_every_write(self):
        with self.assertRaises(ValueError):
            self.apply(allowed=Mock(side_effect=[True, False]))
        self.item.ExportFusionComp.side_effect = None
        self.item.ExportFusionComp.return_value = False
        with self.assertRaises(RuntimeError):
            self.apply()
        self.assertEqual(set(self.comp.tools), self.initial)
        self.assert_intact()

    def test_stale_comp_or_expression_refused(self):
        self.controller.resolve.GetCurrentPage.return_value = "edit"
        with self.assertRaises(ValueError):
            self.apply()
        self.controller.resolve.GetCurrentPage.return_value = "fusion"
        self.merge.Foreground.SetExpression("unchanged")
        with self.assertRaises(ValueError):
            self.apply()
        self.item.ExportFusionComp.assert_not_called()
        self.assertEqual(set(self.comp.tools), self.initial)
        self.assert_intact()

    def test_last_wire_failure_rolls_back_every_target(self):
        original = self.out.Input.ConnectTo

        def fail(output):
            original(output)
            return output is self.merge.Output

        self.out.Input.ConnectTo = fail
        with self.assertRaises(RuntimeError):
            self.apply([self.ix, 0])
        self.assertIs(self.merge.Foreground.source, self.fx.Output)
        self.assertEqual(set(self.comp.tools), self.initial)
        self.assert_intact()

    def test_model_has_no_graph_or_replacement_authority(self):
        client = Mock()
        client.chat.return_value.content = json.dumps(dict(tracks=[TRACK]))
        args = client, "Add a bounce", [], "", 1, 19, 24
        self.assertEqual(motion.plan(*args), ([TRACK], ""))
        data = json.loads(client.chat.call_args.args[1][0]["content"])
        self.assertEqual(set(data), {"draft", "clarification", "request", "targets", "last", "fps"})
        for extra in (dict(replace=True), dict(script="untrusted")):
            client.chat.return_value.content = json.dumps(dict(tracks=[TRACK], **extra))
            with self.assertRaises(ValueError):
                motion.plan(*args)
        for bad in [dict(TRACK, target=1), dict(TRACK, pivot=[0, float("nan")]),
                    dict(TRACK, keys=TRACK["keys"][::-1]), dict(TRACK, ease="script"),
                    dict(TRACK, keys=[TRACK["keys"][0], [20, 0, 0, 0, 1]])]:
            with self.assertRaises(ValueError):
                motion.validate([bad], 1, 19)
        for ids in ([0, 0], [-1], [True], [99]):
            with self.assertRaises(ValueError):
                motion.targets(self.graph, ids)

    def test_xy_squash_adds_two_curves_without_touching_hop(self):
        keys = [[0,0,0,0,1,1], [4,0,0,0,1.25,.8], [9,0,0,0,.8,1.25], [19,0,0,0,1,1]]
        track = dict(TRACK, keys=keys)
        name, = motion.apply(self.controller, self.graph, [self.ix], [track], False, lambda: True)
        node = self.comp.FindTool(name)
        self.assertEqual(node.GetInput("UseSizeAndAspect"), 0)
        self.assertAlmostEqual(node.XSize.source.tool.keyframes[105][1], 1.25)
        self.assertAlmostEqual(node.YSize.source.tool.keyframes[105][1], .8)
        self.assertIn("125% × 80%", motion.describe(self.graph.edges[self.ix], track))
        for value in (0, True, float("inf"), "expression", -1, 11):
            with self.assertRaises(ValueError):
                motion.validate([dict(track, keys=[keys[0], [8,0,0,0,1,value]])], 1, 19)
        with self.assertRaises(ValueError):
            motion.validate([dict(track, keys=[keys[0], [9,0,0,0,1]])], 1, 19)
        self.assert_intact()

    def circle(self):
        from pages.manual_chat.edit_tools import EditTools
        mask = self.comp.AddTool("EllipseMask")
        mask.SetInput("Width", .2)
        mask.SetInput("Height", .2)
        mask.SetInput("Center", {1: .35, 2: .6})
        fill = self.comp.AddTool("Background")
        fill.SetAttrs({"TOOLS_Name": "PrivateShape"})
        for field in ("Red", "Green", "Blue", "Alpha"):
            fill.SetInput("TopLeft" + field, int(field == "Alpha"))
        fill.EffectMask.ConnectTo(mask.Output)
        self.fx.Input.ConnectTo(fill.Output)
        self.fx.SetInput("UseSizeAndAspect", 1)
        self.fx.AddModifier("Center", "XYPath")
        path = self.fx.Center.source.tool
        y = self.comp.AddTool("BezierSpline")
        y.SetKeyFrames({101: {1: .5}, 108: {1: .65}, 120: {1: .5}}, True)
        path.Y.ConnectTo(y.Value)
        tools = self.comp.GetToolList
        self.comp.GetToolList = lambda selected: {} if selected else tools(False)
        editor = EditTools()
        editor.reset("Add squash to PrivateShape.")
        data = editor.inspect(self.controller, 0)
        self.assertNotIn("PrivateShape", data)
        self.assertNotIn("time /", data)
        rows = json.loads(data)
        fill_row = next(n for n in rows["nodes"] if n.get("mentioned"))
        self.assertEqual(fill_row["rgba"], [0, 0, 0, 1])
        i = fill_row["mask"]
        self.assertEqual(rows["nodes"][i]["type"], "EllipseMask")
        branch = next(e for e in rows["connections"] if e["source"] == fill_row["node"])
        self.assertFalse(branch["selected"] or branch["final"])
        track = editor.validate(dict(kind="motion", connections=[branch["index"]],
                                     plan=json.dumps(dict(tracks=[TRACK]))))
        self.assertEqual(track.indices, (branch["index"],))
        details = json.loads(editor.inspect(self.controller, 0, branch["destination"]))
        self.assertEqual(details["protected"]["Center"]["Y"], [[0,.5], [7,.65], [19,.5]])
        self.assertEqual(details["protected"]["Size"], "protected")
        self.assertNotIn("time /", str(details))
        return editor, mask, i

    def test_last_approved_source_is_a_local_hint_for_this_comp_only(self):
        editor, mask, i = self.circle()
        editor.focus = (editor.graph.identity, [motion._id(mask)])
        editor.reset("Make it narrower.")
        first = json.loads(editor.inspect(self.controller, 0))
        self.assertEqual([n["node"] for n in first["nodes"] if n.get("last_edit")], [i])
        self.assertNotIn("PrivateShape", str(first))
        editor.reset("Make it narrower.")
        self.item.GetUniqueId.return_value = "another"
        self.assertNotIn("last_edit", editor.inspect(self.controller, 0))

    def test_individual_changes_require_inspection_and_preserve_drivers(self):
        from pages.buddy_edit import fusion_nodes
        editor, mask, i = self.circle()
        changes = [dict(node=i, control="Width", keys=[[0,.2], [7,.24], [19,.2]], ease="smooth"),
                   dict(node=i, control="Height", value=.17),
                   dict(node=i, control="Center", value=[.4,.6])]
        args = dict(kind="nodes", plan=json.dumps(dict(changes=changes)))
        with self.assertRaises(ValueError):
            editor.validate(args)
        editor.inspect(self.controller, 0, i)
        draft = editor.validate(args)
        self.item.ExportFusionComp.assert_not_called()
        self.assertEqual(mask.GetInput("Width"), .2)
        fusion_nodes.apply(self.controller, draft.graph, draft.plan, lambda: True)
        self.assertAlmostEqual(mask.Width.source.tool.keyframes[108][1], .24)
        self.assertEqual(mask.GetInput("Height"), .17)
        self.assertEqual(mask.GetInput("Center"), {1: .4, 2: .6})
        self.assertEqual(self.item.ExportFusionComp.call_count, 1)
        self.assert_intact()

    def test_reject_arbitrary_fields_and_protected_controls(self):
        from pages.buddy_edit import fusion_nodes
        editor, mask, i = self.circle()
        editor.inspect(self.controller, 0, i)
        fx = editor.scene.index[motion._id(self.fx)]
        base = dict(node=i, control="Width", value=.3)
        for change in (dict(base, node=True), dict(base, node=-1), dict(base, value=True),
                       dict(base, control="Settings"), dict(base, expression="ignored"),
                       dict(base, value=float("nan")), dict(base, value="https://example.com"),
                       dict(base, value=0), dict(base, node=fx, control="Center", value=[.2,.2]),
                       dict(base, node=fx, control="Angle"), dict(base, node=fx, control="Size"),
                       dict(node=i, control="Width", keys=[[0,.2],[20,.3]], ease="linear")):
            with self.subTest(change=change), self.assertRaises(ValueError):
                fusion_nodes.validate(editor.scene, [change])
        with self.assertRaises(ValueError):
            fusion_nodes.validate(editor.scene, [base, base])
        self.item.ExportFusionComp.assert_not_called()
        self.assert_intact()

    def test_permission_changes_and_stale_controls_block_edits(self):
        from pages.buddy_edit import fusion_nodes
        editor, mask, i = self.circle()
        editor.inspect(self.controller, 0, i)
        changes = [dict(node=i, control="Width", value=.3)]
        with self.assertRaises(ValueError):
            fusion_nodes.apply(self.controller, editor.scene, changes, lambda: False)
        mask.Width.SetExpression("protected")
        with self.assertRaises(ValueError):
            fusion_nodes.apply(self.controller, editor.scene, changes, lambda: True)
        self.item.ExportFusionComp.assert_not_called()
        mask.Width.SetExpression(None)
        self.item.ExportFusionComp.side_effect = None
        self.item.ExportFusionComp.return_value = False
        with self.assertRaises(RuntimeError):
            fusion_nodes.apply(self.controller, editor.scene, changes, lambda: True)
        self.assertEqual(mask.GetInput("Width"), .2)
        self.assert_intact()

    def test_failed_second_write_restores_static_value_and_removes_new_paths(self):
        from pages.buddy_edit import fusion_nodes
        editor, mask, i = self.circle()
        editor.inspect(self.controller, 0, i)
        before = set(self.comp.tools)
        original = mask.SetInput
        mask.SetInput = lambda key, value: False if key == "Height" else original(key, value)
        changes = [dict(node=i, control="Width", value=.21),
                   dict(node=i, control="Center", keys=[[0,[.3,.6]], [19,[.4,.7]]], ease="linear"),
                   dict(node=i, control="Height", value=.3)]
        with self.assertRaises(RuntimeError):
            fusion_nodes.apply(self.controller, editor.scene, changes, lambda: True)
        self.assertEqual(mask.GetInput("Width"), .2)
        self.assertIsNone(mask.Center.source)
        self.assertEqual(set(self.comp.tools), before)
        self.assert_intact()

    def test_scene_layers_follow_background_and_skip_assembly_internals(self):
        outer = self.comp.AddTool("Merge")
        nested = self.comp.AddTool("Merge")
        nested.Foreground.ConnectTo(self.media.Output)
        nested.Background.ConnectTo(self.media.Output)
        outer.Foreground.ConnectTo(nested.Output)
        outer.Background.ConnectTo(self.merge.Output)
        self.out.Input.ConnectTo(outer.Output)
        edges = motion.scan(self.controller).edges
        picked = [edges[i].pin for i in motion.scene_layers(edges)]
        self.assertEqual(picked, [outer.Foreground, self.merge.Foreground])
        self.assertIn("Angle", self.graph.edges[self.ix].label)
        self.assertIn("Size", self.graph.edges[self.ix].label)
