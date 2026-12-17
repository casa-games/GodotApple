"""Fetch Godot and verify the embedding adapter and incremental build inputs."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build"
LOCK = json.loads((ROOT / "config/godot.json").read_text())
VERSION = LOCK["version"]
ARCHIVE = BUILD / f"godot-{VERSION}.tar.xz"
URL = f"https://github.com/godotengine/godot-builds/releases/download/{VERSION}/{ARCHIVE.name}"
PATCHES = [ROOT / "patches" / name for name in ("ios-embedding.patch", "ios-sdk.patch", "gles-timestamps.patch")]
NATIVE = ROOT / "native"


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def files(root):
    """Include paths in the digest map so renames and additions invalidate it."""
    result = {}
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise ValueError(f"Unexpected symlink: {path}")
        if path.is_file():
            result[path.relative_to(root).as_posix()] = sha(path)
    return result


def fetch(offline):
    if ARCHIVE.is_file() and sha(ARCHIVE) == LOCK["sha256"]:
        return
    if offline:
        raise ValueError(f"Missing or invalid source archive: {ARCHIVE}")
    with tempfile.TemporaryDirectory(dir=BUILD) as scratch:
        part = Path(scratch) / ARCHIVE.name
        subprocess.run(["curl", "-fsSL", "--retry", "2", "-o", part, URL], check=True)
        if sha(part) != LOCK["sha256"]:
            raise ValueError(f"Checksum mismatch for {URL}")
        part.replace(ARCHIVE)


def extract(stage):
    subprocess.run(["tar", "-xf", ARCHIVE, "-C", stage], check=True)
    tree = stage / f"godot-{VERSION}"
    if (tree / ".git/HEAD").read_text().strip() != LOCK["revision"]:
        raise ValueError("Unexpected Godot source revision")
    for file in ("LICENSE.txt", "AUTHORS.md", "COPYRIGHT.txt"):
        if sha(tree / file) != sha(ROOT / "notices" / file):
            raise ValueError(f"Update the bundled upstream notice {file}")
    # The release archive contains only a HEAD file. Never apply patches to
    # the outer Git repository, even if invoked from a Git hook.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    subprocess.run(["git", "apply", "--whitespace=error", *PATCHES], cwd=tree,
                   env={**env, "GIT_CEILING_DIRECTORIES": str(stage)}, check=True)
    for name in files(NATIVE):
        # Reject a future release that already implements the same file.
        with (tree / name).open("xb") as output:
            output.write((NATIVE / name).read_bytes())
    return tree


def compare_sources(clean, cached):
    """Reject missing or edited source and unexpected files, except SCons outputs."""
    if not cached.is_dir() or cached.is_symlink():
        raise ValueError(f"Missing or linked source directory {cached}")
    expected = {path.relative_to(clean) for path in clean.rglob("*") if path.is_file()}
    for path in cached.rglob("*"):
        name = path.relative_to(cached)
        if path.is_symlink():
            raise ValueError(f"Linked file in source cache {path}")
        if not path.is_file():
            continue
        if name in expected:
            if path.read_bytes() != (clean / name).read_bytes():
                raise ValueError(f"Changed file in source cache {path}")
            expected.remove(name)
        elif name.parts[0] == "bin" or name.match("*.gen.h") or name.match("*.gen.cpp"):
            continue
        elif path.suffix != ".pyc" and not name.match(".scons*"):
            raise ValueError(f"Unexpected file in source cache {path}")
    if expected:
        raise ValueError(f"Missing file in source cache {cached / min(expected)}")


def prepare(destination, offline):
    fetch(offline)
    with tempfile.TemporaryDirectory(dir=BUILD) as scratch:
        tree = extract(Path(scratch))
        if destination.exists():
            compare_sources(tree, destination)
        elif offline:
            raise ValueError(f"Missing compiled source directory: {destination}")
        else:
            tree.rename(destination)
