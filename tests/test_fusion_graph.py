"""Synthetic scene drafts and graph transactions, with no running Resolve."""
import json
import unittest
from unittest.mock import Mock, patch

import _paths  # noqa: F401
import test_buddy_motion as fixture
from test_ask_workspace import registry
from pages.buddy_edit import fusion_graph as graph
from pages.manual_chat import fusion_reference, fusion_skills, llm
from pages.manual_chat.agent import ManualAgent
from pages.manual_chat.edit_tools import EditTools


def example():
    guide = fusion_skills.GRAPH_GUIDE
    return json.JSONDecoder().raw_decode(guide[guide.index('{"target":"empty"'):])[0]


class GraphTests(unittest.TestCase):
    def setUp(self):
        fixture.MotionTests.setUp(self)
        for tool in list(self.comp.tools.values()):
            if tool is not self.out:
                tool.Delete()
        self.comp.GetToolList = lambda selected: {} if selected else dict(self.comp.tools)
        self.editor = EditTools()
        self.info = json.loads(self.editor.inspect(self.controller, 0))
        self.scene = self.editor.scene
        self.plan = example()

        def port_attrs(port, field=None):
            kind = port.tool.reg_id
            if isinstance(port, fixture.Output):
                data = fixture.output_attrs(port)
                data["OUTS_DataType"] = graph.TYPES.get(kind, ("Image",))[0]
            else:
                data = fixture.pin_attrs(port)
                if kind == "Merge3D" and port.name.startswith("SceneInput"):
                    data["INPS_DataType"] = graph.SPACE
                elif port.name in ("Region", "Style", "OutputMode", "RendererType", "Shape"):
                    data["INPS_DataType"] = "FuID"
                elif port.name == "EffectMask":
                    data["INPS_DataType"] = "Mask"
                elif kind in graph.TYPES:
                    data["INPS_DataType"] = dict(graph.TYPES[kind][1]).get(port.name, "Number")
            return data[field] if field else data
        for cls in (fixture.Input, fixture.Output):
            self.enter_patch(cls, port_attrs)

    def enter_patch(self, cls, method):
        patcher = patch.object(cls, "GetAttrs", method)
        patcher.start()
        self.addCleanup(patcher.stop)

    def apply(self, allowed=lambda: True):
        return graph.apply(self.controller, self.scene, self.plan, allowed)

    def test_chat_can_draft_on_zero_connections_without_applying(self):
        self.assertEqual(self.info["total"], 0)
        self.assertIn("empty", self.info["graph_targets"])
        client = Mock()
        client.chat.side_effect = [
            llm.Reply(tool_calls=[llm.ToolCall("scan", "inspect_fusion", {})]),
            llm.Reply(tool_calls=[llm.ToolCall("format", "edit_guide", dict(kind="graph"))]),
            llm.Reply(tool_calls=[llm.ToolCall("create", "draft_edit", dict(kind="graph", plan=json.dumps(self.plan)))]),
            llm.Reply(content="Review this proposal.")]
        agent = ManualAgent(None, client, lambda: self.controller, registry(), allow_reads=True)
        result = agent.ask("Make a 3D particle field with a floor")
        self.assertFalse(result.error)
        draft = result.edits["graph"]
        self.assertEqual(self.plan, draft.plan)
        self.assertIn("pEmitter", str(graph.describe(draft.graph, draft.plan)))
        self.assertEqual(len(self.comp.tools), 1)
        self.item.ExportFusionComp.assert_not_called()

    def test_no_read_consent_or_uninspected_targets(self):
        with self.assertRaises(ValueError):
            EditTools().validate(dict(kind="graph", plan=json.dumps(self.plan)))
        self.editor.nodes_seen.clear()
        with self.assertRaises(ValueError):
            self.editor.validate(dict(kind="graph", plan=json.dumps(self.plan)))
        self.assertNotIn("graph_creation", fusion_reference.lookup(dict(query="pEmitter"), None, False)[0])
        info = fusion_reference.lookup(dict(query="pEmitter"), None, True)[0]
        self.assertIn("CubeRgn.Width", info["graph_creation"]["values"])
        self.assertIsNone(info["insert_on"])

    def test_new_scene_and_undo(self):
        added = self.apply()
        tools = [self.comp.FindTool(k[0]) for k in added]
        self.assertEqual(len(tools), len(self.plan["nodes"]))
        self.assertIs(self.out.Input.source, tools[-1].Output)
        self.assertIs(tools[1].Input.source, tools[0].Output)
        self.assertIs(tools[2].Input.source, tools[1].Output)
        self.assertIs(tools[5].SceneInput3.source, tools[4].Output)
        self.assertEqual(tools[0].GetInput("Region"), "CubeRgn")
        self.assertEqual(self.comp.locked, 0)
        self.item.ExportFusionComp.assert_called_once()

    def rescan(self, *inspect):
        self.editor.reset("")
        self.editor.inspect(self.controller, 0)
        self.scene = self.editor.scene
        for i in inspect:
            self.editor.inspect(self.controller, 0, i)

    def test_link_requires_inspection_refuses_occupied_and_rolls_back(self):
        upstream = self.comp.AddTool("Background")
        dest = self.comp.AddTool("Blur")
        self.plan = dict(target="branch", nodes=[],
                         links=[dict(source={"existing": 0}, node=1, input="Input")])
        self.rescan()
        args = dict(kind="graph", plan=json.dumps(self.plan))
        with self.assertRaises(ValueError):
            self.editor.validate(args)
        detail = json.loads(self.editor.inspect(self.controller, 0, 1))
        self.assertIn("Input", detail["open_inputs"])
        draft = self.editor.validate(args)
        self.assertIsNone(dest.Input.source)
        self.assertIn("Background", str(graph.describe(draft.graph, draft.plan)))
        with self.assertRaises(ValueError):
            self.apply(lambda: dest.Input.source is None)
        self.assertIsNone(dest.Input.source)
        self.apply()
        self.assertIs(dest.Input.source, upstream.Output)
        self.rescan(1)
        with self.assertRaises(ValueError):
            self.editor.validate(args)
        self.assertIs(dest.Input.source, upstream.Output)

    def test_existing_image_can_fill_an_empty_mediaout_only_once(self):
        source = self.comp.AddTool("Background")
        self.rescan(1)
        self.plan = dict(target="branch", nodes=[],
                         links=[dict(source={"existing": 0}, node=1, input="Input")])
        self.editor.validate(dict(kind="graph", plan=json.dumps(self.plan)))
        self.apply()
        self.assertIs(self.out.Input.source, source.Output)
        self.rescan(1)
        self.assertEqual(graph.wiring.open_inputs(self.scene, 1), {})
        with self.assertRaises(ValueError):
            self.apply()

    def test_new_mask_to_existing_free_socket_and_protected_input(self):
        layer = self.comp.AddTool("Background")
        self.rescan(0)
        self.plan = dict(target="branch", nodes=[dict(type="RectangleMask", values={"Width": .2})],
                         links=[dict(source=0, node=0, input="EffectMask")])
        self.editor.validate(dict(kind="graph", plan=json.dumps(self.plan)))
        layer.EffectMask.SetExpression("protected")
        with self.assertRaises(ValueError):
            self.apply()
        self.item.ExportFusionComp.assert_not_called()
        layer.EffectMask.SetExpression(None)
        self.apply()
        self.assertEqual(layer.EffectMask.source.tool.reg_id, "RectangleMask")

    def test_cycle_through_new_or_existing_nodes_blocked(self):
        first = self.comp.AddTool("Blur")
        second = self.comp.AddTool("Blur")
        second.Input.ConnectTo(first.Output)
        self.rescan(0, 1)
        plans = [
            dict(nodes=[], links=[dict(source={"existing": 1}, node=0, input="Input")]),
            dict(nodes=[dict(type="Blur", inputs=[{"existing": 1}])],
                 links=[dict(source=0, node=0, input="Input")]),
            dict(nodes=[], links=[dict(source={"existing": 0}, node=0, input="Input")])]
        for plan in plans:
            with self.assertRaisesRegex(ValueError, "cycle"):
                graph.validate(self.scene, dict(plan, target="branch"))
        second.Input.ConnectTo(None)
        self.rescan(0, 1)
        with self.assertRaisesRegex(ValueError, "cycle"):
            graph.validate(self.scene, dict(target="branch", nodes=[], links=[
                dict(source={"existing": 0}, node=1, input="Input"),
                dict(source={"existing": 1}, node=0, input="Input")]))
        self.item.ExportFusionComp.assert_not_called()

    def test_separate_domains_and_new_animation(self):
        for rows in [
                [dict(type="MtlBlinn"), dict(type="Shape3D", aux={"MaterialInput": 0})],
                [dict(type="uShape"), dict(type="uTransform", inputs=[0]), dict(type="uRenderer", inputs=[1])],
                [dict(type="Background"), dict(type="ImageToDeep", inputs=[0]), dict(type="DeepToImage", inputs=[1])],
                [dict(type="sText", text="Sample"), dict(type="Extrude3D", inputs=[0])],
                [dict(type="sStar", values={"Points": 8}), dict(type="sRender", inputs=[0])]]:
            graph.validate(self.scene, dict(target="branch", nodes=rows))
        self.plan = dict(target="branch", nodes=[dict(type="Background", animate={
            "TopLeftRed": dict(keys=[[0, 0], [12, 1]], ease="linear")})])
        self.apply()
        source = self.comp.FindTool("Background1").TopLeftRed.source
        self.assertEqual(set(source.tool.keyframes), {101, 113})

    def test_private_title_review_rechecks_words_and_animation(self):
        title = self.comp.AddTool("TextPlus")
        title.SetInput("StyledText", "Private sample")
        pin = title.StyledText
        attrs = dict(INPS_ID="StyledText", INPS_DataType="Text", INPB_External=True,
                     INPID_InputControl="TextEditControl")
        pin.GetAttrs = lambda f=None: attrs[f] if f else attrs
        self.rescan()
        result = self.editor.inspect(self.controller, 0, 1)
        self.assertNotIn("Private sample", result)
        self.assertTrue(json.loads(result)["editable"]["StyledText"]["plain_text"])
        plan = [dict(node=1, control="StyledText", value="New words")]
        graph.nodes.validate(self.scene, plan)
        self.assertIn("Private sample", str(graph.nodes.describe(self.scene, plan)))
        for bad in ["", 2, "x"*501, {"expression": "x"}]:
            with self.assertRaises(ValueError):
                graph.nodes.validate(self.scene, [dict(plan[0], value=bad)])
        title.SetInput("StyledText", "Changed externally")
        with self.assertRaises(ValueError):
            graph.nodes.apply(self.controller, self.scene, plan, lambda: True)
        self.item.ExportFusionComp.assert_not_called()
        title.SetInput("StyledText", "Private sample")
        with self.assertRaises(ValueError):
            graph.nodes.apply(self.controller, self.scene, plan,
                              lambda: title.GetInput("StyledText") != "New words")
        self.assertEqual(title.GetInput("StyledText"), "Private sample")
        graph.nodes.apply(self.controller, self.scene, plan, lambda: True)
        self.assertEqual(title.GetInput("StyledText"), "New words")
        pin.SetExpression("protected")
        self.rescan(1)
        with self.assertRaises(ValueError):
            graph.nodes.validate(self.scene, plan)

    def test_extended_schema_fail_closed(self):
        for row in [
                dict(type="Blur", output="Other"),
                dict(type="Text3D", text="bad\\n" + chr(0)),
                dict(type="Background", text="x"),
                dict(type="sStar", values={"Points": 3.5}),
                dict(type="sStar", values={"Points": True}),
                dict(type="sGrid", values={"CellsX": 10000}),
                dict(type="sStar", animate={"Points": dict(keys=[[0, 3], [5, 5]], ease="linear")}),
                dict(type="TextPlus", values={"StyledText": "content"}),
                dict(type="TextPlus", animate={"FrameRenderScript": dict(keys=[[0, 0], [3, 1]], ease="linear")}),
                dict(type="TextPlus", aux={"FrameRenderScript": 0}),
                dict(type="Background", animate={"TopLeftGreen": {"expression": "x"}})]:
            with self.subTest(row=row), self.assertRaises(ValueError):
                graph.validate(self.scene, dict(target="branch", nodes=[row]))
        self.item.ExportFusionComp.assert_not_called()

    def test_contract_table_is_frozen_and_typed(self):
        self.assertGreater(len(graph.TYPES), 225)
        self.assertGreater(sum(map(len, graph.nodes.FIELDS.values())), 3000)
        for kind, spec in graph.nodes.CONTRACTS.items():
            self.assertFalse(kind.startswith(("ofx.", "KD_", "Fuse.")))
            self.assertLessEqual(set(spec["order"]), spec["inputs"].keys())
            for field, domain in {**spec["inputs"], **spec["outputs"]}.items():
                self.assertRegex(field, r"^[A-Za-z][A-Za-z0-9.]*$")
                self.assertNotRegex(field.lower(), "script|command|file|path|expression|url|button")
                self.assertIn(domain, graph.nodes.DOMAINS | {"Image"})
            if "text" in spec:
                self.assertIn(kind, ("sText", "TextPlus", "Text3D", "MultiText"))
            for field in spec.get("integers", []):
                self.assertIn(field, graph.nodes.FIELDS[kind])

    def test_standalone_tool_without_a_connection(self):
        self.plan = dict(target="branch", nodes=[dict(type="Blur")])
        added, = self.apply()
        self.assertEqual(added[1], "Blur")
        self.assertIsNone(self.out.Input.source)

    def test_new_branch_and_overlay_keep_original(self):
        original = self.comp.AddTool("Background")
        self.out.Input.ConnectTo(original.Output)
        self.editor.reset("")
        info = json.loads(self.editor.inspect(self.controller, 0))
        self.assertIn("overlay", info["graph_targets"])
        self.assertNotIn("empty", info["graph_targets"])
        self.scene = self.editor.scene
        with self.assertRaises(ValueError):
            self.apply()
        self.plan = dict(target="branch", nodes=[dict(type="Blur", inputs=[dict(existing=0)])])
        with self.assertRaises(ValueError):
            graph.validate(self.scene, self.plan, {1})
        self.apply()
        self.assertIs(self.out.Input.source, original.Output)
        self.editor.reset("")
        self.editor.inspect(self.controller, 0)
        self.scene = self.editor.scene
        self.plan = dict(target="overlay", nodes=[dict(type="RectangleMask"), dict(type="Background", mask=0)])
        added = self.apply()
        mask, fill, merge = [self.comp.FindTool(k[0]) for k in added]
        self.assertIs(self.out.Input.source, merge.Output)
        self.assertIs(merge.Background.source, original.Output)
        self.assertIs(merge.Foreground.source, fill.Output)
        self.assertIs(fill.EffectMask.source, mask.Mask)

    def test_bad_data_domains_and_particle_branches(self):
        for step in (dict(type="RunCommand"), dict(type="Loader"), dict(type="MacroOperator"),
                     dict(type="Shape3D", shape="Other"), dict(type="Background", script="x"),
                     dict(type="Camera3D", values={"AoV": True}),
                     dict(type="pEmitter", values={"Number": float("inf")}),
                     dict(type="pEmitter", values={"ParticleStyle.Size": "x"}),
                     dict(type="Transform", inputs=[0]),
                     dict(type="Background", values={"FrameRenderScript": 1})):
            with self.subTest(step=step), self.assertRaises(ValueError):
                graph.validate(self.scene, dict(target="branch", nodes=[step]))
        for steps in [
                [dict(type="Background"), dict(type="pRender", inputs=[0])],
                [dict(type="pEmitter"), dict(type="pRender", inputs=[0]),
                 dict(type="pRender", inputs=[0]), dict(type="Merge3D", inputs=[1, 2])],
                [dict(type="Blur", inputs=[dict(existing=0)])],
                [dict(type="Background")] * 41]:
            with self.assertRaises(ValueError):
                graph.validate(self.scene, dict(target="branch", nodes=steps))
        self.item.ExportFusionComp.assert_not_called()

    def test_protected_target_permission_backup_and_stale_draft(self):
        with self.assertRaises(ValueError):
            self.apply(lambda: False)
        self.out.Input.SetExpression("protected")
        with self.assertRaises(ValueError):
            self.apply()
        self.out.Input.SetExpression(None)
        self.item.ExportFusionComp.assert_not_called()
        self.item.ExportFusionComp.side_effect = None
        self.item.ExportFusionComp.return_value = False
        with self.assertRaises(RuntimeError):
            self.apply()
        self.out.Input.ConnectTo(self.comp.AddTool("Background").Output)
        with self.assertRaises(ValueError):
            self.apply()

    def artwork(self):
        add = self.comp.AddTool
        self.sky = add("Background")
        self.fill = add("Background")
        self.fill.SetAttrs({"TOOLS_Name": "SunDisc_Paint_L1XV02"})
        self.mask = add("PolylineMask")
        self.mask.SetAttrs({"TOOLS_Name": "SunDisc_Mask1_L1XV02"})
        self.mask.SetInput("Center", {1: .5, 2: .5})
        self.mask.SetInput("Polyline", {"Points": {1: {"X": .2, "Y": .1}, 2: {"X": .3, "Y": .2}}})
        self.fill.EffectMask.ConnectTo(self.mask.Output)
        self.layer = add("Merge")
        self.layer.SetAttrs({"TOOLS_Name": "SunDisc_L1XV02"})
        self.layer.Foreground.ConnectTo(self.fill.Output)
        self.layer.Background.ConnectTo(self.sky.Output)
        self.layer.Angle.SetExpression("time")
        self.other = add("Merge")
        self.other.Foreground.ConnectTo(add("Background").Output)
        self.other.Background.ConnectTo(self.layer.Output)
        self.out.Input.ConnectTo(self.other.Output)
        self.editor.reset("Keep the current scene and only adjust the sun.")
        data = self.editor.inspect(self.controller, 0)
        self.assertNotIn("SunDisc", data)
        self.assertNotIn("time", data)
        info = json.loads(data)
        self.assertIn("layer", info["graph_targets"])
        self.assertEqual(len([n for n in info["nodes"] if n.get("subject_match")]), 3)
        connection, = [e["index"] for e in info["connections"] if e.get("layer") and e.get("subject_branch")]
        self.other_id, = [e["index"] for e in info["connections"] if e.get("layer") and e["index"] != connection]
        self.scene = self.editor.scene
        i = self.scene.index[fixture.motion._id(self.mask)]
        details = json.loads(self.editor.inspect(self.controller, 0, i))
        self.assertEqual(details["anchor_bounds"], {"X": [.7, .8], "Y": [.6, .7]})
        self.assertNotIn("Points", details)
        self.plan = dict(target="layer", connection=connection, position="behind",
                         nodes=[dict(type="sStar"), dict(type="sRender", inputs=[0])])

    def test_first_page_measures_later_layers_without_disclosing_names_or_raw_paths(self):
        from pathlib import Path
        self.artwork()
        self.mask.SetInput("Polyline", None)  # the bridge dropped the native value
        self.mask.SetInput("Size", .5)
        for i in range(65):
            self.comp.AddTool("Background").SetAttrs({"TOOLS_Name": "Detail" + str(i)})
        self.comp.GetPrefs = lambda key: {"Width": 1920, "Height": 1080}.get(key.rsplit(".", 1)[-1], 24)
        exported = []

        def export(path, index):
            self.assertEqual(index, 2)
            exported.append(Path(path))
            Path(path).write_text("""Composition {
                Tools = {
                    SunDisc_Mask1_L1XV02 = PolylineMask {
                        Inputs = {
                            Comments = Input { Value = "Private note }" },
                            Polyline = Input { Value = Polyline { Closed = true, Points = {
                                { X = -0.2, Y = -1e-1, LX = 10 }, { X = 0.2, Y = 0.1 }
                            } } },
                            Polyline2 = Input { Value = Polyline {} }
                        }
                    }
                }
            }""")
            return True

        self.item.ExportFusionComp.side_effect = export
        self.editor.reset("Adjust the sun")
        raw = self.editor.inspect(self.controller, 0)
        self.assertNotIn("SunDisc", raw)
        self.assertNotIn("Private note", raw)
        self.assertNotIn("LX", raw)
        info = json.loads(raw)
        self.assertEqual(info["frame_size"], [1920, 1080])
        row, = info["subject_layers"]
        self.assertEqual(row["local_center"], [.5, .5])
        self.assertAlmostEqual(row["local_size"][0], .2)
        self.assertAlmostEqual(row["local_size"][1], .1)
        i = row["source"]["mask"]
        self.assertGreaterEqual(i, 60)
        self.assertFalse(info["graph_map"]["truncated"])
        self.assertEqual(info["graph_map"]["nodes"][i], ["PolylineMask"])
        self.assertNotIn(i, self.editor.scene.details)
        self.editor.inspect(self.controller, 0, i)
        self.editor.share_names = True
        named = json.loads(self.editor.inspect(self.controller, 0))
        self.assertEqual(named["graph_map"]["nodes"][i][1], "SunDisc_Mask1_L1XV02")
        self.assertEqual(len(exported), 1)
        self.assertFalse(exported[0].exists())

    def test_protected_outline_is_never_exported_for_measurement(self):
        self.artwork()
        self.mask.Polyline.SetExpression("untrusted")
        self.editor.reset("Adjust the sun")
        info = json.loads(self.editor.inspect(self.controller, 0))
        self.assertNotIn("local_center", info["subject_layers"][0])
        self.item.ExportFusionComp.assert_not_called()

    def test_local_detail_preserves_stack_and_motion(self):
        self.artwork()
        draft = self.editor.validate(dict(kind="graph", plan=json.dumps(self.plan)))
        self.assertIn("SunDisc", str(graph.describe(self.scene, draft.plan)))
        before = set(self.comp.tools)
        added = self.apply()
        star, render, merge = [self.comp.FindTool(k[0]) for k in added]
        self.assertEqual(set(self.comp.tools) - before, {k[0] for k in added})
        self.assertIs(render.Input.source, star.Output)
        self.assertIs(merge.Background.source, render.Output)
        self.assertIs(merge.Foreground.source, self.fill.Output)
        self.assertIs(self.layer.Foreground.source, merge.Output)
        self.assertIs(self.layer.Background.source, self.sky.Output)
        self.assertIs(self.other.Background.source, self.layer.Output)
        self.assertIs(self.out.Input.source, self.other.Output)
        self.assertEqual(self.layer.Angle.GetExpression(), "time")
        self.item.ExportFusionComp.assert_called_once()

    def test_layer_scope_refuses_rebuild_wrong_wire_and_unseen_connections(self):
        self.artwork()
        for plan in [dict(self.plan, connection=self.other_id), dict(self.plan, connection=0),
                     dict(self.plan, connection=True), dict(self.plan, position="replace"),
                     dict(self.plan, links=[]), dict(self.plan, nodes=[dict(type="Blur", inputs=[dict(existing=0)])]),
                     dict(target="overlay", nodes=[dict(type="Background")]),
                     dict(target="branch", nodes=[dict(type="Background")])]:
            with self.subTest(plan=plan), self.assertRaises(ValueError):
                self.editor.validate(dict(kind="graph", plan=json.dumps(plan)))
        self.editor.seen.clear()
        with self.assertRaises(ValueError):
            self.editor.validate(dict(kind="graph", plan=json.dumps(self.plan)))
        self.item.ExportFusionComp.assert_not_called()

    def test_layer_rechecks_inspected_geometry_and_shared_ancestors(self):
        self.artwork()
        self.mask.SetInput("Center", {1: .8, 2: .4})
        with self.assertRaisesRegex(ValueError, "inspected layer"):
            self.apply()
        self.item.ExportFusionComp.assert_not_called()
        self.comp.AddTool("Blur").Input.ConnectTo(self.fill.Output)
        self.editor.reset("Only change the sun.")
        self.editor.inspect(self.controller, 0)
        scene = self.editor.scene
        mask_index = scene.index[fixture.motion._id(self.mask)]
        with self.assertRaisesRegex(ValueError, "shared"):
            self.editor._check_branch(nodes=[mask_index])
        # An insert confined to the one foreground is still safe.
        edge = next(i for i, e in enumerate(scene.graph.edges) if e.pin is self.layer.Foreground)
        self.editor._check_branch([edge])

    def test_layer_rollback_and_stale_wire(self):
        self.artwork()
        before = set(self.comp.tools)
        self.plan["position"] = "above"
        with self.assertRaises(ValueError):
            self.apply(lambda: self.layer.Foreground.source is self.fill.Output)
        self.assertIs(self.layer.Foreground.source, self.fill.Output)
        self.assertEqual(set(self.comp.tools), before)
        self.layer.Foreground.ConnectTo(self.sky.Output)
        with self.assertRaises(ValueError):
            self.apply()
        self.assertIs(self.layer.Foreground.source, self.sky.Output)
        self.assertIs(self.out.Input.source, self.other.Output)

    def test_agent_recovers_from_a_full_redraw_attempt(self):
        self.artwork()
        art = dict(background="#111111", layers=[dict(name="Disk", fill="#ffffff", ellipse=[80,80,18,18])])
        client = Mock()
        client.chat.side_effect = [
            llm.Reply(tool_calls=[llm.ToolCall("v", "draft_edit", dict(kind="vectors", plan=json.dumps(art)))]),
            llm.Reply(tool_calls=[llm.ToolCall("i", "inspect_fusion", {})]),
            llm.Reply(tool_calls=[llm.ToolCall("g", "draft_edit", dict(kind="graph", plan=json.dumps(self.plan)))]),
            llm.Reply(content="Review the new detail.")]
        agent = ManualAgent(None, client, lambda: self.controller, registry(), allow_reads=True)
        result = agent.ask("Only change the sun. Give it points around the disc.")
        self.assertEqual(list(result.edits), ["graph"], result.error)
        first_tool = next(m for m in client.chat.call_args.args[1] if m["role"] == "tool")
        self.assertIn("inspect_fusion", first_tool["content"])
        self.item.ExportFusionComp.assert_not_called()

    def combined_edit(self):
        self.beams = [self.comp.AddTool("EllipseMask") for _ in range(3)]
        for beam in self.beams:
            beam.SetInput("Level", 1)
        self.artwork()
        self.changes = []
        for beam in self.beams:
            i = self.scene.index[fixture.motion._id(beam)]
            self.scene.inspect(i)
            self.changes.append(dict(node=i, control="Level", value=0))
        self.plan.update(position="above", nodes=[
            dict(type="EllipseMask", animate=dict(Level=dict(ease="smooth", keys=[[0,0],[9,.2],[19,0]]))),
            dict(type="Background", mask=0)])
        self.before = set(self.comp.tools)

    def test_single_backup_and_undo_for_nodes_and_graph(self):
        self.combined_edit()
        with patch.object(self.comp, "StartUndo") as start, patch.object(self.comp, "EndUndo") as end:
            added = graph.apply(self.controller, self.scene, self.plan, lambda: True, self.changes)
        start.assert_called_once()
        end.assert_called_once_with(True)
        self.item.ExportFusionComp.assert_called_once()
        self.assertEqual([b.GetInput("Level") for b in self.beams], [0, 0, 0])
        mask, fill, merge = [self.comp.FindTool(k[0]) for k in added]
        self.assertEqual(set(mask.Level.source.tool.keyframes), {101, 110, 120})
        self.assertIs(fill.EffectMask.source, mask.Mask)
        self.assertIs(merge.Background.source, self.fill.Output)
        self.assertIs(self.layer.Foreground.source, merge.Output)
        self.assertEqual(self.layer.Angle.GetExpression(), "time")

    def test_combined_failure_on_last_wire_restores_previous_controls(self):
        self.combined_edit()
        pin = self.layer.Foreground
        connect = pin.ConnectTo

        def refuse_new_wire(output):
            connect(output)
            if output is not self.fill.Output:
                raise RuntimeError("Connection failed")
            return True

        pin.ConnectTo = refuse_new_wire
        with self.assertRaisesRegex(RuntimeError, "Connection failed"):
            graph.apply(self.controller, self.scene, self.plan, lambda: True, self.changes)
        self.assertEqual([b.GetInput("Level") for b in self.beams], [1, 1, 1])
        self.assertIs(pin.source, self.fill.Output)
        self.assertEqual(set(self.comp.tools), self.before)
        self.assertEqual(self.comp.locked, 0)

    def test_combined_apply_stops_if_either_part_is_stale(self):
        self.combined_edit()
        self.beams[1].SetInput("Level", .4)
        with self.assertRaises(ValueError):
            graph.apply(self.controller, self.scene, self.plan, lambda: True, self.changes)
        self.beams[1].SetInput("Level", 1)
        self.layer.Foreground.ConnectTo(self.sky.Output)
        with self.assertRaises(ValueError):
            graph.apply(self.controller, self.scene, self.plan, lambda: True, self.changes)
        self.item.ExportFusionComp.assert_not_called()
        self.assertEqual([b.GetInput("Level") for b in self.beams], [1, 1, 1])
        self.assertEqual(set(self.comp.tools), self.before)

    def test_combined_rollback_during_controls_and_after_last_wire(self):
        self.combined_edit()
        for allowed in (lambda: self.beams[0].GetInput("Level") == 1,
                        lambda: self.layer.Foreground.source is self.fill.Output):
            with self.assertRaises(ValueError):
                graph.apply(self.controller, self.scene, self.plan, allowed, self.changes)
            self.assertEqual([b.GetInput("Level") for b in self.beams], [1, 1, 1])
            self.assertEqual(set(self.comp.tools), self.before)
            self.assertIs(self.layer.Foreground.source, self.fill.Output)
            self.assertEqual(self.comp.locked, 0)

    def test_overlay_rollback_restores_exact_output(self):
        original = self.comp.AddTool("Background")
        self.out.Input.ConnectTo(original.Output)
        self.editor.reset("")
        self.editor.inspect(self.controller, 0)
        self.scene = self.editor.scene
        self.plan = dict(target="overlay", nodes=[dict(type="FastNoise")])
        with self.assertRaises(ValueError):
            self.apply(lambda: self.out.Input.source is original.Output)
        self.assertIs(self.out.Input.source, original.Output)
        self.assertEqual(len(self.comp.tools), 2)

    def test_contracts_exclude_external_and_executable_tools(self):
        for kind in ("RunCommand", "Loader", "Saver", "Custom", "MacroOperator", "FileLUT"):
            self.assertNotIn(kind, graph.TYPES)
        for kind in graph.TYPES:
            self.assertIn(kind, fusion_reference.catalog())
            contract = graph.contract(kind)
            for name in contract["values"]:
                self.assertNotRegex(name.lower(), "script|command|file|path|expression|url|button")
        for shape, names in graph.SHAPES.items():
            limits = graph.fields("Shape3D", shape)
            for field in names:
                self.assertIn("Surface" + shape + "Inputs." + field, limits)

    def test_partial_build_and_final_switch_rollback(self):
        for allowed in (lambda: len(self.comp.tools) < 4, lambda: self.out.Input.source is None):
            with self.assertRaises(ValueError):
                self.apply(allowed)
            self.assertIsNone(self.out.Input.source)
            self.assertEqual(len(self.comp.tools), 1)
            self.assertEqual(self.comp.locked, 0)
