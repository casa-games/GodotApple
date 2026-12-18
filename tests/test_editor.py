import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import editor


class EditorTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.binary = self.root / "editor with spaces"
        self.receipt = self.root / "editor.json"
        self.enterContext(patch.object(editor, "RECEIPT", self.receipt))
        self.enterContext(patch.object(editor, "ROOT", self.root))
        self.enterContext(patch.object(editor, "EDITOR", self.binary))
        self.enterContext(patch.dict(editor.os.environ, GODOT_BIN=""))
        self.host = {"sdk": "mock"}
        self.record(editor.version(editor.source.LOCK))

    def record(self, version):
        self.binary.write_text(f"#!/bin/sh\necho '{version}'\n")
        self.binary.chmod(0o755)
        self.receipt.write_text(json.dumps({"inputs": editor.inputs(), "host": self.host,
                                            "binary": editor.source.sha(self.binary)}))

    def test_does_not_compile_a_verified_hit(self):
        with patch.object(editor.toolchain, "identity", return_value=self.host), \
                patch.object(editor, "compile_editor") as compile_editor:
            editor.setup(2)
            compile_editor.assert_not_called()

    def test_rejects_mismatch_even_if_binary_prints_the_right_version(self):
        self.binary.write_bytes(self.binary.read_bytes() + b"# modified")
        with self.assertRaisesRegex(ValueError, "verified build"):
            editor.verify(self.binary)

    def test_rejects_stale_receipt_and_mismatched_version(self):
        with self.assertRaisesRegex(ValueError, "inputs"):
            editor.verify(self.binary, {"sdk": "other"})
        with patch.object(editor, "FLAGS", ("other",)), self.assertRaisesRegex(ValueError, "inputs"):
            editor.verify(self.binary)
        self.record("4.8.stable.official.6b1d9928d")
        with self.assertRaisesRegex(ValueError, "Wrong editor"):
            editor.verify(self.binary)

    def test_override_and_missing_receipt(self):
        copy = self.root / "alternate"
        copy.write_bytes(self.binary.read_bytes())
        copy.chmod(0o755)
        with patch.dict(editor.os.environ, GODOT_BIN=str(copy)):
            editor.verify(editor.selected())
        self.receipt.unlink()
        with self.assertRaisesRegex(ValueError, "No editor"):
            editor.verify(self.binary)
