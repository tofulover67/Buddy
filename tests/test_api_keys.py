"""Exercise Mac API key protection on both platforms with an in-memory Keychain."""

import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock
import zipfile

import _paths  # noqa: F401
from fake_keychain import FakeApiKeychain
from core import backup, mac_keychain, secrets_store, tool_dirs
from core.settings_store import ToolSettings
from pages.manual_chat import config, embedder


@unittest.skipUnless(sys.platform == "darwin", "Native Keychain bindings require macOS")
class NativeBindingTests(unittest.TestCase):
    def test_native_query_and_data_conversion_without_touching_the_keychain(self):
        import ctypes as ct
        cf, security = mac_keychain._frameworks()
        # Resolve the actual framework constants and build real CF objects.
        # Only the two operations that access the user's Keychain are fake.
        sec = mock.Mock(_handle=security._handle)
        example = bytes(range(32))

        def read(_query, out):
            ct.cast(out, ct.POINTER(ct.c_void_p))[0] = cf.CFDataCreate(None, example, len(example))
            return 0

        sec.SecItemCopyMatching.side_effect = read
        sec.SecItemAdd.return_value = 0
        self.assertEqual(mac_keychain._request(cf, sec, example), (0, None))
        self.assertEqual(mac_keychain._request(cf, sec, None), (0, example))
        sec.SecItemAdd.assert_called_once()
        sec.SecItemCopyMatching.assert_called_once()


class MacApiKeyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.keychain = FakeApiKeychain()
        for patch in (mock.patch.object(secrets_store, "IS_MAC", True),
                      mock.patch.object(secrets_store, "available", True),
                      mock.patch.object(mac_keychain, "_item", self.keychain),
                      mock.patch.object(tool_dirs, "home", return_value=str(self.root / "home"))):
            patch.start()
            self.addCleanup(patch.stop)
        self.path = Path(tool_dirs.file_path("manual_chat"))
        self.path.parent.mkdir(parents=True)
        self.bak = self.path.with_suffix(".json.bak")

    def test_keys_round_trip_and_require_the_original_keychain(self):
        self.assertEqual(secrets_store.lock(""), "")
        self.assertIsNone(self.keychain.value)
        locked = secrets_store.lock("dummy-one")
        self.assertTrue(locked.startswith(secrets_store.MAC_PREFIX))
        self.assertEqual(secrets_store.lock(locked), locked)
        self.assertNotEqual(secrets_store.lock("dummy-one"), locked)
        self.assertEqual(secrets_store.unlock(locked), "dummy-one")
        self.assertEqual(secrets_store.unlock(locked[:-4]), "")
        self.assertEqual(secrets_store.unlock("dpapi:AAAA"), "")
        with mock.patch.object(secrets_store, "IS_MAC", False):
            self.assertEqual(secrets_store.unlock(locked), "")
            self.assertEqual(secrets_store.lock(locked), locked)
        self.keychain.value = None
        self.assertEqual(secrets_store.unlock(locked), "")
        self.assertIsNone(self.keychain.value)
        secrets_store.lock("dummy-other")
        self.assertEqual(secrets_store.unlock(locked), "")

    def test_concurrent_creation_reads_back_the_key_that_won(self):
        winner = bytes(range(32))
        with mock.patch.object(mac_keychain, "_item", side_effect=[
                (-25300, None), (-25299, None), (0, winner)]):
            self.assertEqual(mac_keychain.key(True), winner)

    def test_real_settings_migrate_once_including_embedding_and_old_providers(self):
        old = {"api_key": "dummy-first", "provider": "gemini", "api_key_previous": "dummy-old",
               "embed_api_key": "dummy-embed", "embed_backend": embedder.BACKEND_SERVER}
        self.path.write_text(json.dumps(old), encoding="utf-8")
        self.bak.write_text(json.dumps(old), encoding="utf-8")
        settings = ToolSettings("manual_chat")
        config.migrate_legacy_settings(settings)
        self.assertNotIn("dummy", self.path.read_text(encoding="utf-8"))
        self.assertFalse(self.bak.exists())
        again = ToolSettings("manual_chat")
        self.assertFalse(config.lock_stored_keys(again))
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(config.llm_client_from_settings(again).api_key, "dummy-first")
        with mock.patch.object(embedder, "ServerEmbedder") as server:
            embedder.from_settings(again)
            self.assertEqual(server.call_args.args[-1], "dummy-embed")
        again.save()
        self.assertNotIn(b"dummy", self.bak.read_bytes())
        self.bak.write_text(json.dumps(old), encoding="utf-8")
        config.migrate_legacy_settings(again)
        self.assertFalse(self.bak.exists())

    def test_keychain_failure_keeps_the_only_copy_and_stops_new_plaintext_writes(self):
        old = b'{"api_key_gemini":"dummy-first"}'
        self.path.write_bytes(old)
        settings = ToolSettings("manual_chat")
        with mock.patch.object(mac_keychain, "_item", return_value=(-25308, None)):
            with self.assertRaises(OSError):
                config.migrate_legacy_settings(settings)
            with self.assertRaises(OSError):
                settings.save()
            dest = self.root / "out.zip"
            with self.assertRaises(OSError):
                backup.make(dest, ["manual_chat"])
            self.assertFalse(dest.exists())
        self.assertEqual(self.path.read_bytes(), old)
        self.assertFalse(self.bak.exists())
        config.migrate_legacy_settings(settings)
        self.assertNotIn(b"dummy", self.path.read_bytes())

    def test_backup_and_legacy_restore_never_stage_plaintext(self):
        data = b'{"embed_api_key":"dummy-embed"}'
        self.bak.write_bytes(data)
        archive = self.root / "backup.zip"
        backup.make(archive, ["manual_chat"])
        with zipfile.ZipFile(archive) as z:
            saved = z.read(".buddy/tools/manual_chat/settings.json")
            self.assertNotIn(b"dummy", saved)
            self.assertEqual(secrets_store.unlock(json.loads(saved)["embed_api_key"]), "dummy-embed")
        with zipfile.ZipFile(archive, "w") as z:
            z.writestr(backup.MANIFEST, '{"app":"Buddy","format":1}')
            z.writestr(".manual_chat/settings.json", data)
        with mock.patch.object(mac_keychain, "_item", return_value=(-25308, None)):
            with self.assertRaises(backup.BackupError):
                backup.stage_restore(archive, ["manual_chat"])
        self.assertIsNone(backup.pending())
        backup.stage_restore(archive, ["manual_chat"])
        staged = backup.buddy_dir() / backup.PENDING / "home/.buddy/tools/manual_chat/settings.json"
        self.assertNotIn(b"dummy", staged.read_bytes())
        backup.apply_pending(["manual_chat"])
        self.assertNotIn(b"dummy", self.path.read_bytes())
        self.assertEqual(secrets_store.unlock(ToolSettings("manual_chat").get("embed_api_key")), "dummy-embed")
