"""Guard the native fork and the independent upstream controls against mix-ups."""
from contextlib import nullcontext
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import source
import gles_timestamps


class ForkSourceTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.revision = "a" * 40
        self.archive = self.root / "native.tar.gz"

    def make_bundle(self, comment):
        headers = {"comment": comment} if comment else {}
        with tarfile.open(self.archive, "w:gz", pax_headers=headers) as bundle:
            directory = tarfile.TarInfo("godot-" + self.revision)
            directory.type = tarfile.DIRTYPE
            directory.mode = 0o755
            bundle.addfile(directory)

    def test_native_hash_comes_from_checked_archive(self):
        self.make_bundle(self.revision)
        tree = source.unpack_fork(self.archive, self.revision, self.root)
        self.assertEqual((tree / ".git/HEAD").read_text(), self.revision + "\n")

    def test_wrong_or_missing_commit_rejected_before_extraction(self):
        for comment in ("b" * 40, None):
            with self.subTest(comment=comment), patch("subprocess.run") as extract:
                self.make_bundle(comment)
                with self.assertRaisesRegex(ValueError, "fork revision"):
                    source.unpack_fork(self.archive, self.revision, self.root)
                extract.assert_not_called()

    def test_control_cannot_use_native_source_even_when_fork_is_cached(self):
        self.make_bundle(self.revision)
        with patch.object(source, "ARCHIVE", self.archive), patch.object(source, "UPSTREAM", self.archive), \
                patch.dict(source.LOCK, revision=self.revision, repository="casa-games/godot",
                           sha256=source.sha(self.archive), upstream_sha256="0" * 64), \
                patch("subprocess.run") as download:
            with self.assertRaisesRegex(ValueError, "invalid source archive"):
                source.fetch(offline=True)
            download.assert_not_called()

    def test_fork_delta_requires_the_expected_change_and_nothing_else(self):
        path = source.TIMING
        old = b"\t\tframes[i].timestamp_result_values.resize(max_timestamp_query_elements);"
        new = (b"\t\t// Native GLES has no GL_TIMESTAMP query. Keep its unavailable GPU samples at zero.\n"
               b"\t\tframes[i].timestamp_result_values.resize_initialized(max_timestamp_query_elements);")
        base = {path: (0, old), "version.py": 2}
        fixed = {**base, path: (0, new)}
        self.assertEqual(source.check_delta(base, fixed), 2)
        for other in (base, {**fixed, "version.py": 4}, {**fixed, "extra": 5},
                      {"version.py": 2}, {path: 3}, {**fixed, path: (0, new + b" extra")},
                      {**fixed, path: (1, new)}):
            with self.subTest(other=other), self.assertRaisesRegex(ValueError, "fork delta"):
                source.check_delta(base, other)

    def test_distinct_immutable_sources(self):
        self.assertEqual(source.URL, f"https://codeload.github.com/{source.LOCK['repository']}/tar.gz/{source.LOCK['revision']}")
        self.assertEqual(source.UPSTREAM_URL, f"https://codeload.github.com/godotengine/godot/tar.gz/{source.LOCK['upstream_revision']}")
        self.assertEqual(source.has_gles_patch(source.LOCK), source.ARCHIVE != source.UPSTREAM)

    def test_equal_revisions_require_a_single_upstream_archive(self):
        fixed = dict(repository="godotengine/godot", revision="a" * 40, upstream_revision="a" * 40,
                     sha256="c" * 64, upstream_sha256="c" * 64)
        self.assertFalse(source.has_gles_patch(fixed))
        for change in ({"repository": "casa-games/godot"}, {"sha256": "0" * 64},
                       {"revision": "b" * 40}, {"revision": "master"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                source.has_gles_patch({**fixed, **change})

    def test_version_must_match_real_engine_source(self):
        (self.root / "version.py").write_text('major = 4\nminor = 9\npatch = 0\nstatus = "dev"\n')
        source.check_version(self.root, "4.9-dev")
        with self.assertRaisesRegex(ValueError, "source declares"):
            source.check_version(self.root, "4.9-stable")

    def test_retiring_fork_keeps_packaged_gles_requirement(self):
        probe = gles_timestamps
        with patch.object(source, "BUILD", self.root), patch.object(source, "has_gles_patch", return_value=False), \
                patch.object(probe, "build_probes", return_value="27.3"), \
                patch.object(probe, "simulator", return_value=nullcontext("sim")), \
                patch.object(probe, "run", return_value="768 768 0") as run, \
                patch.object(probe, "print", create=True):
            probe.probe()
            run.assert_called_once()
            self.assertEqual(run.call_args.args[-1].name, "packaged")
            for samples in ("768 767 1", "767 767 0", "768 768 768"):
                run.return_value = samples
                with self.subTest(samples=samples), self.assertRaises(ValueError):
                    probe.probe()
