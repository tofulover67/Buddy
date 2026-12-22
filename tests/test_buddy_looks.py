"""Creative grading math, LUT file order and independent Resolve node writes."""
import tempfile
import unittest
from pathlib import Path

import _paths  # noqa: F401
from pages.buddy_edit import color_resolve, grade, looks
import test_buddy_color as fixtures


class LookTests(unittest.TestCase):
    def test_bleach_contrast_and_chroma(self):
        effect = looks.transform("Bleach bypass", {})
        self.assertLess(effect(.2, .2, .2)[0], .2)
        self.assertGreater(effect(.8, .8, .8)[0], .8)
        values = effect(.6, .4, .3)
        self.assertLess(max(values)-min(values), .3)

    def test_split_tone_and_highlight_protection(self):
        effect = looks.transform("Split tone", {"shadow hue": 240, "high hue": 45})
        low, high = effect(.2, .2, .2), effect(.8, .8, .8)
        self.assertGreater(low[2], low[0])
        self.assertGreater(high[0], high[2])
        for v, result in ((.2, low), (.8, high)):
            self.assertAlmostEqual(.2126*result[0]+.7152*result[1]+.0722*result[2], v)
        self.assertEqual(effect(1, 1, 1), (1, 1, 1))

    def test_hue_wrap_feather_and_neutrals(self):
        effect = looks.transform("Hue selection", {"hue": 357, "saturation": 0})
        self.assertEqual(effect(0, 1, 0), (0, 1, 0))
        self.assertEqual(effect(.6, .6, .6), (.6, .6, .6))
        self.assertLess(effect(1, 0, 0)[0], .52)

    def test_tone_curve_and_bypass(self):
        curve = looks.transform("Tone curve", {})
        self.assertGreater(curve(0, 0, 0)[0], 0)
        self.assertLess(curve(1, 1, 1)[0], 1)
        for name in looks.CONTROLS:
            self.assertEqual(looks.transform(name, {"amount": 0})(.19, .3, .65), (.19, .3, .65))

    def test_cube_order_and_reuse(self):
        data = looks.cube("Split tone", {"amount": 0}, 3).decode().splitlines()
        self.assertEqual(len(data), 28)
        for index, expected in [(1, (0, 0, 0)), (2, (.5, 0, 0)), (4, (0, .5, 0)), (10, (0, 0, .5))]:
            self.assertEqual(tuple(map(float, data[index].split())), expected)
        with tempfile.TemporaryDirectory() as folder:
            spec = {"Bleach bypass": {}}
            paths = looks.save(folder, spec)
            self.assertEqual(paths, looks.save(folder, spec))
            self.assertEqual(len(Path(paths[0]).read_bytes().splitlines()), 33**3+1)

    def test_boundaries_and_global_strength(self):
        for bad in ({"Delete": {}}, {"Split tone": {"pivot": 0}},
                    {"Tone curve": {"amount": float("nan")}}, {"Hue selection": {"path": "test"}}):
            with self.assertRaises(ValueError):
                grade.validate(dict(grade.NEUTRAL, looks=bad))
        adjustment = dict(grade.NEUTRAL, looks={"Split tone": {"amount": .8}, "Tone curve": {}})
        values = grade.combine(grade.NEUTRAL, adjustment, 50)
        self.assertEqual(list(values["looks"]), ["Tone curve", "Split tone"])
        self.assertEqual(values["looks"]["Split tone"]["amount"], .4)

    def test_lut_nodes_and_readback(self):
        env = fixtures.ColorWrites()
        env.setUp()
        env.graph.GetNumNodes.return_value = 6
        identity = color_resolve.target(env.controller)[1]
        applied = {}
        env.graph.SetLUT.side_effect = lambda i, path: applied.setdefault(i, path) == path
        env.graph.GetLUT.side_effect = lambda i: applied.get(i, "")
        values = dict(grade.NEUTRAL, looks=looks.normalize({"Split tone": {}, "Bleach bypass": {}}))
        color_resolve.apply(env.item, identity, values, "", ["bleach.cube", "split.cube"])
        self.assertEqual(applied, {5: "bleach.cube", 6: "split.cube"})
        self.assertEqual(env.item.SetCDL.call_count, 4)

    @unittest.skipUnless(fixtures.Image, "Pillow unavailable")
    def test_preview_of_full_stack(self):
        image = fixtures.Image.new("RGB", (55, 37), (108, 70, 33))
        self.assertNotEqual(grade.preview(image), grade.preview(image, dict(grade.NEUTRAL, looks=looks.DEFAULTS)))
