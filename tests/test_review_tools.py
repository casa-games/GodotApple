import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import restore_uv
import review_gles


class ReviewToolsTests(unittest.TestCase):
    def test_bottle_matches_configured_release(self):
        config = json.loads((restore_uv.ROOT / "config/apple.json").read_text())
        self.assertEqual(config["uv"], restore_uv.VERSION)

    def test_restore_checks_binary_even_when_cached(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / "config").mkdir()
        (root / "config/apple.json").write_text(json.dumps({"uv": restore_uv.VERSION}))
        binary = root / f"build/tools/uv-{restore_uv.VERSION}"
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
        base = review_gles.source.LOCK["upstream_revision"]
        for answers, error in [
            (["other"], "master"),
            ([base, "other"], "Unexpected"),
            ([base, base, "file.cpp"], "Unexpected"),
            ([base, base, review_gles.TIMING, "", b"old", b"different"], "fork delta"),
        ]:
            with self.subTest(error=error), patch.object(
                review_gles.subprocess, "check_output", side_effect=answers
            ), patch.object(review_gles.source, "has_gles_patch", return_value=True), self.assertRaisesRegex(ValueError, error):
                review_gles.review("local")

    def test_review_has_no_candidate_branch_dependency_after_retirement(self):
        with patch.object(review_gles.source, "has_gles_patch", return_value=False), patch.object(
            review_gles.subprocess, "check_output", return_value=review_gles.source.LOCK["upstream_revision"]
        ) as commands:
            review_gles.review("local")
        commands.assert_called_once()
