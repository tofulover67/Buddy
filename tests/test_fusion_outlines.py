"""Only static numeric extents can come out of a temporary composition export."""
import unittest
from unittest.mock import Mock

import _paths  # noqa: F401
from pages.buddy_edit import fusion_outlines as outlines


MASK = """Disk = PolylineMask { Inputs = { Polyline = Input { Value = Polyline {
    Points = { { X = -.25, Y = 0.2 }, { X = 0.1, Y = 3E-1 } }
} } } }"""


class OutlineTests(unittest.TestCase):
    def test_only_top_level_masks_and_plain_values(self):
        text = 'Composition { Tools = ordered() { ' + MASK + ' } }'
        self.assertEqual(outlines.read_masks(text), {"Disk": {"X": [-.25, .1], "Y": [.2, .3]}})
        for other in (MASK.replace("Polyline =", "Polyline2 ="), MASK.replace("X = -.25", "X = call()"),
                      MASK.replace("0.2", "9e999"), MASK.replace("0.2", "0.2, Y = 3"),
                      "Group = GroupOperator { Tools = { " + MASK + " } }",
                      MASK + ", " + MASK, 'Note = "' + MASK + '"', "Note = [=[" + MASK + "]=]",
                      "-- " + MASK.replace("\n", "") + "\n", "--[[" + MASK + "]]"):
            with self.subTest(fragment=other[:40]):
                self.assertFalse(outlines.read_masks(text.replace(MASK, other)))
        self.assertFalse(outlines.read_masks(text[:-1]))

    def test_changed_comp_never_exports(self):
        graph = Mock()
        graph.item.GetFusionCompByIndex.return_value = "another"
        self.assertEqual(outlines.snapshot(graph), {})
        graph.item.ExportFusionComp.assert_not_called()
