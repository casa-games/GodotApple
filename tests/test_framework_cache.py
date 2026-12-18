"""Exercise local immutable framework reuse and rollback with tiny stand-ins."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import runtime
import source


class CacheTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.out = self.root / "libgodot.xcframework"
        self.receipt = self.root / "libgodot.json"
        self.enterContext(patch.multiple(runtime, BUILD=self.root, OUTPUT=self.out, RECEIPT=self.receipt))
        self.key = {"apple": {"python": "3.15.3"}, "godot": {"revision": "a" * 40},
                    "patches": {"ios.patch": "original"}, "sdk": "one"}
        self.cache = runtime.cache_dir(self.key)
        self.folder = self.cache / self.out.name
        self.folder.mkdir(parents=True)
        self.archive = self.folder / "ios-arm64/libgodotkit.a"
        self.archive.parent.mkdir()
        self.archive.write_bytes(b"device")
        sim = self.folder / "ios-arm64-simulator/libgodotkit.a"
        sim.parent.mkdir()
        sim.write_bytes(b"simulator")
        body = {"inputs": self.key, "python": self.key["apple"]["python"],
                "files": source.files(self.folder), "symbol_free_objects": {}}
        manifest = self.cache / self.receipt.name
        manifest.write_text(json.dumps(body))
        (self.cache / "receipt.sha256").write_text(source.sha(manifest))
        self.enterContext(patch.object(runtime, "print", create=True))

    def test_hit_skips_download_scons_and_reassembly(self):
        with patch.object(runtime, "inputs", return_value=self.key), patch.object(runtime, "prepare") as prep, \
                patch.object(runtime, "build") as build:
            runtime.run("build", 1)
            self.assertEqual(source.files(self.out), source.files(self.folder))
            with patch.object(runtime, "activate") as copy:
                runtime.run("build", 1)
                copy.assert_not_called()
            prep.assert_not_called()
            build.assert_not_called()

    def test_stale_or_missing_stage_recovered_without_mutating_cached_copy(self):
        self.assertTrue(runtime.reuse(self.key))
        device = self.out / self.archive.relative_to(self.folder)
        device.write_bytes(b"other revision")
        self.assertEqual(self.archive.read_bytes(), b"device")
        self.assertTrue(runtime.reuse(self.key))
        self.assertEqual(device.read_bytes(), b"device")
        device.unlink()
        self.assertTrue(runtime.reuse(self.key))
        self.assertEqual(device.read_bytes(), b"device")

    def test_changed_revision_patch_or_toolchain_misses(self):
        for delta in ({"godot": {"revision": "b" * 40}}, {"sdk": "new"},
                      {"patches": {"ios.patch": "changed"}}, {"native": {}}, {"options": {}}):
            self.assertFalse(runtime.reuse({**self.key, **delta}))

    def test_corrupt_cache_does_not_replace_staged_framework(self):
        self.out.mkdir()
        old = self.out / "prior"
        old.write_bytes(b"valid")
        self.archive.write_bytes(b"other revision")
        self.assertFalse(runtime.reuse(self.key))
        self.archive.write_bytes(b"device")
        (self.cache / self.receipt.name).write_text("{}")
        self.assertFalse(runtime.reuse(self.key))
        self.assertEqual(old.read_bytes(), b"valid")

    def test_failed_receipt_switch_restores_prior_framework(self):
        self.out.mkdir()
        (self.out / "prior").write_bytes(b"valid")
        self.receipt.write_text("previous")
        with patch.object(Path, "replace", side_effect=OSError("I/O error")), self.assertRaises(OSError):
            runtime.reuse(self.key)
        self.assertEqual((self.out / "prior").read_bytes(), b"valid")
        self.assertEqual(self.receipt.read_text(), "previous")

    def test_clean_build_bypasses_reuse_and_moves_new_source_tree(self):
        def prepare(tree, offline):
            self.assertFalse(offline)
            tree.mkdir()
            (tree / "source").touch()
        with patch.object(runtime, "inputs", return_value=self.key), patch.object(runtime, "reuse") as reuse, \
                patch.object(runtime, "prepare", side_effect=prepare), patch.object(runtime, "build") as build:
            runtime.run("rebuild", 1)
            reuse.assert_not_called()
            build.assert_called_once()
            self.assertTrue((runtime.source_dir(self.key) / "source").exists())
