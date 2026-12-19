"""Recover the exact Apple Silicon uv used for this runtime, without changing Homebrew."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
VERSION = "0.14.0"
# Homebrew/homebrew-core@23966588b49968f2bf5af3bcc42adc2ccb1986bf, arm64_golden_gate
BOTTLE = "55e609da6436e7a1624f5cd6e058f61df738efbe58765368c3892f6b0c23a187"
BINARY = "d8165c77681f6a2ec20207cb40aa9caffbc6e6cb4f87b8852fb27f68ed93d9ec"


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
