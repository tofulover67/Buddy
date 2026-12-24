"""Fusion layout is a local function of the drawing, independent of the subject."""
import unittest

import _paths  # noqa: F401
from pages.buddy_edit import live, vector_comp, vector_flow, vectors


def tile(name, **attrs):
    return dict(name=name, rect=[10, 20, 30, 40], fill="#6688AA", **attrs)


def scene(*layers):
    return dict(background="#223344", layers=list(layers))


class FlowTests(unittest.TestCase):
    def compare_layouts(self, drawing):
        frame = (1280, 720)
        whole = vector_flow.Flow()
        vector_comp._graph(drawing, frame, 100, None, flow=whole)
        nodes, headers, row = [], [], 0
        for i in range(len(drawing["layers"])):
            plan = vector_flow.Flow(drawing["layers"], i)
            text, output = live.layer_tools(drawing, i, f"B123L{i}X", frame, 100, plan)
            self.assertIn(output+" = Merge", text)
            self.assertEqual(text.count(" = Underlay {"), len(plan.frames))
            for name, x, y in plan.placements(0, row):
                self.assertRegex(name, r"^[A-Za-z][A-Za-z0-9_]*$")
                self.assertIn(name+" = ", text)
                (headers if name in plan.frames else nodes).append((x, y))
            row += plan.row
        self.assertEqual(nodes, list(whole.nodes.values()))
        self.assertEqual(headers, list(whole.frames.values()))
        self.assertEqual(len(nodes), len(set(nodes)))
        self.assertEqual(whole.row, row)
        return whole

    def test_nested_repeated_assemblies_have_independent_branches(self):
        moving = dict(name="Wrist", layers=[tile("Finger"), tile("Finger")],
                      keys=[[0, 0, 0, 0, 1, 1], [12, 0, 0, 90, 1, 1]], pivot=[50, 50])
        arm = dict(name="Port arm", layers=[tile("Elbow"), moving])
        drawing = scene(arm, dict(arm, name="Starboard arm"))
        layout = self.compare_layouts(drawing)
        self.assertEqual(len(layout.frames), 2)
        self.assertEqual(layout.nodes["V01Portarm"][1], layout.nodes["V03Wrist"][1])
        self.assertEqual(layout.nodes["V03Wrist"][1], layout.nodes["V05Finger"][1])
        self.assertLess(layout.nodes["V05Finger"][0], layout.nodes["V03Wrist"][0])
        self.assertLess(layout.nodes["V03Wrist"][0], layout.nodes["V01Portarm"][0])
        for emit in (vector_comp.composition, vector_comp.editable_setting):
            text = emit(drawing, (1280, 720), 100)
            self.assertEqual(text.count(" = Underlay {"), 2)
            self.assertIn("PortArm_Group_", text)
            self.assertIn("StarboardArm_Group_", text)
            self.assertIn("V03WristAngle = BezierSpline", text)
        self.assertNotIn("Underlay", vector_comp.setting(drawing, (1280, 720), 100))

    def test_section_covers_earlier_grid_in_live_and_saved_layouts(self):
        grid = tile("Windows", repeat=[8, 4, 36, 48], section="House")
        layout = self.compare_layouts(scene(grid, tile("Door", section="House")))
        self.assertLess(next(iter(layout.frames.values()))[0], layout.nodes["V01WindowsMask1"][0])

    def test_flat_sections_span_earlier_contours_and_preserve_paint_order(self):
        dots = dict(name="Rivets", path="M0 0 L20 50 L40 0 Z "*8, fill="#778899", section="Hull")
        drawing = scene(dots, tile("Panel", section="Hull"), tile("Glass", section="Cabin"),
                        tile("Trim", section="Hull"))
        layout = self.compare_layouts(drawing)
        self.assertEqual(len(layout.frames), 3)
        self.assertLess(next(iter(layout.frames.values()))[0], layout.nodes["V01RivetsMask1"][0])
        self.assertLess(layout.nodes["V01RivetsMask1"][0], layout.nodes["V01RivetsMask8"][0])
        text = vector_comp.editable_setting(drawing, (1280, 720), 100)
        self.assertIn('SourceOp = "V03Glass"', text.split("V04Trim = Merge")[1])
        self.assertEqual(text.count(" = Merge {"), 4)

    def test_legacy_flat_parts_and_untrusted_titles(self):
        drawing = scene(tile("Dial rim"), tile("DialNeedle"), tile('3 ]==] " label'),
                        tile("Mark", section='9 ]==] " section'))
        layout = self.compare_layouts(drawing)
        self.assertEqual(len(layout.frames), 3)
        self.assertIn("Dial_Group_", layout.labels[0])
        self.assertNotIn("]==]", "".join(layout.labels))
        for bad in ("", "x\n", "q"*49, 12):
            with self.assertRaises(ValueError):
                vectors.validate(scene(tile("Cell", section=bad)))
        with self.assertRaises(ValueError):
            vectors.validate(scene(dict(name="Body", layers=[tile("Cell", section="Nested")])))

    def test_spacing_is_stable_across_streamed_prefixes(self):
        drawing = scene(tile("Drum head"), tile("Drum edge"), tile("Stick"), tile("Handle"))
        for index in range(len(drawing["layers"])-1):
            def build(layers):
                plan = vector_flow.Flow(layers, index)
                live.layer_tools(scene(*layers), index, "B101X", (1280, 720), 100, plan)
                return plan.labels, plan.nodes, plan.row

            self.assertEqual(build(drawing["layers"][:index+2]), build(drawing["layers"]))

    def test_build_assigns_headers_and_motion_controls_inside_fusion(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import Mock, patch

        identity = (("project", "timeline", "clip"), 100, (1280, 720), "MediaOut1")
        comp, item, out = Mock(), Mock(), Mock()
        out.Input.GetConnectedOutput.return_value = None
        comp.GetToolList.return_value = {1: out}
        comp.FindTool.return_value = None
        comp.CurrentFrame.FlowView.GetPosTable.return_value = {1: 4, 2: 1}
        item.GetFusionCompByIndex.return_value = comp
        item.ExportFusionComp.side_effect = lambda path, i: Path(path).write_bytes(b"backup")
        with tempfile.TemporaryDirectory() as d, patch.object(live, "folder", return_value=Path(d)), \
                patch.object(live, "target", return_value=(identity, comp, item, out, "Clip")):
            build = live.Build(Mock())
            comp.GetData.return_value = build.prefix
            build.accept(scene(dict(name="Gear box", layers=[
                tile("Cog", keys=[[0, 0, 0, 0, 1, 1], [20, 0, 0, 30, 1, 1]], pivot=[20, 35])])))
            self.assertFalse(build.tick(False))
            script = comp.Execute.call_args.args[0]
            self.assertIn('TOOLS_Name="GearBox_Group"', script)
            self.assertIn('c:FindTool("Cog_L0XV02").TileColor', script)
            self.assertIn('flow:SetPos(out, 4, ', script)
            self.assertNotIn("GearBox_"+build.prefix, script)
            self.assertLess(script.index("for _, id in ipairs"), script.index("c:Paste"))
