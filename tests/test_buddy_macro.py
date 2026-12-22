"""Portable Fusion vector macros."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import _paths  # noqa: F401
from pages.buddy_edit import vector_comp, vectors


def scene():
    keys = [[0, 0, 0, 0, 1, 1], [60, 80, 15, 20, 1.2, .5]]
    card = dict(name='Card" } --', rect=[100, 200, 80, 60], fill="#FFEEAA",
                pivot=[140, 230], keys=keys)
    return dict(background="#222244", layers=[
        dict(name="Group", layers=[card], pivot=[120, 180], keys=keys)])


class MacroTests(unittest.TestCase):
    def test_same_macro_inside_comp_and_setting(self):
        args = scene(), (1920, 1080), 150
        packed = vector_comp.composition(*args, single_node=True)
        saved = vector_comp.setting(*args)
        self.assertIn(saved.split("\n", 1)[1].rsplit("\n}, ActiveTool", 1)[0], packed)
        self.assertNotIn("MediaOut", saved)
        self.assertIn('SourceOp = "BuddyPlacement"', packed.split("MediaOut1 = Saver")[1])
        self.assertEqual(saved.count(" = Custom {"), 1)
        self.assertEqual(saved.count(" = MacroOperator {"), 1)
        self.assertEqual(saved.count(" = BezierSpline {"), 10)
        self.assertIn("BuddyControls.Motion1", saved)
        self.assertIn("BuddyControls.Motion2", saved)
        self.assertNotIn('Card" }', saved)
        self.assertNotIn("BuddyControls", vector_comp.composition(*args))

    def test_more_than_eight_tracks(self):
        drawing = scene()
        drawing["layers"] *= 6
        self.assertIn("BuddyControls.Motion12", vector_comp.setting(drawing, (1920, 1080), 150))
        with self.assertRaises(ValueError):
            vector_comp.setting(drawing, (1920, 1080), 60)

    def test_all_fusion_exports_work_without_project_permission(self):
        from pages.buddy_edit import page
        view = Mock(color=False, busy="", draft=[vectors.step_for(scene())])
        view._allowed.return_value = False
        with tempfile.TemporaryDirectory() as folder:
            for kind, filename in (("macro", "macro.setting"), ("nodes", "nodes.setting"), ("comp", "art.comp")):
                target = Path(folder) / filename
                with patch.object(page.QFileDialog, "getSaveFileName", return_value=(str(target), "")):
                    page.BuddyEditPage.on_save_node(view, kind)
                text = target.read_text(encoding="utf-8")
                self.assertEqual("MediaOut1 =" in text, kind == "comp")
                self.assertEqual(" = MacroOperator {" in text, kind == "macro")
                self.assertIn("BezierSpline", text)
            with patch.object(page.QFileDialog, "getSaveFileName", return_value=(str(target), "")):
                page.BuddyEditPage.on_save_node(view, "nodes")
            self.assertEqual(target.read_text(encoding="utf-8"), text)
        view.host.ensure_connected.assert_not_called()
        view.settings.save.assert_not_called()

    def test_macro_cannot_bypass_consent(self):
        from pages.buddy_edit import page
        view = Mock(color=False, busy="", draft=[vectors.step_for(scene())])
        view._allowed.return_value = False
        with patch.object(vector_comp, "apply") as apply:
            page.BuddyEditPage.on_apply(view, "macro")
            apply.assert_not_called()
