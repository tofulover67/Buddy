"""Fusion library, reviewed insertion and typed control boundaries."""
import json
import math
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import _paths  # noqa: F401
import test_buddy_motion as fixture
from pages.buddy_edit import fusion_effects as fx, fusion_nodes as nodes, motion
from pages.manual_chat import fusion_reference as ref, harness, llm
from pages.manual_chat.agent import ManualAgent
from pages.manual_chat.edit_tools import EditTools


class LibraryTests(unittest.TestCase):
    def test_policy_is_a_strict_subset_of_local_reference(self):
        self.assertGreater(len(ref.guides()), 300)
        self.assertGreater(len(nodes.FIELDS), 190)
        self.assertGreater(len(fx.DOMAINS), 80)
        self.assertLessEqual(fx.DOMAINS.keys(), nodes.FIELDS.keys())
        self.assertLessEqual(nodes.FIELDS.keys(), ref.guides().keys())
        self.assertEqual(ref.guides().keys(), ref.catalog().keys())
        for kind, fields in nodes.FIELDS.items():
            self.assertFalse(kind.startswith(("ofx.", "Fuse.", "KD_")))
            for name, (low, high) in fields.items():
                self.assertRegex(name, r"^[A-Za-z][A-Za-z0-9.]*$")
                self.assertNotRegex(name.lower(), "script|command|file|path|expression|url|button")
                self.assertTrue(math.isfinite(low) and math.isfinite(high) and low < high)
        for kind, domain in fx.DOMAINS.items():
            inputs, outputs = ref.catalog()[kind][-2:]
            self.assertIn(fx.INPUTS[domain]+" "+domain, inputs)
            self.assertIn(domain, outputs)
        for name in ("RunCommand", "Loader", "Saver", "Custom", "uExport", "FileLUT", "MacroOperator"):
            self.assertIn(name, ref.catalog())
            self.assertNotIn(name, nodes.FIELDS)

    def test_focused_local_manual_and_no_external_retrieval(self):
        def page(n, text):
            return dict(chapter_no=8, chapter_title="Matte Nodes", section="Fusion Page Effects",
                        page=n, text=text)
        book = SimpleNamespace(chunks=[
            page(10, "## **Clean Plate**\nUnrelated text\n## **Delta Keyer**\nIntroduction"),
            page(11, "##### **Pre Blur**\nTest softening."),
            page(12, "## **Difference Keyer** [DfK]\nOther content")], search=Mock())
        detail, hits = ref.lookup(dict(query="green screen", focus="PreBlur"), book, True)
        self.assertEqual(detail["id"], "DeltaKeyer")
        self.assertEqual(detail["manual_control_pages"], {"Pre Blur": 11})
        self.assertEqual(hits[0].page, 11)
        self.assertNotIn("Unrelated", str(detail))
        self.assertNotIn("Other content", str(detail))
        book.search.assert_not_called()

    def test_no_editor_or_project_permission_needed_for_help(self):
        client, connect = Mock(), Mock()
        client.chat.side_effect = [llm.Reply(tool_calls=[
            llm.ToolCall("call", "fusion_reference", dict(query="particle turbulence"))]),
            llm.Reply(content="Done")]
        agent = ManualAgent(None, client, connect, registry=[], allow_reads=False)
        result = agent.ask("How does turbulence work?")
        self.assertFalse(result.error)
        detail = json.loads(client.chat.call_args.args[1][-1]["content"])
        self.assertEqual(detail["id"], "pTurbulence")
        self.assertFalse(detail["supported_controls"] or detail["insert_on"])
        connect.assert_not_called()

    def test_reference_cannot_run_anything(self):
        offered = harness.ToolSet([ref.SPEC])
        for args in (dict(query="Blur", script="ignored"), dict(query="Blur", approved=True),
                     dict(query="a"*101), dict(query="Blur", page=True)):
            with self.assertRaises(llm.LLMError):
                offered.check(llm.ToolCall("call", "fusion_reference", args))
        detail, _ = ref.lookup(dict(query="RunCommand"), None, True)
        self.assertFalse(detail["insert_on"] or detail["supported_controls"])
        self.assertIn("pEmitter", str(ref.lookup(dict(query="particles"), None, True)))
        self.assertEqual(ref.lookup(dict(query="SGlo"), None, True)[0]["id"], "SoftGlow")


class InsertTests(unittest.TestCase):
    def setUp(self):
        fixture.MotionTests.setUp(self)
        self.editor = EditTools()
        self.editor.inspect(self.controller, 0)
        self.scene = self.editor.scene
        self.plan = dict(connection=self.ix, effects=[
            dict(type="SoftGlow", controls=[dict(control="Gain", value=1.25)]),
            dict(type="CameraShake", controls=[dict(control="OverallStrength",
                                                    keys=[[0, 0], [12, .25]], ease="smooth")])])
        add = self.comp.AddTool

        def create(kind, *args):
            tool = add(kind, *args)
            if kind == "SoftGlow":
                tool.SetInput("Gain", 1)
            elif kind == "CameraShake":
                tool.SetInput("OverallStrength", .5)
            return tool
        self.comp.AddTool = create

    def draft(self):
        return self.editor.validate(dict(kind="effects", plan=json.dumps(self.plan)))

    def test_read_only_until_local_apply_preserves_shared_source(self):
        draft = self.draft()
        self.assertIn("OverallStrength", str(fx.describe(draft.graph, draft.plan)))
        self.assertEqual(set(self.comp.tools), self.initial)
        self.item.ExportFusionComp.assert_not_called()
        added = fx.apply(self.controller, self.scene, draft.plan, lambda: True)
        glow, shake = [self.comp.FindTool(k[0]) for k in added]
        self.assertIs(glow.Input.source, self.fx.Output)
        self.assertIs(shake.Input.source, glow.Output)
        self.assertIs(self.merge.Foreground.source, shake.Output)
        self.assertEqual(1.25, glow.GetInput("Gain"))
        self.assertEqual({101, 113}, set(shake.OverallStrength.source.tool.keyframes))
        self.item.ExportFusionComp.assert_called_once()
        fixture.MotionTests.assert_intact(self)

    def test_only_inspected_domains_and_static_contracts(self):
        self.editor.seen.clear()
        with self.assertRaises(ValueError):
            self.draft()
        for effect in [dict(type=kind, controls=[]) for kind in (
                "RunCommand", "pBounce", "sTransform", "Loader", "MacroOperator", "Custom", "ofx.unknown")] + [
                dict(type="Blur", controls=[], output="other"),
                dict(type="Blur", controls=[dict(control="XBlurSize", value=200)]),
                dict(type="Blur", controls=[dict(control="XBlurSize", value=float("nan"))]),
                dict(type="Blur", controls=[dict(control="XBlurSize", value=True)]),
                dict(type="Blur", controls=[dict(control="XBlurSize", value="1")]),
                dict(type="Blur", controls=[dict(control="FrameRenderScript", value=1)]),
                dict(type="Blur", controls=[dict(control="XBlurSize", expression="x")])]:
            with self.subTest(effect=effect), self.assertRaises(ValueError):
                fx.validate(self.scene, dict(connection=self.ix, effects=[effect]))
        self.item.ExportFusionComp.assert_not_called()

    def test_disabled_permission_stale_graph_and_backup(self):
        with self.assertRaises(ValueError):
            fx.apply(self.controller, self.scene, self.plan, lambda: False)
        self.merge.Foreground.source = self.media.Output
        with self.assertRaises(ValueError):
            fx.apply(self.controller, self.scene, self.plan, lambda: True)
        self.item.ExportFusionComp.assert_not_called()
        self.merge.Foreground.source = self.fx.Output
        self.item.ExportFusionComp.side_effect = None
        self.item.ExportFusionComp.return_value = False
        with self.assertRaises(RuntimeError):
            fx.apply(self.controller, self.scene, self.plan, lambda: True)
        self.assertEqual(set(self.comp.tools), self.initial)

    def test_failure_and_permission_revocation_restore_wire(self):
        def revoke():
            return self.merge.Foreground.source is self.fx.Output
        with self.assertRaises(ValueError):
            fx.apply(self.controller, self.scene, self.plan, revoke)
        self.assertEqual(set(self.comp.tools), self.initial)
        self.assertIs(self.merge.Foreground.source, self.fx.Output)
        fixture.MotionTests.assert_intact(self)

    def test_single_consumer_particle_stream_rollback(self):
        source = self.comp.AddTool("pEmitter")
        render = self.comp.AddTool("pRender")
        render.Input.ConnectTo(source.Output)
        base = set(self.comp.tools)
        old_output, old_input = fixture.Output.GetAttrs, fixture.Input.GetAttrs

        def attrs(method, field_name):
            def info(port, field=None):
                v = method(port, field)
                if port.tool.reg_id.startswith("p") and port.name in ("Input", "Output"):
                    if field is None:
                        v[field_name] = "Particles"
                    elif field == field_name:
                        v = "Particles"
                return v
            return info

        original = fx._connect
        def single(pin, output):
            self.assertFalse(output.GetConnectedInputs())
            original(pin, output)
            if pin.tool.reg_id == "pFriction":
                raise RuntimeError("interrupted")

        with patch.object(fixture.Output, "GetAttrs", attrs(old_output, "OUTS_DataType")), \
                patch.object(fixture.Input, "GetAttrs", attrs(old_input, "INPS_DataType")):
            scene = nodes.Inventory(motion.scan(self.controller))
            plan = dict(connection=scene.domains.index("Particles"), effects=[
                dict(type="pFriction", controls=[]), dict(type="pTurbulence", controls=[])])
            with patch.object(fx, "_connect", single), self.assertRaisesRegex(RuntimeError, "interrupted"):
                fx.apply(self.controller, scene, plan, lambda: True)
            self.assertEqual(set(self.comp.tools), base)
            self.assertIs(render.Input.source, source.Output)
            fx.apply(self.controller, scene, plan, lambda: True)
            self.assertIs(render.Input.source.tool.Input.source.tool.Input.source, source.Output)

    def test_modified_or_scripted_slider_is_not_editable(self):
        glow = self.comp.AddTool("SoftGlow")
        glow.Gain.GetAttrs = lambda: dict(INPS_ID="Gain", INPS_DataType="Number", INPB_External=True,
                                         INPS_ExecuteOnChange="untrusted", INPID_InputControl="SliderControl")
        self.assertNotIn("Gain", nodes.controls(glow, "SoftGlow", 0)["editable"])
        glow.Gain.GetAttrs = lambda: dict(INPS_ID="Gain", INPS_DataType="Number", INPB_External=True,
                                         INPID_InputControl="SliderControl", INPN_MaxAllowed=1.1)
        self.assertEqual(nodes.controls(glow, "SoftGlow", 0)["editable"]["Gain"]["limits"], [0, 1.1])
