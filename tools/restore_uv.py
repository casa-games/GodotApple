"""Recover the exact Apple Silicon uv used for this runtime, without changing Homebrew."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
VERSION = "0.13.16"
# Homebrew/homebrew-core@6f997c573dfca43df2a693885faa48e3ca250b9f, arm64_golden_gate
BOTTLE = "1f0e4282364e406ae58e39fc5a2c2810e08931c4536542fe24d317d2dbe9f546"
BINARY = "e3e7adf82841fa23bfd6ac667a41def94e889798c13bc6f3f443fb272366bf41"


def verify(path, expected):
    with path.open("rb") as file:
        if hashlib.file_digest(file, "sha256").hexdigest() != expected:
            raise ValueError(f"Digest mismatch for {path.name}")


def restore():
    if json.loads((ROOT / "config/apple.json").read_text())["uv"] != VERSION:
        raise ValueError("Review the uv bottle against config/apple.json before restoring.")
    target = ROOT / "build/tools" / f"uv-{VERSION}"
    target.parent.mkdir(exist_ok=True, parents=True)
    if target.exists():
        verify(target, BINARY)
        return target
    with tempfile.TemporaryDirectory(dir=target.parent) as directory:
        archive = Path(directory) / "uv.tar.gz"
        # Public anonymous Homebrew bottle request. No user credentials are used.
        subprocess.run(["curl", "-q", "-fsSL", "--proto", "=https", "--max-time", "120",
                        "-H", "Authorization: Bearer QQ==",
                        f"https://ghcr.io/v2/homebrew/core/uv/blobs/sha256:{BOTTLE}",
                        "-o", archive], check=True)
        verify(archive, BOTTLE)
        candidate = Path(directory) / "uv"
        with tarfile.open(archive) as bottle:
            member = bottle.getmember(f"uv/{VERSION}/bin/uv")
            if not member.isfile():
                raise ValueError("Expected a regular executable")
            with bottle.extractfile(member) as source:
                candidate.write_bytes(source.read())
        verify(candidate, BINARY)
        candidate.chmod(0o755)
        os.replace(candidate, target)
    return target


if __name__ == "__main__":
    print(restore())
