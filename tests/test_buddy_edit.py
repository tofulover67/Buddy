"""Plan boundaries and graph writes against the measured motion preset fixtures."""
import json
import unittest
from unittest.mock import Mock, patch

import _paths  # noqa: F401
from pages.buddy_edit import fusion, portrait, skills
from test_motion_presets import Comp, Output

ZOOM = dict(kind="transform", start=2, end=31, size_from=1, size_to=1.16, angle_from=0, angle_to=0)
LAYER = dict(start=0, end=13, opacity_from=0, opacity_to=1, x=.37, y=.19)
TITLE = dict(LAYER, kind="title", text="Olive", size=.06)
PANEL = dict(LAYER, kind="panel", color="#174183", width=.56, height=.12)
PORTRAIT = dict(kind="portrait", first="left", turn=.55, shirt="#197D80",
                backdrop="#F7E8CB", start=0, end=120)


class Planning(unittest.TestCase):
    def test_portrait_is_a_standalone_plan(self):
        for invalid in ([PORTRAIT, TITLE], [dict(PORTRAIT, turn=True)],
                        [dict(PORTRAIT, end=47)], [dict(PORTRAIT, first="up")],
                        [dict(PORTRAIT, shirt="expression")]):
            with self.assertRaises(ValueError):
                skills.validate(invalid)
        self.assertIn("left", skills.describe(PORTRAIT))

    def test_vector_portrait_motion_and_output(self):
        left = portrait.composition(PORTRAIT, (1920, 1080), 150)
        right = portrait.composition(dict(PORTRAIT, first="right"), (1920, 1080), 150)
        self.assertIn("GazePathX = BezierSpline", left)
        self.assertIn("[14] = { 0.49010417", left)
        self.assertIn("[14] = { 0.50989583", right)
        self.assertIn("Blink = BezierSpline", left)
        self.assertIn('SourceOp = "HeadTurn"', left)
        self.assertGreater(left.count("= PolylineMask"), 25)
        self.assertNotIn("Loader {", left)
        with self.assertRaises(ValueError):
            portrait.composition(PORTRAIT, (1080, 1920), 120)

    def test_portrait_never_replaces_an_existing_graph(self):
        controller = Mock()
        item = controller.current_project.return_value.GetCurrentTimeline.return_value.GetCurrentVideoItem.return_value
        item.GetFusionCompCount.return_value = 1
        with self.assertRaises(ValueError):
            portrait.apply(controller, Graph(frames=150), PORTRAIT)
        item.ImportFusionComp.assert_not_called()

    def test_refine(self):
        client = Mock()
        client.chat.return_value.content = json.dumps({"steps": [PANEL, TITLE]})
        result = skills.plan(client, "Add a panel", [TITLE], "")
        self.assertEqual(result, ([PANEL, TITLE], ""))
        message = json.loads(client.chat.call_args.args[1][0]["content"])
        self.assertEqual(message["draft"], [TITLE])
        self.assertIn("Olive", skills.describe(result[0][1]))

    def test_no_execution_language_or_invalid_numbers(self):
        for bad in [[], [ZOOM] * 9, [None], [dict(TITLE, script="extra")],
                    [dict(ZOOM, kind="delete")], [dict(ZOOM, end=True)],
                    [dict(TITLE, size=float("nan"))], [dict(PANEL, color="red")],
                    [dict(PANEL, start=13)], [dict(TITLE, text="")]]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                skills.validate(bad)

    def test_questions_are_not_edits(self):
        client = Mock()
        client.chat.return_value.content = '{"question":"Which title?"}'
        self.assertEqual(skills.plan(client, "Add a title", [], ""), (None, "Which title?"))
        client.chat.return_value.content = "comp.Delete()"
        with self.assertRaises(ValueError):
            skills.plan(client, "Remove it", [], "")


class Graph(Comp):
    def AddTool(self, kind, *pos):
        tool = super().AddTool(kind, *pos)
        if kind == "BezierSpline":
            tool.GetKeyFrames = lambda: tool.keyframes
        if kind in ("RectangleMask", "EllipseMask"):
            tool.Mask = Output(tool, "Mask")
        return tool


class Editing(unittest.TestCase):
    def setUp(self):
        self.comp = Graph(frames=32)
        self.out = self.comp.FindTool("MediaOut1")
        self.original = self.out.Input.source
        self.controller = Mock()
        self.controller.resolve.GetCurrentPage.return_value = "fusion"
        self.controller.resolve.Fusion.return_value.GetCurrentComp.return_value = self.comp

    def test_branch_stagger_and_offsets(self):
        name = fusion.build(self.comp, self.out, 101, [ZOOM, PANEL, TITLE], False)
        self.assertIs(self.out.Input.source, self.original)
        merge = self.comp.FindTool(name)
        self.assertEqual(merge.Foreground.source.tool.StyledText.value, "Olive")
        panel = merge.Background.source.tool
        self.assertEqual(panel.Foreground.source.tool.EffectMask.source.tool.Width.value, .56)
        transform = panel.Background.source.tool
        self.assertIs(transform.Input.source, self.original)
        self.assertEqual(set(transform.Size.source.tool.keyframes), {103, 132})
        self.assertEqual(self.comp.locked, 0)

    def test_publish_over_empty_canvas(self):
        self.out.Input.ConnectTo(None)
        name = fusion.build(self.comp, self.out, 0, [TITLE], True)
        self.assertEqual(self.out.Input.source.tool.name, name)
        self.assertEqual(self.out.Input.source.tool.Background.source.tool.TopLeftAlpha.value, 0)

    def test_pan_then_slide_only_the_overlay(self):
        pan = dict(kind="move", start=0, end=23, x_from=.5, x_to=.7, y_from=.4, y_to=.6)
        slide = dict(TITLE, slide_x=-.6, slide_y=0)
        fusion.build(self.comp, self.out, 5, [pan, slide], True)
        merge = self.out.Input.source.tool
        path = merge.Center.source.tool
        self.assertAlmostEqual(path.X.source.tool.keyframes[5][1], -.1)
        self.assertEqual(path.Y.value, .5)
        self.assertEqual(merge.Background.source.tool.Center.source.tool.Y.source.tool.keyframes[28][1], .6)
        with self.assertRaises(ValueError):
            skills.validate([dict(TITLE, slide_x=.1)])

    def test_partial_failure(self):
        before = dict(self.comp.tools)
        with patch.object(self.comp, "AddTool", side_effect=[self.comp.AddTool("Transform"), None]):
            with self.assertRaises(RuntimeError):
                fusion.build(self.comp, self.out, 0, [ZOOM], True)
        self.assertEqual(self.comp.tools, before)
        self.assertIs(self.out.Input.source, self.original)
        self.assertEqual(self.comp.locked, 0)

    def test_target_bounds(self):
        fusion.inspect_target(self.controller, [ZOOM])
        with self.assertRaises(ValueError):
            fusion.inspect_target(self.controller, [dict(ZOOM, end=32)])
        self.comp.AddTool("MediaOut")
        with self.assertRaises(ValueError):
            fusion.inspect_target(self.controller, [TITLE])

    def test_identical_blank_comps_on_different_clips_with_no_timecode(self):
        timeline = self.controller.current_project.return_value.GetCurrentTimeline.return_value
        timeline.GetCurrentTimecode.return_value = None
        item = timeline.GetCurrentVideoItem.return_value
        item.GetName.return_value = "Fusion Composition"
        item.GetUniqueId.side_effect = ["clip-a", "clip-b", None]
        first = fusion.inspect_target(self.controller, [TITLE])[-1]
        second = fusion.inspect_target(self.controller, [TITLE])[-1]
        self.assertEqual(first[-1], second[-1])
        self.assertNotEqual(first, second)
        with self.assertRaises(ValueError):
            fusion.inspect_target(self.controller, [TITLE])

    def test_consent_revoked_during_review(self):
        from pages.buddy_edit import page
        view = Mock(busy="", draft=[TITLE])
        view.host.ensure_connected.return_value = self.controller
        view._allowed.side_effect = [True, False]
        with patch.object(page, "confirm", return_value=True), patch.object(fusion, "build") as write:
            page.BuddyEditPage.on_apply(view, True)
            write.assert_not_called()
        self.assertIn("permission", view.note)
