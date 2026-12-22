"""A small synthetic scene exercises the drawing contract without a character template."""
import json
import math
import unittest
from unittest.mock import Mock

import _paths  # noqa: F401
from pages.buddy_edit import live, skills, vector_comp, vectors

SHAPE = {"name": "sail", "fill": "#FFEDC1", "path": "M 10 50 L 84 70 Q 50 42 10 50 Z"}
GROUP = {"name": "motion", "pivot": [800, 540], "layers": [SHAPE],
         "keys": [[0, 0, 0, 0, 1, 1], [29, 3, 5, 90, 1, .75]]}
SCENE = {"background": "#193145", "layers": [GROUP]}


class VectorTests(unittest.TestCase):
    def test_prompt_and_model_data_pass_through(self):
        client = Mock()
        client.chat.return_value.content = json.dumps(SCENE)
        steps, question = vectors.plan(client, "Draw an animated sail", [])
        self.assertFalse(question)
        self.assertEqual(client.chat.call_args.args[1], [{"role": "user", "content": "Draw an animated sail"}])
        self.assertEqual(steps[0]["scene"], SCENE)
        self.assertEqual(steps[0]["end"], 29)
        self.assertNotIn("portrait", client.chat.call_args.args[0].lower())
        self.assertEqual(skills.validate(steps), steps)
        with self.assertRaises(ValueError):
            skills.validate([dict(steps[0], end=2)])

    def test_auto_route_and_revision(self):
        client = Mock()
        client.chat.side_effect = [Mock(content='{"design":true}'), Mock(content=json.dumps(SCENE)),
                                   Mock(content=json.dumps(SCENE))]
        draft, _ = skills.plan(client, "Draw a sail", [], "")
        skills.plan(client, "Bigger", draft, "")
        self.assertEqual(json.loads(client.chat.call_args.args[1][0]["content"])["previous"], SCENE)

    def test_repair_returns_only_the_models_corrected_scene(self):
        client = Mock()
        client.chat.side_effect = [Mock(content="invalid"), Mock(content=json.dumps(SCENE))]
        self.assertEqual(vectors.plan(client, "Draw", [])[0][0]["scene"], SCENE)
        self.assertIn("Repair", client.chat.call_args.args[1][0]["content"])

    def test_visual_review_returns_a_validated_revision(self):
        client = Mock()
        revision = dict(SCENE, background="#123456")
        client.chat.return_value.content = json.dumps(revision)
        result, _ = vectors.review(client, "Draw", [vectors.step_for(SCENE)], "", "sample")
        self.assertEqual(result[0]["scene"], revision)
        self.assertEqual(client.chat.call_args.args[1][0]["images"], [{"mime": "image/png", "data": "sample"}])

    def test_bounds_and_unknown_fields(self):
        for bad in (dict(SHAPE, path="M0 0 Q10 10 Z"), dict(SHAPE, fill="#123;"),
                    dict(SHAPE, script="extra"), dict(SHAPE, path="M1 1 L1e999 9 Z"),
                    dict(GROUP, layers=[]), dict(GROUP, keys=GROUP["keys"][::-1]),
                    dict(GROUP, pivot=[float("nan"), 9]), dict(GROUP, keys=[[1]*6, [True]*6])):
            with self.subTest(layer=bad), self.assertRaises(ValueError):
                vectors.validate(dict(SCENE, layers=[bad]))
        vectors.validate(dict(SCENE, layers=[SHAPE]*vectors.MAX_LAYERS))
        with self.assertRaises(ValueError):
            vectors.validate(dict(SCENE, layers=[SHAPE]*(vectors.MAX_LAYERS+1)))
        pair = dict(SHAPE, path=SHAPE["path"]*2)
        vectors.validate(dict(SCENE, layers=[pair]*128))
        with self.assertRaisesRegex(ValueError, "contours"):
            vectors.validate(dict(SCENE, layers=[pair]*127 + [dict(SHAPE, path=SHAPE["path"]*3)]))

    def test_explicit_continuation_appends_once(self):
        client = Mock()
        head = dict(SCENE, layers=[SHAPE], more=True)
        client.chat.side_effect = [Mock(content=json.dumps(head)), Mock(content=json.dumps({"layers": [GROUP]}))]
        steps, _ = vectors.plan(client, "Draw two sails", [])
        self.assertEqual(steps[0]["scene"], dict(SCENE, layers=[SHAPE, GROUP]))
        self.assertEqual(client.chat.call_count, 2)

    def test_sliding_contours_move_before_the_fill_is_clipped(self):
        tile = dict(name="Tile", fill="#123456", pivot=[0, 0], ease="linear",
                    path="M-120 -40 L80 -40 L80 40 L-120 40 Z M-60 50 L30 60 L10 90 Z",
                    keys=[[0, 0, 0, 0, 1, 1], [24, 240, 135, 0, 1, .5]])
        scene = dict(SCENE, layers=[tile])
        args = scene, (1920, 1080), 25
        for text in (vector_comp.composition(*args), vector_comp.setting(*args),
                     vector_comp.editable_setting(*args), live.layer_tools(scene, 0, "", args[1], 25)[0]):
            for index in (1, 2):
                mask = text.split(f"V01TileMask{index} = PolylineMask")[1].split("ViewInfo")[0]
                self.assertIn('Center = Input { SourceOp = "V01TileMotion"', mask)
            merge = text.split("V01Tile = Merge")[1].split("ViewInfo")[0]
            self.assertNotIn("Center =", merge)
            self.assertIn("Blend =", merge)
            self.assertIn("[24] = { 0.625,", text)
            self.assertIn("[24] = { 0.375,", text)

    def test_group_translation_is_applied_once_to_static_descendants(self):
        slide = dict(GROUP, keys=[[0, 0, 0, 0, 1, 1], [29, -80, 60, 0, 1, 1]],
                     layers=[SHAPE, dict(name="nested", layers=[SHAPE])])
        scene = dict(SCENE, layers=[slide])
        text = vector_comp.editable_setting(scene, (1080, 1920), 30)
        self.assertEqual(text.count('Center = Input { SourceOp = "V01motionMotion"'), 2)
        for mask in text.split(" = PolylineMask {")[1:]:
            self.assertIn('SourceOp = "V01motionMotion"', mask.split("ViewInfo")[0])
        slide["layers"].append(GROUP)
        text = vector_comp.editable_setting(scene, (1080, 1920), 30)
        merge = text.split("V01motion = Merge")[1].split("ViewInfo")[0]
        self.assertIn('Center = Input { SourceOp = "V01motionMotion"', merge)
        self.assertEqual(text.count('SourceOp = "V01motionMotion"'), 1)

    def test_rotation_center_follows_preview_between_keys(self):
        pivot = [665, 270]
        keys = [[0, 0, 0, 0, 1, 1], [120, 48, -6, 360, 1.25, 1]]
        for linear in (True, False):
            centers = list(vector_comp._centers(keys, pivot, (1920, 1080), 1, linear))
            self.assertEqual(len(centers), 121)
            for tick, (x, y) in centers:
                t = tick / 120
                if not linear:
                    t = t*t*(3-2*t)
                delta = complex(pivot[0]-960, pivot[1]-540)
                angle = math.tau*t
                rotated = delta * complex(math.cos(angle), math.sin(angle)) * (1 + .25*t)
                center = complex(1920*(x-.5), 1080*(.5-y))
                self.assertAlmostEqual(abs(center + rotated - delta - complex(48, -6)*t), 0)
        spin = dict(GROUP, pivot=pivot, keys=[keys[0], [120, 0, 0, 360, 1, 1]])
        for render in (vector_comp.composition, vector_comp.setting, vector_comp.editable_setting):
            text = render(dict(SCENE, layers=[spin]), (1920, 1080), 121)
            self.assertIn("V01motionX = BezierSpline", text)
            self.assertIn("V01motionY = BezierSpline", text)
            self.assertIn("[60] = {", text)

    def test_compiler_preserves_group_motion_and_safe_names(self):
        scene = dict(SCENE, layers=[GROUP, {"name": 'a "} bad', "rect": [1, 2, 6, 8], "fill": "ff99dd"},
                                   {"name": "orb", "ellipse": [10, 15, 2, 3], "fill": "#44CCDD88"}])
        text = vector_comp.composition(scene, (1920, 1080), 30)
        self.assertEqual(text.count("= PolylineMask"), 3)
        self.assertIn("V01motionAngle = BezierSpline", text)
        self.assertIn("[29] = { -90", text)
        self.assertIn('SourceOp = "V02sail"', text)
        self.assertNotIn('a "} bad', text)
        with self.assertRaises(ValueError):
            vector_comp.composition(scene, (1920, 1080), 29)

    def test_clockwise_rotation_about_off_center_pivot(self):
        x, y, angle, _, _ = vector_comp._pose(GROUP["keys"][1], GROUP["pivot"], (1920, 1080), 1)
        self.assertAlmostEqual(x*1920, 803)
        self.assertAlmostEqual((1-y)*1080, 705)
        self.assertEqual(angle, -90)

    def test_existing_artwork_blocks_import(self):
        controller, comp = Mock(), Mock()
        item = controller.current_project.return_value.GetCurrentTimeline.return_value.GetCurrentVideoItem.return_value
        item.GetFusionCompCount.return_value = 1
        comp.GetToolList.return_value = {1: Mock(), 2: Mock()}
        with self.assertRaises(ValueError):
            vector_comp.apply(controller, comp, vectors.step_for(SCENE))
        item.ImportFusionComp.assert_not_called()
