"""Recreate a pinned Git archive in a disposable checkout, including offline."""
import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import source


class LocalArchiveTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        repo = self.root / "godot"
        repo.mkdir()
        self.enterContext(patch.object(source, "GIT_SOURCE", repo))
        self.enterContext(patch.object(source, "print", create=True))
        git = ["git", "-C", repo, "-c", "user.email=test@example.invalid", "-c", "user.name=Test",
               "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null"]
        subprocess.run([*git, "init", "-q"], check=True)
        (repo / "example").write_text("pinned")
        subprocess.run([*git, "add", "example"], check=True)
        subprocess.run([*git, "commit", "-qm", "fixture"], check=True)
        self.rev = subprocess.check_output([*git, "rev-parse", "HEAD"], text=True).strip()
        self.out = self.root / "build" / f"godot-{self.rev}.tar.gz"
        self.bytes = subprocess.check_output([*git, "archive", "--format=tar.gz", f"--prefix=godot-{self.rev}/", self.rev])
        (repo / "example").write_text("edited working copy")

    def test_missing_archive_recovered_offline_from_commit(self):
        source.fetch_archive(self.out, "unused", hashlib.sha256(self.bytes).hexdigest(), offline=True)
        self.assertEqual(self.out.read_bytes(), self.bytes)
        source.check_revision(self.out, self.rev)

    def test_wrong_compressed_bytes_never_accepted_offline(self):
        with self.assertRaisesRegex(ValueError, "invalid source archive"):
            source.fetch_archive(self.out, "unused", "0" * 64, offline=True)
        self.assertFalse(self.out.exists())

    def test_online_mismatch_falls_back_to_matching_codeload_bytes(self):
        remote = self.bytes + b"\0"
        real_run = subprocess.run
        commands = []

        def dispatch(command, **kwargs):
            commands.append(command[0])
            if command[0] == "git":
                self.assertEqual(kwargs["env"]["GIT_NO_LAZY_FETCH"], "1")
                return real_run(command, **kwargs)
            self.assertEqual(command[0], "curl")
            Path(command[command.index("-o") + 1]).write_bytes(remote)

        with patch.object(subprocess, "run", side_effect=dispatch):
            source.fetch_archive(self.out, "unused", hashlib.sha256(remote).hexdigest(), offline=False)
        self.assertEqual(commands, ["git", "curl"])
        self.assertEqual(self.out.read_bytes(), remote)
