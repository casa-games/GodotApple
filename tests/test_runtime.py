"""Exercise release integrity checks independently of Xcode and the engine build."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import framework
import runtime
import source


class SourceTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_offline_fetch_refuses_bad_checksum_without_downloading(self):
        archive = self.root / "engine.tar.xz"
        archive.write_bytes(b"unexpected engine")
        with patch.object(source, "ARCHIVE", archive), patch("subprocess.run") as run:
            with self.assertRaisesRegex(ValueError, "invalid source archive"):
                source.fetch(offline=True)
            run.assert_not_called()

    def test_cached_sources_reject_drift_but_allow_generated_objects(self):
        clean, cached = self.root / "clean", self.root / "cached"
        for tree in (clean, cached):
            tree.mkdir()
            (tree / "scene.cpp").write_text("original")
        (cached / "bin").mkdir()
        (cached / "bin/scene.o").write_bytes(b"obj")
        source.compare_sources(clean, cached)
        extra = cached / "extra.cpp"
        extra.touch()
        with self.assertRaisesRegex(ValueError, "Unexpected"):
            source.compare_sources(clean, cached)
        extra.unlink()
        implementation = cached / "scene.cpp"
        implementation.write_text("changed")
        with self.assertRaisesRegex(ValueError, "Changed"):
            source.compare_sources(clean, cached)
        implementation.unlink()
        with self.assertRaisesRegex(ValueError, "Missing"):
            source.compare_sources(clean, cached)
        implementation.symlink_to(clean / "scene.cpp")
        with self.assertRaisesRegex(ValueError, "Linked"):
            source.compare_sources(clean, cached)

    def test_input_changes_do_not_reuse_scons_cache(self):
        key = {"patch": "a", "xcode": "A"}
        self.assertNotEqual(runtime.source_dir(key), runtime.source_dir({**key, "patch": "b"}))
        self.assertNotEqual(runtime.source_dir(key), runtime.source_dir({**key, "xcode": "B"}))

    def test_repeatable_zip_includes_only_the_named_framework(self):
        folder = self.root / framework.FRAMEWORK
        folder.mkdir()
        payload = folder / "lib.a"
        payload.write_bytes(b"binary")
        first = runtime.write_zip(folder, self.root / "a.zip")
        payload.touch()
        second = runtime.write_zip(folder, self.root / "b.zip")
        self.assertEqual(first, second)
        with zipfile.ZipFile(self.root / "b.zip") as archive:
            self.assertEqual(archive.namelist(), ["libgodot.xcframework/lib.a"])
            self.assertEqual(archive.read(archive.namelist()[0]), b"binary")
        payload.write_bytes(b"edited")
        self.assertNotEqual(first, runtime.write_zip(folder, self.root / "c.zip"))

    def test_unusable_replacement_keeps_last_working_framework(self):
        previous = self.root / "framework"
        previous.mkdir()
        (previous / "lib.a").write_bytes(b"old")
        with self.assertRaises(FileNotFoundError):
            runtime.replace_dir(self.root / "missing", previous)
        self.assertEqual((previous / "lib.a").read_bytes(), b"old")


class IntegrationContractTests(unittest.TestCase):
    def test_simulator_cannot_default_to_the_mobile_renderer(self):
        flags = framework.FLAGS
        self.assertTrue({"metal=no", "rendering_device=no", "opengl3=yes"} <= set(flags["simulator"]))
        self.assertTrue({"metal=yes", "rendering_device=yes"} <= set(flags["device"]))

    def test_symbol_free_archive_members_are_recorded(self):
        entries = "\nempty.o:\n\nactive.o:\n_example\n\nlast.o:\n"
        self.assertEqual(framework.empty_objects(entries), ["empty.o", "last.o"])

    def test_entry_points_required_without_standalone_main(self):
        framework.validate_symbols(framework.SYMBOLS)
        for symbol in framework.SYMBOLS:
            with self.assertRaises(ValueError):
                framework.validate_symbols(framework.SYMBOLS - {symbol})
        with self.assertRaises(ValueError):
            framework.validate_symbols(framework.SYMBOLS | {"_main"})

    def test_plist_cannot_repeat_a_slice_or_substitute_an_archive(self):
        common = {"SupportedPlatform": "ios", "SupportedArchitectures": ["arm64"],
                  "LibraryPath": framework.LIBRARY, "HeadersPath": "Headers"}
        device = {**common, "LibraryIdentifier": "ios-arm64"}
        simulator = {**common, "LibraryIdentifier": "ios-arm64-simulator",
                     "SupportedPlatformVariant": "simulator"}
        framework.validate_plist({"AvailableLibraries": [device, simulator]})
        for overrides in ({"LibraryIdentifier": "ios-arm64"}, {"LibraryPath": "../other.a"},
                          {"SupportedPlatformVariant": ""}, {"SupportedArchitectures": ["x86_64"]}):
            with self.assertRaises(ValueError):
                framework.validate_plist({"AvailableLibraries": [device, {**simulator, **overrides}]})

    def test_arm64_device_objects_cannot_pass_for_simulator_objects(self):
        with patch("subprocess.check_output", side_effect=["arm64\n", " platform 2\n"]):
            with self.assertRaisesRegex(ValueError, "incorrect Mach-O platforms"):
                framework.validate_platform(Path("lib.a"), "simulator")


if __name__ == "__main__":
    unittest.main()
