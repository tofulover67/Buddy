"""Color mode, numeric plans and failure boundaries. No live Resolve or model."""
import json
import os
import unittest
from unittest.mock import Mock, patch

import _paths  # noqa: F401
from pages.buddy_edit import color_resolve as cr, grade

try:
    from PIL import Image
except ImportError:
    Image = None


class ColorMath(unittest.TestCase):
    def test_model_is_limited_to_five_numbers(self):
        client = Mock()
        client.chat.return_value.content = json.dumps(dict(grade.NEUTRAL, warmth=.05))
        values, question = grade.plan(client, "warmer", [], "")
        self.assertEqual(values["warmth"], .05)
        self.assertEqual(question, "")
        self.assertEqual(set(json.loads(client.chat.call_args.args[1][0]["content"])),
                         {"request", "previous", "clarification"})
        for bad in ({"node": 3}, {"saturation": -1}, {"contrast": True}, {"exposure": float("nan")}):
            with self.assertRaises(ValueError):
                grade.validate(dict(grade.NEUTRAL, **bad))

    def test_node_isolation(self):
        neutral = list(grade.cdls(grade.NEUTRAL))
        self.assertEqual([c["NodeIndex"] for c in neutral], [1, 2, 3, 4])
        for field, value, index in (("exposure", .3, 0), ("warmth", .1, 1), ("tint", -.1, 1),
                                    ("contrast", 1.2, 2), ("saturation", 0, 3)):
            edited = list(grade.cdls(dict(grade.NEUTRAL, **{field: value})))
            self.assertEqual([i for i, pair in enumerate(zip(neutral, edited)) if pair[0] != pair[1]], [index])
        self.assertAlmostEqual(float(edited[3]["Saturation"]), 0)

    def test_strength_blends_toward_neutral(self):
        base = dict(grade.NEUTRAL, exposure=.5, contrast=1.2)
        adjustment = dict(grade.NEUTRAL, warmth=.1, saturation=0)
        self.assertEqual(grade.combine(base, adjustment, 50),
                         dict(exposure=.25, warmth=.05, tint=0, contrast=1.1, saturation=.5))

    @unittest.skipUnless(Image, "Pillow unavailable")
    def test_reference_direction_and_preview(self):
        source = Image.new("RGB", (40, 32), (80, 80, 80))
        self.assertEqual(grade.match(source, source), grade.NEUTRAL)
        ref = Image.new("RGB", (40, 32), (156, 129, 108))
        result = grade.match(source, ref)
        self.assertGreater(result["warmth"], 0)
        self.assertGreater(result["exposure"], 0)
        self.assertNotEqual(grade.preview(source), grade.preview(source, result))
        with self.assertRaises(ValueError):
            grade.match(source, Image.new("RGB", (40, 32)))

    @unittest.skipUnless(Image, "Pillow unavailable")
    def test_reference_bands_remain_local_and_can_be_overridden(self):
        image = Image.new("RGB", (60, 45))
        image.putdata([(55, 55, 55), (120, 120, 120), (198, 198, 198)] * 900)
        ref = image.copy()
        ref.putdata([(44, 55, 80), (120, 120, 120), (220, 201, 179)] * 900)
        match = grade.match(image, ref, tonal=True)
        trims = grade.NEUTRAL.copy()
        tone = grade.combine(match, trims, 100)["looks"]["Split tone"]
        self.assertGreater(tone["shadow hue"], 180)
        self.assertLess(tone["high hue"], 80)
        self.assertNotIn("looks", trims)
        trims["looks"] = {"Split tone": {"shadow hue": 12}}
        self.assertEqual(grade.combine(match, trims, 100)["looks"]["Split tone"]["shadow hue"], 12)

    @unittest.skipUnless(Image, "Pillow unavailable")
    def test_saturation_and_contrast(self):
        image = Image.new("RGB", (64, 64))
        image.putdata([(60, 90, 130), (180, 130, 110)] * 2048)
        grey = image.convert("L").convert("RGB")
        self.assertEqual(grade.match(image, grey)["saturation"], 0)
        flatter = Image.blend(image, Image.new("RGB", image.size, (120, 120, 120)), .5)
        self.assertLess(grade.match(image, flatter)["contrast"], 1)


class ColorWrites(unittest.TestCase):
    def setUp(self):
        self.controller = Mock()
        self.controller.resolve.GetCurrentPage.return_value = "color"
        self.project = self.controller.current_project.return_value
        self.project.GetSetting.return_value = "1"
        self.timeline = self.project.GetCurrentTimeline.return_value
        self.item = self.timeline.GetCurrentVideoItem.return_value
        self.graph = self.item.GetNodeGraph.return_value
        self.graph.GetNumNodes.return_value = 4
        self.graph.GetToolsInNode.return_value = []
        self.graph.GetLUT.return_value = ""
        self.graph.GetNodeLabel.return_value = ""
        self.version = "Original"
        self.item.GetCurrentVersion.side_effect = lambda: dict(versionName=self.version, versionType=0)
        self.item.GetVersionNameList.return_value = ["Original", "Buddy Edit 1"]
        self.item.LoadVersionByName.side_effect = self.load
        self.identity = cr.target(self.controller)[1]

    def load(self, name, kind):
        self.version = name
        return True

    def test_automatic_template_and_labels_for_every_look_combination(self):
        from itertools import combinations
        for size in range(5):
            for names in combinations(cr.looks.DEFAULTS, size):
                with self.subTest(looks=names):
                    self.version = "Original"
                    labels = [""] * 3
                    luts = {}
                    self.graph.GetNumNodes.side_effect = lambda: len(labels)
                    self.graph.GetToolsInNode.return_value = None  # Empty in Resolve.
                    self.graph.GetNodeLabel.side_effect = lambda i: labels[i-1]
                    self.graph.GetLUT.side_effect = lambda i: luts.get(i, "")

                    def load_template(path, mode):
                        self.assertEqual(self.version, "Buddy Edit 2")
                        self.assertEqual(os.path.basename(path), f"Serial{4+size}.drx")
                        self.assertEqual(mode, 0)
                        labels[:] = list(grade.NODES) + [""] * size
                        return True

                    def rename(index, role):
                        labels[index-1] = role
                        return True

                    self.graph.ApplyGradeFromDRX.side_effect = load_template
                    self.graph.SetNodeLabel.side_effect = rename
                    self.graph.SetLUT.side_effect = lambda i, path: luts.setdefault(i, path)
                    effects = {name: cr.looks.DEFAULTS[name] for name in names}
                    paths = [f"{name}.cube" for name in names]
                    template = cr.builtin(4+size)
                    identity = cr.target(self.controller, template, True)[1]
                    cr.apply(self.item, identity, dict(grade.NEUTRAL, looks=effects),
                             template, paths, automatic=True)
                    self.assertEqual(tuple(labels), grade.NODES + names)
                    self.assertEqual(luts, dict(enumerate(paths, 5)))

    def test_builtin_failure_or_unexpected_layout_restores_before_corrections(self):
        for accepted in (False, True):
            self.graph.ApplyGradeFromDRX.return_value = accepted
            with self.assertRaisesRegex(RuntimeError, "Original version restored"):
                cr.apply(self.item, self.identity, grade.NEUTRAL, cr.builtin(4), automatic=True)
            self.assertEqual(self.version, "Original")
            self.item.SetCDL.assert_not_called()

    def test_missing_label_readback_stops_before_writes(self):
        self.graph.GetNodeLabel.return_value = None
        self.graph.GetToolsInNode.return_value = None
        with self.assertRaisesRegex(ValueError, "read node"):
            cr.target(self.controller, cr.builtin(4), True)

    def test_wrong_template_size_cannot_create_a_version(self):
        with self.assertRaises(ValueError):
            cr.apply(self.item, self.identity, grade.NEUTRAL, cr.builtin(5), automatic=True)
        self.item.AddVersion.assert_not_called()

    def test_new_version_and_template(self):
        self.graph.GetNumNodes.return_value = 1
        def load_template(path, mode):
            self.graph.GetNumNodes.return_value = 4
            return True
        self.graph.ApplyGradeFromDRX.side_effect = load_template
        identity = cr.target(self.controller, "clean.drx", True)[1]
        name = cr.apply(self.item, identity, grade.NEUTRAL, "clean.drx")
        self.assertEqual(name, "Buddy Edit 2")
        self.assertEqual(self.version, name)
        self.assertEqual(self.item.SetCDL.call_count, 4)

    def test_partial_failure_restores_original(self):
        self.item.SetCDL.side_effect = [True, False]
        with self.assertRaisesRegex(RuntimeError, "Original version restored"):
            cr.apply(self.item, self.identity, grade.NEUTRAL, "")
        self.assertEqual(self.version, "Original")
        self.assertEqual(self.item.SetCDL.call_count, 2)
        self.item.DeleteVersionByName.assert_not_called()

    def test_version_must_be_active_before_writing(self):
        self.item.LoadVersionByName.side_effect = None
        with self.assertRaises(RuntimeError):
            cr.apply(self.item, self.identity, grade.NEUTRAL, "")
        self.item.SetCDL.assert_not_called()

    def test_changed_or_nonempty_grade_is_refused(self):
        self.version = "Another"
        with self.assertRaises(ValueError):
            cr.apply(self.item, self.identity, grade.NEUTRAL, "")
        self.item.AddVersion.assert_not_called()
        self.graph.GetToolsInNode.return_value = ["Primaries"]
        with self.assertRaises(ValueError):
            cr.target(self.controller)
        self.graph.GetToolsInNode.return_value = []
        self.graph.GetNumNodes.return_value = 1
        with self.assertRaises(ValueError):
            cr.target(self.controller, review=True)

    def test_temporary_still_is_removed(self):
        with patch.object(grade, "read_image", return_value="sample"):
            self.assertEqual(cr.frame(self.controller)[0], "sample")
        path = self.project.ExportCurrentFrameAsStill.call_args.args[0]
        self.assertFalse(os.path.exists(os.path.dirname(path)))

    def test_changed_target_and_revocation(self):
        from pages.buddy_edit import color_page
        view = Mock(busy="", draft=grade.NEUTRAL, template="", frame_identity=self.identity)
        view._values.return_value = grade.NEUTRAL
        view.host.ensure_connected.return_value = self.controller
        view._allowed.side_effect = [True, False]
        with patch.object(color_page, "confirm", return_value=True):
            color_page.ColorMixin._apply_color(view)
        self.item.AddVersion.assert_not_called()
        self.assertIn("permission", view.note)
        self.timeline.GetCurrentTimecode.return_value = "00:00:01:12"
        view._allowed.side_effect = [True]
        color_page.ColorMixin._apply_color(view)
        self.assertIn("preview target changed", view.note)
        self.item.AddVersion.assert_not_called()
