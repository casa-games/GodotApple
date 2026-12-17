"""Keep a failed strict build or an alternate binary out of the binding checks."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import strict_editor as editor


class StrictEditorTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.multiple(editor, WORK=root, TREE=root, EDITOR=root / "godot",
                                         RECEIPT=root / "receipt.json"))
        self.enterContext(patch.object(editor.toolchain, "identity", return_value={"sdk": "test"}))
        self.enterContext(patch.object(editor, "prepare"))
        self.enterContext(patch.object(editor, "print", create=True))

    def test_offline_check_rejects_a_changed_binary_before_launch(self):
        with patch.object(editor, "compile_editor"), patch("subprocess.run") as launch:
            editor.EDITOR.write_bytes(b"custom")
            editor.run(offline=False, jobs=1)
            self.assertIn("--strict", launch.call_args.args[0])
        with patch("subprocess.run") as launch, patch.object(editor, "compile_editor") as build:
            editor.EDITOR.write_bytes(b"replacement")
            with self.assertRaisesRegex(ValueError, "editor or build inputs changed"):
                editor.run(offline=True, jobs=1)
            build.assert_not_called()
            launch.assert_not_called()

    def test_changed_inputs_block_incremental_build(self):
        (editor.TREE / ".scons-strict-inputs").write_text(json.dumps({"sdk": "old"}))
        with self.assertRaisesRegex(ValueError, "inputs changed"):
            editor.compile_editor(1, {"sdk": "new"})

    def test_build_diagnostic_prevents_certifying_cached_output(self):
        def warned(command, **kwargs):
            self.assertIn("deprecated=no", command)
            kwargs["stdout"].write("warning: bad input\n")

        with patch.object(editor.toolchain, "install_tools"), patch("subprocess.run", side_effect=warned):
            with self.assertRaisesRegex(ValueError, "bad input"):
                editor.run(offline=False, jobs=1)
        for offline in (True, False):
            with self.assertRaisesRegex(ValueError, "move .* aside"):
                editor.run(offline=offline, jobs=1)
