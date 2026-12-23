"""Group layout with synthetic Fusion boxes, branches and failure cases."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

import _paths  # noqa: F401
from pages.buddy_edit import fusion_graph, fusion_layout as layout


class Tool:
    def __init__(self, comp, name, kind, point, body=None):
        self.comp, self.name, self.kind, self.point = comp, name, kind, point
        self.body = body
        self.locked = False
        comp.tools[name] = self

    def GetAttrs(self, key=None):
        data = dict(TOOLS_Name=self.name, TOOLS_RegID=self.kind, TOOLB_Locked=self.locked)
        return data[key] if key else data

    def SetAttrs(self, change):
        self.Delete()
        self.name = change["TOOLS_Name"]
        self.comp.tools[self.name] = self

    def GetData(self):
        return None

    def SaveSettings(self):
        return {"Tools": {self.name: self.body}}

    def Delete(self):
        del self.comp.tools[self.name]


class Comp:
    def __init__(self):
        self.tools = {}
        self.CurrentFrame = SimpleNamespace(FlowView=self)
        self.Select = Mock()
        self.pasted = []

    def GetToolList(self, selected):
        return self.tools.copy()

    def FindTool(self, name):
        return self.tools.get(name)

    def Paste(self, data):
        self.pasted.append(data)
        (name, body), = data["Tools"].items()
        Tool(self, name, body["__ctor"], (100, 100), body)

    def GetPosTable(self, tool):
        x, y = tool.point
        return {1: x+.036, 2: y+.01}

    def SetPos(self, tool, x, y):
        tool.point = (x, y)
        if tool.kind == "Underlay":
            view = tool.body["ViewInfo"]
            view["Pos"] = {1: x*110 + view["Size"][1]/2, 2: y*33+16.5}


def wire(src, dst, field="Input"):
    return SimpleNamespace(key=(((src.name,), "Output"), (dst.name,), field))


class LayoutTests(unittest.TestCase):
    def setUp(self):
        self.comp = Comp()
        self.box = layout.Frame("Badge_Group", 2, 1, 9, 10, (.2, .3, .5), True)
        self.frame = self.add_box(self.box)
        self.mask = Tool(self.comp, "Oval", "EllipseMask", (3, 4))
        self.paint = Tool(self.comp, "Ink", "Background", (5, 4))
        self.merge = Tool(self.comp, "Badge", "Merge", (7, 4))
        self.edges = [wire(self.mask, self.paint, "EffectMask"), wire(self.paint, self.merge, "Foreground")]

    def add_box(self, box):
        return Tool(self.comp, box.name, "Underlay", (box.left, box.top),
                    box.settings(box.name)["Tools"][box.name])

    def plan(self):
        return layout.Layout(self.comp, self.edges)

    def test_layer_has_its_own_lane_and_keeps_identity_and_color(self):
        other = self.add_box(layout.Frame("Border", 2, 12, 9, 19, (), True))
        flow = self.plan()
        draft = dict(target="layer", nodes=[dict(type="EllipseMask"), dict(type="Background", mask=0)])
        points = fusion_graph._positions(flow, None, draft, SimpleNamespace(GetTool=lambda: self.merge),
                                          SimpleNamespace(GetTool=lambda: self.paint))
        self.assertEqual(points[-1], (5, 4))
        self.assertEqual(points[0][1], points[1][1])
        self.assertNotEqual(points[1][1], points[2][1])
        self.assertEqual(self.paint.point, (5, 4))
        flow.finish(lambda: True)
        frame = layout._frame(self.comp.FindTool(self.box.name))
        self.assertEqual(frame.color, self.box.color)
        self.assertLess(frame.left, self.box.left)
        self.assertEqual((self.mask.point, self.paint.point), ((1, 4), (3, 4)))
        all_points = points + [self.paint.point, self.merge.point, self.mask.point]
        self.assertTrue(all(frame.contains(p) for p in all_points))
        self.assertEqual(len(set(all_points)), len(all_points))
        self.assertIs(other, self.comp.FindTool("Border"))
        self.assertEqual(other.point, (2, 12))

    def test_chain_and_repeated_motion_reserve_space(self):
        flow = self.plan()
        first = flow.chain(self.edges[-1], 2)
        second = flow.chain(self.edges[0], 1)
        self.assertEqual(first, [(3, 4), (5, 4)])
        self.assertFalse(set(first) & set(second))
        self.assertFalse(flow.reserved & set(flow.pos.values()))
        self.assertTrue(all(flow.frames[self.box.name].contains(p) for p in first+second))

    def test_repair_follows_only_the_touched_private_branch(self):
        self.paint.point, self.mask.point = (-3, -4), (-5, -4)
        other = Tool(self.comp, "Other", "Merge", (22, 3))
        shared = Tool(self.comp, "Shared", "Background", (-6, 1))
        self.edges.extend([wire(shared, other), wire(shared, self.merge, "Background")])
        flow = self.plan()
        flow.repair(["Ink"])
        flow.finish(lambda: True)
        self.assertEqual((self.paint.point, self.mask.point), ((5, 4), (3, 4)))
        self.assertEqual(shared.point, (-6, 1))
        self.assertEqual(other.point, (22, 3))
        self.assertFalse(self.comp.pasted)

    def test_avoid_neighbor_and_detached_branch(self):
        neighbor = layout.Frame("Adjacent", -8, 1, 2, 10, (), True)
        self.add_box(neighbor)
        flow = self.plan()
        point, = flow.chain(self.edges[-1], 1)
        self.assertTrue(self.box.contains(point))
        self.assertNotEqual(point[1], self.paint.point[1])
        points = flow.place([(4, 4), (6, 4)])
        for target in (neighbor, self.box):
            self.assertFalse(any(target.contains(p) for p in points))
        self.assertEqual(flow.frames, flow.before)

    def test_locked_or_custom_frames_are_never_replaced_or_replayed(self):
        for custom in (False, True):
            self.frame.locked = not custom
            if custom:
                self.frame.body["Inputs"] = {"Comments": {"Value": "private note"}}
            flow = self.plan()
            point, = flow.chain(self.edges[-1], 1)
            flow.finish(lambda: True)
            self.assertTrue(self.box.contains(point))
            self.assertIs(self.frame, self.comp.FindTool(self.frame.name))
            self.assertFalse(self.comp.pasted)
            self.assertEqual(self.paint.point, (5, 4))

    def test_lost_permission_restores_original_geometry_and_removes_temporary_frame(self):
        flow = self.plan()
        flow.chain(self.edges[-1], 2)
        original = self.comp.tools.copy()
        with self.assertRaises(ValueError):
            flow.finish(lambda: self.paint.point == (5, 4))
        self.assertEqual(self.comp.tools, original)
        self.assertEqual(self.paint.point, (5, 4))
        self.assertEqual(self.mask.point, (3, 4))

    def test_refuses_to_swap_unverified_frame(self):
        flow = self.plan()
        flow.chain(self.edges[-1], 1)
        paste = self.comp.Paste

        def broken(data):
            next(iter(data["Tools"].values()))["ViewInfo"]["Size"][1] = 110
            paste(data)

        self.comp.Paste = broken
        with self.assertRaises(RuntimeError):
            flow.finish(lambda: True)
        self.assertIs(self.comp.FindTool(self.box.name), self.frame)
        self.assertEqual(len(self.comp.tools), 4)
        self.assertEqual(self.paint.point, (5, 4))
