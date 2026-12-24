"""Offline catalog, download and model-scene tests."""
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import _paths  # noqa: F401
import test_fusion_graph as graph_fixture
from test_ask_workspace import registry
from pages.buddy_edit import fusion_graph, model_assets as assets, model_scene
from pages.manual_chat import edit_card, llm
from pages.manual_chat.agent import ManualAgent
from pages.manual_chat.edit_tools import EditTools

CATALOG = {"fir_sample": dict(type=2, dimensions=[1800, 450, 970], polycount=400000,
                              tags=["fir", "coniferous"], categories=["trees"]),
           "rock": dict(type=2, dimensions=[180, 45, 97], polycount=8500,
                        tags=["rock"], categories=["nature"])}
BASE = "https://dl.polyhaven.org/file/ph-assets/Models/"
PARAMS = dict(target="empty", layout="winter", assets=["fir_sample"], count=12)


def file(kind, name):
    return dict(url=BASE + kind + "/1k/fir_sample/" + name, size=5,
                md5=hashlib.md5(b"model", usedforsecurity=False).hexdigest())


def manifest():
    mesh = file("usd", "fir_sample_1k.usdc")
    mesh["include"] = {"textures/leaf.png": file("png", "leaf.png")}
    return dict(usd={"1k": {"usd": mesh}})


class CatalogTests(unittest.TestCase):
    def setUp(self):
        for name, value in [("_catalog", CATALOG), ("_get", manifest()), ("preview", "")]:
            mock = patch.object(assets, name, return_value=value)
            mock.start()
            self.addCleanup(mock.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        mock = patch.object(assets, "library", return_value=self.root)
        mock.start()
        self.addCleanup(mock.stop)
        self.graph = SimpleNamespace(start=0, last=125, fps=25)

    def test_search_ranks_real_catalog_ids_without_sending_the_query(self):
        found = assets.search("snowy evergreen trees")
        self.assertEqual(found[0]["id"], "fir_sample")
        self.assertFalse(assets.search("unmatched"))
        self.assertNotIn("snowy", str(assets._catalog.call_args))
        assets._get.assert_not_called()

    def test_manifest_rejects_traversal_wrong_host_and_oversized_files(self):
        for extra in [dict(url="https://chat.example.com/models"), dict(size=2**34),
                      dict(md5="bad"), dict(url=BASE+"usd/1k/../fir_sample_1k.usdc")]:
            doc = manifest()
            doc["usd"]["1k"]["usd"].update(extra)
            assets._get.return_value = doc
            with self.assertRaises(ValueError):
                assets.manifest("fir_sample", "1k")
        doc = manifest()
        doc["usd"]["1k"]["usd"]["include"] = {"textures/../leaf.png": file("png", "leaf.png")}
        assets._get.return_value = doc
        with self.assertRaises(ValueError):
            assets.manifest("fir_sample", "1k")

    def test_download_atomic_integrity_cache_and_cancel(self):
        b = assets.manifest("fir_sample", "1k")
        for data in (b"short", b"", b"model-extra"):
            with patch.object(assets, "_open", return_value=io.BytesIO(data)), self.assertRaises(ValueError):
                assets.fetch(b, Mock(), lambda: False)
        with self.assertRaises(InterruptedError):
            assets.fetch(b, Mock(), lambda: True)
        self.assertFalse(any(p.is_file() for p in self.root.rglob("*")))
        with patch.object(assets, "_open", side_effect=lambda url: io.BytesIO(b"model")) as opened:
            path = assets.fetch(b, Mock(), lambda: False)
            self.assertEqual((path.parent/"textures"/"leaf.png").read_bytes(), b"model")
            self.assertEqual(assets.fetch(b, Mock(), lambda: False), path)
            self.assertEqual(opened.call_count, 2)
            path.write_bytes(b"wrong")
            assets.fetch(b, Mock(), lambda: False)
            self.assertEqual(opened.call_count, 3)
            self.assertEqual(path.read_bytes(), b"model")

    def test_only_current_search_and_bounded_model_options(self):
        for diff in (dict(assets=["../fake"]), dict(assets=["rock"]), dict(url="external"),
                     dict(seed=True), dict(count=33), dict(quality="8k"), dict(camera=[0, 0, 0, 0]),
                     dict(layout="custom", placements=[["fir_sample", 0, 0, 0, 0, "bad"]])):
            with self.assertRaises(ValueError):
                model_scene.plan(dict(PARAMS, **diff), {"fir_sample"}, self.graph)
        assets._get.assert_not_called()
        heavy = dict(CATALOG["fir_sample"], polycount=3000000)
        with patch.dict(CATALOG, fir_sample=heavy), self.assertRaisesRegex(ValueError, "polygon"):
            model_scene.plan(PARAMS, {"fir_sample"}, self.graph)

    def test_instances_share_mesh_and_create_animated_snow(self):
        plan, models = model_scene.plan(PARAMS, {"fir_sample"}, self.graph)
        self.assertEqual([row["asset"] for row in plan["nodes"] if row["type"] == "uLoader"], models.sources)
        with patch.object(assets, "_open", side_effect=lambda url: io.BytesIO(b"model")) as opened:
            paths = model_scene.prepare(models, Mock(), lambda: False)
        self.assertEqual(opened.call_count, 2)
        layer = paths["fir_sample"].read_text()
        self.assertEqual(layer.count("@./fir_sample_1k.usdc@"), 12)
        self.assertIn("timeSamples", paths["#snow"].read_text())
        self.assertIn("Mesh", paths["#terrain"].read_text())
        self.assertNotIn(str(self.root), layer)

    def test_model_draft_requires_review_and_rechecks_target(self):
        graph_fixture.GraphTests.setUp(self)
        client = Mock()
        calls = [("inspect_fusion", {}), ("search_models", {"query": "fir"}),
                 ("edit_guide", {"kind": "models"}),
                 ("draft_edit", dict(kind="models", plan=json.dumps(PARAMS)))]
        client.chat.side_effect = [llm.Reply(tool_calls=[llm.ToolCall(str(i), name, args)])
                                   for i, (name, args) in enumerate(calls)] + [llm.Reply(content="Review.")]
        agent = ManualAgent(None, client, lambda: self.controller, registry())
        with patch.object(assets, "_open") as opened:
            result = agent.ask("Build a snowy forest with free 3D models.")
            opened.assert_not_called()
        self.assertFalse(result.error)
        draft = result.edits["graph"]
        self.assertIn("Poly Haven", draft.models.describe()[0])
        self.assertEqual(len(self.comp.tools), 1)
        self.item.ExportFusionComp.assert_not_called()
        agent.editor.reset("A new request")
        self.assertEqual(agent.editor.offered_models, set())
        with self.assertRaisesRegex(ValueError, "Download"):
            fusion_graph.apply(self.controller, draft.graph, draft.plan, lambda: True, models=draft.models)
        with self.assertRaises(ValueError):
            fusion_graph.validate(draft.graph, draft.plan)
        self.out.Input.ConnectTo(self.comp.AddTool("Background").Output)
        with self.assertRaisesRegex(ValueError, "changed"):
            fusion_graph.apply(self.controller, draft.graph, draft.plan, lambda: True, models=draft.models,
                               paths=dict.fromkeys(draft.models.sources))
        self.item.ExportFusionComp.assert_not_called()

    enter_patch = graph_fixture.GraphTests.enter_patch

    def test_no_unreviewed_path_in_generic_graph(self):
        graph_fixture.GraphTests.setUp(self)
        for props in (dict(asset="fir_sample"), dict(Filename="user.usdc"), {}):
            with self.assertRaises(ValueError):
                fusion_graph.validate(self.scene, dict(target="branch", nodes=[dict(type="uLoader", **props)]))
        for layout in ("studio", "import", "custom"):
            params = dict(layout=layout, assets=["fir_sample"], target="branch")
            if layout == "custom":
                params["placements"] = [["fir_sample", .2, 0, -.5, 10, 1]]
            plan, models = model_scene.plan(params, {"fir_sample"}, self.scene.graph)
            fusion_graph.validate(self.scene, plan, models=models)
        args = dict(kind="models", plan=json.dumps(PARAMS))
        with self.assertRaises(ValueError):
            EditTools().validate(args)

    def test_declining_or_cancelling_does_not_apply(self):
        graph_fixture.GraphTests.setUp(self)
        plan, models = model_scene.plan(PARAMS, {"fir_sample"}, self.scene.graph)
        card = Mock(motion_graph=self.scene, draft=plan, node_draft=None)
        card.source_draft.models = models
        card.host.ensure_connected.return_value = self.controller
        card._review_rows.return_value = models.describe()
        with patch.object(edit_card, "confirm", side_effect=[False, True]), \
                patch.object(edit_card, "_download", side_effect=InterruptedError) as download, \
                patch.object(fusion_graph, "apply") as apply:
            edit_card.EditCard.review_graph(card)
            download.assert_not_called()
            with self.assertRaises(InterruptedError):
                edit_card.EditCard.review_graph(card)
            apply.assert_not_called()
