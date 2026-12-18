import hashlib
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import restore_uv
import review_gles


class ReviewToolsTests(unittest.TestCase):
    def test_restore_checks_binary_even_when_cached(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / "config").mkdir()
        (root / "config/apple.json").write_text('{"uv":"0.13.16"}')
        binary = root / "build/tools/uv-0.13.16"
        binary.parent.mkdir(parents=True)
        binary.write_bytes(b"verified")
        with patch.object(restore_uv, "ROOT", root), patch.object(
            restore_uv, "BINARY", hashlib.sha256(b"verified").hexdigest()
        ), patch.object(restore_uv.subprocess, "run") as download:
            self.assertEqual(restore_uv.restore(), binary)
            binary.write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "Digest mismatch"):
                restore_uv.restore()
            download.assert_not_called()

    def test_review_rejects_base_drift_and_extra_changes(self):
        for answers, error in [
            (["base", "candidate", "old"], "master"),
            (["base", "candidate", "base", "file.cpp"], "Unexpected"),
            (["base", "candidate", "base", review_gles.TIMING, "", review_gles.TIMING, "",
              "old", "different"], "Source differs"),
        ]:
            with self.subTest(error=error), patch.object(
                review_gles.subprocess, "check_output", side_effect=answers
            ), self.assertRaisesRegex(ValueError, error):
                review_gles.review("local")
