"""Exercise release integrity checks independently of Xcode and the engine build."""
import json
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
import toolchain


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

    def test_distribution_keeps_the_project_and_upstream_licenses(self):
        folder = self.root / framework.FRAMEWORK
        runtime.stage_notices(folder / "Notices")
        expected = {
            **source.files(source.ROOT / "notices"),
            "NOTICE": source.sha(source.ROOT / "NOTICE"),
            "GodotApple.txt": source.sha(source.ROOT / "LICENSE"),
        }
        with patch.object(toolchain, "identity", return_value={}):
            self.assertEqual(runtime.inputs()["notices"], expected)
        self.assertEqual(source.files(folder / "Notices"), expected)
        archive = self.root / "demo.zip"
        runtime.write_zip(folder, archive)
        with zipfile.ZipFile(archive) as payload:
            for name in ("LICENSE.txt", "SwiftGodotKit.txt", "COPYRIGHT.txt", "AUTHORS.md"):
                self.assertEqual(payload.read(f"{folder.name}/Notices/{name}"),
                                 (source.ROOT / "notices" / name).read_bytes())
            self.assertEqual(payload.read(f"{folder.name}/Notices/GodotApple.txt"),
                             (source.ROOT / "LICENSE").read_bytes())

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

    def test_incremental_retry_cannot_hide_an_earlier_warning(self):
        def emit_warning(*args, stdout, **kwargs):
            stdout.write("file.mm:8: warning: old API\n")

        with TemporaryDirectory() as temp, patch("subprocess.run", side_effect=emit_warning) as run:
            tree = Path(temp)
            log = tree / "build.log"
            with self.assertRaisesRegex(ValueError, "old API"):
                framework.compile_targets(tree, [], 1, log)
            with self.assertRaisesRegex(ValueError, "fresh compilation"):
                framework.compile_targets(tree, [], 1, log)
            run.assert_called_once()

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

    @staticmethod
    def member(name, platform="2"):
        return (f"lib.a({name}):\nLoad command 0\n      cmd LC_SEGMENT_64\n"
                f"Load command 1\n      cmd LC_BUILD_VERSION\n  cmdsize 24\n platform {platform}\n"
                f"    minos {toolchain.APPLE['ios']}\n      sdk {toolchain.APPLE['ios']}\n   ntools 0\n")

    def test_arm64_device_objects_cannot_pass_for_simulator_objects(self):
        with patch("subprocess.check_output", side_effect=["arm64\n", "__.SYMDEF\nx.o\n", self.member("x.o")]):
            with self.assertRaisesRegex(ValueError, "simulator x.o"):
                framework.validate_platform(Path("lib.a"), "simulator")
        framework.validate_objects(self.member("x.o", "7"), ["x.o"], "simulator")

    def test_every_member_needs_one_build_command_and_matching_targets(self):
        first = self.member("a.o")
        swift = self.member("swift_module.o")
        members = ["a.o", "swift_module.o"]
        framework.validate_objects(first + swift, members, "device")
        version = toolchain.APPLE["ios"]
        for name, wrong in {
            "missing-command": swift.replace("LC_BUILD_VERSION", "LC_VERSION_MIN_IPHONEOS"),
            "missing-member": "",
            "mixed-platform": swift.replace("platform 2", "platform 7"),
            "stale-minimum": swift.replace(f"minos {version}", "minos 15.0"),
            "wrong-sdk": swift.replace(f"sdk {version}", "sdk 26.0"),
            "missing-sdk": swift.replace(f"sdk {version}", ""),
            "duplicate-command": swift + swift[swift.index("Load command 1"):],
            "invalid-field": swift.replace("minos", "sdk"),
            "malformed-value": swift.replace(f"minos {version}", f"minos {version}x"),
        }.items():
            with self.subTest(name=name), self.assertRaises(ValueError):
                framework.validate_objects(first + wrong, members, "device")
        with self.assertRaises(ValueError):
            framework.validate_objects("", [], "device")


class ToolchainTests(unittest.TestCase):
    def test_macos_floor_compares_release_components(self):
        with patch.dict(toolchain.APPLE, {"macos": "27.2"}):
            for value in ("27.2", "27.2.0", "27.2.1", "27.2.12", "27.3", "27.10", "28.0"):
                with self.subTest(value=value), patch.object(toolchain, "output", return_value=value):
                    self.assertEqual(toolchain.host_version(), value)
            for value in ("26.12", "27.0.1", "27.1.99", "27", "27.2 beta", "27.2.1.2", "27.x", ""):
                with self.subTest(value=value), patch.object(toolchain, "output", return_value=value), self.assertRaises(ValueError):
                    toolchain.host_version()

    def test_patch_upgrade_keeps_the_floor_but_changes_build_provenance(self):
        apple = toolchain.APPLE
        observed = iter(["27.2", "27.2.1"])

        def output(*command):
            if command == ("sw_vers", "-productVersion"):
                return next(observed)
            if command[-1] == "--show-sdk-version":
                return apple["macos_sdk"] if command[2] == "macosx" else apple["ios"]
            return {
                "xcodebuild": "Xcode " + apple["xcode"],
                "xcrun": f"Apple Swift version {apple['swift']} (test)",
                "sw_vers": "test-build",
                sys.executable: "uv " + apple["uv"],
            }[command[0]]

        with patch.object(toolchain, "output", side_effect=output), \
                patch.object(toolchain.shutil, "which", return_value=sys.executable), \
                patch.object(toolchain.platform, "python_version", return_value=apple["python"]):
            first, second = runtime.inputs(), runtime.inputs()
        self.assertEqual(first["apple"], second["apple"])
        self.assertEqual((first["os_version"], second["os_version"]), ("27.2", "27.2.1"))
        self.assertNotEqual(runtime.source_dir(first), runtime.source_dir(second))

    def test_manifests_and_all_native_flags_match_configuration(self):
        toolchain.check_declarations()
        for k in ("swift", "ios"):
            with patch.dict(toolchain.APPLE, {k: "0.0"}), self.assertRaises(ValueError):
                toolchain.check_declarations()

    def test_stale_interpreter_and_package_tools_change_source_cache(self):
        with patch.object(toolchain, "output", return_value="0.0"):
            self.assertFalse(toolchain.interpreter_matches(Path(sys.executable)))
        for name in toolchain.APPLE:
            key = {"apple": toolchain.APPLE}
            updated = {"apple": {**toolchain.APPLE, name: "0.0"}}
            self.assertNotEqual(runtime.source_dir(key), runtime.source_dir(updated))

    def test_stale_environment_rebuilt_before_sync_and_checked_again(self):
        with patch.object(toolchain, "interpreter_matches", side_effect=[False, True]), \
                patch.object(toolchain, "output", return_value=toolchain.scons_version()), \
                patch("subprocess.run") as run:
            toolchain.install_tools()
            self.assertEqual(run.call_count, 2)
            self.assertIn("--clear", run.call_args_list[0].args[0])
            self.assertIn("--require-hashes", run.call_args_list[1].args[0])
        with patch.object(toolchain, "interpreter_matches", return_value=False), \
                patch("subprocess.run") as run, self.assertRaisesRegex(ValueError, "SCons interpreter"):
            toolchain.install_tools()
        run.assert_called_once()

    def test_environment_refresh_refuses_unrelated_directories(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            link = root / "link"
            link.symlink_to(root)
            for folder in (root, link):
                with patch.object(toolchain, "PYTHON", folder / "bin/python"), \
                        patch("subprocess.run") as run, self.assertRaisesRegex(ValueError, "unrecognized"):
                    toolchain.install_tools()
                run.assert_not_called()

    def test_artifact_check_works_without_sources_and_rejects_stale_inputs(self):
        key = {"apple": toolchain.APPLE}
        with TemporaryDirectory() as temp:
            root = Path(temp)
            folder = root / framework.FRAMEWORK
            folder.mkdir()
            payload = folder / "test.a"
            payload.write_bytes(b"test")
            receipt = {"inputs": key, "python": toolchain.APPLE["python"], "files": source.files(folder),
                       "symbol_free_objects": {}}
            (root / "libgodot.json").write_text(json.dumps(receipt))
            with patch.object(runtime, "inputs", return_value=key), patch.object(runtime, "prepare") as extract, \
                    patch.object(framework, "validate", return_value={}) as verify:
                runtime.run("verify-artifact", 1, folder)
                extract.assert_not_called()
                verify.assert_called_once_with(None, folder)
            with self.assertRaisesRegex(ValueError, "inputs or framework"):
                runtime.verify_artifact(folder, {"apple": {**toolchain.APPLE, "python": "0.0"}})
            payload.write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "inputs or framework"):
                runtime.verify_artifact(folder, key)


if __name__ == "__main__":
    unittest.main()
