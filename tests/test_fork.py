"""Guard the native fork and the independent upstream controls against mix-ups."""
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import source
import fork_delta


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
                patch.dict(source.LOCK, sha256=source.sha(self.archive), upstream_sha256="0" * 64), \
                patch("subprocess.run") as download:
            with self.assertRaisesRegex(ValueError, "invalid source archive"):
                source.fetch(offline=True)
            download.assert_not_called()

    def test_fork_delta_requires_the_expected_change_and_nothing_else(self):
        path = fork_delta.TIMING
        base = {path: 1, "version.py": 2}
        fixed = {**base, path: 3}
        self.assertEqual(fork_delta.check_delta(base, fixed), 2)
        for other in (base, {**fixed, "version.py": 4}, {**fixed, "extra": 5},
                      {"version.py": 2}, {path: 3}):
            with self.subTest(other=other), self.assertRaisesRegex(ValueError, "fork delta"):
                fork_delta.check_delta(base, other)

    def test_distinct_immutable_sources(self):
        self.assertIn("casa-games/godot/tar.gz/" + source.LOCK["revision"], source.URL)
        self.assertIn("godotengine/godot-builds/releases/download/" + source.VERSION, source.UPSTREAM_URL)
        self.assertNotEqual(source.LOCK["revision"], source.LOCK["upstream_revision"])
        self.assertNotEqual(source.LOCK["sha256"], source.LOCK["upstream_sha256"])
