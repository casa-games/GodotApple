"""Fetch Godot and verify the embedding adapter and incremental build inputs."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build"
GIT_SOURCE = Path(os.environ.get("GODOT_SOURCE") or ROOT.parent / "godot")
LOCK = json.loads((ROOT / "config/godot.json").read_text())
VERSION = LOCK["version"]
ARCHIVE = BUILD / f"godot-{LOCK['revision']}.tar.gz"
URL = f"https://codeload.github.com/{LOCK['repository']}/tar.gz/{LOCK['revision']}"
UPSTREAM = BUILD / f"godot-{LOCK['upstream_revision']}.tar.gz"
UPSTREAM_URL = f"https://codeload.github.com/godotengine/godot/tar.gz/{LOCK['upstream_revision']}"
PATCHES = [ROOT / "patches" / name for name in ("ios-embedding.patch", "ios-sdk.patch")]
NATIVE = ROOT / "native"
TIMING = "drivers/gles3/storage/utilities.cpp"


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


def local_archive(output, checksum):
    """Recreate unpublished commit archives without fetching or modifying Git refs."""
    match = re.fullmatch(r"godot-([0-9a-f]{40})\.tar\.gz", output.name)
    if not match or not (GIT_SOURCE / ".git").exists():
        return False
    revision = match[1]
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    # A partial clone must not contact a promisor remote on the offline path.
    env.update(GIT_NO_LAZY_FETCH="1", GIT_TERMINAL_PROMPT="0")
    result = subprocess.run(["git", "-C", GIT_SOURCE, "archive", "--format=tar.gz",
                             f"--prefix=godot-{revision}/", f"--output={output.absolute()}", revision],
                            env=env, capture_output=True)
    if result.returncode or sha(output) != checksum:
        output.unlink(missing_ok=True)
        return False
    check_revision(output, revision)
    return True


def fetch_archive(archive, url, checksum, offline):
    if archive.is_symlink():
        raise ValueError(f"Linked source archive: {archive}")
    if archive.is_file() and sha(archive) == checksum:
        return
    archive.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=archive.parent) as scratch:
        part = Path(scratch) / archive.name
        if not archive.exists() and local_archive(part, checksum):
            part.replace(archive)
            print(f"Restored {archive.name} from a checked local Git archive.")
            return
        if offline:
            raise ValueError(f"Missing or invalid source archive: {archive}")
        subprocess.run(["curl", "-fsSL", "--retry", "2", "-o", part, url], check=True)
        if sha(part) != checksum:
            raise ValueError(f"Checksum mismatch for {url}")
        part.replace(archive)


def has_gles_patch(lock):
    """Retirement uses the exact same upstream tarball for both roles."""
    for field in ("revision", "upstream_revision"):
        if not re.fullmatch("[0-9a-f]{40}", lock[field]):
            raise ValueError(f"Expected a full engine commit in {field}")
    for field in ("sha256", "upstream_sha256"):
        if not re.fullmatch("[0-9a-f]{64}", lock[field]):
            raise ValueError(f"Expected a SHA-256 digest in {field}")
    patched = lock["revision"] != lock["upstream_revision"]
    repository = "casa-games/godot" if patched else "godotengine/godot"
    if lock["repository"] != repository or patched != (lock["sha256"] != lock["upstream_sha256"]):
        raise ValueError("Inconsistent native repository, parent or archive checksums")
    return patched


def check_revision(archive, revision):
    with tarfile.open(archive, "r:gz") as bundle:
        if bundle.pax_headers.get("comment") != revision:
            raise ValueError("Unexpected Godot fork revision")


def fetch_upstream(offline):
    """Keep the unmodified parent as the timing regression control."""
    fetch_archive(UPSTREAM, UPSTREAM_URL, LOCK["upstream_sha256"], offline)
    check_revision(UPSTREAM, LOCK["upstream_revision"])


def fetch(offline):
    if has_gles_patch(LOCK):
        fetch_archive(ARCHIVE, URL, LOCK["sha256"], offline)
        check_revision(ARCHIVE, LOCK["revision"])
    # Cache the independent control during setup so test-gles works offline.
    fetch_upstream(offline)


def unpack_fork(archive, revision, stage):
    # GitHub tarballs carry the commit in a global PAX header. Godot reads
    # .git/HEAD in source distributions to embed that hash in the library.
    check_revision(archive, revision)
    subprocess.run(["tar", "-xf", archive, "-C", stage], check=True)
    tree = stage / f"godot-{revision}"
    (tree / ".git").mkdir()
    (tree / ".git/HEAD").write_text(revision + "\n")
    return tree


def check_version(tree, version):
    fields = dict(re.findall(r'^(major|minor|patch|status) = "?([a-z0-9]+)"?$', (tree / "version.py").read_text(), re.M))
    patch = "" if fields["patch"] == "0" else "." + fields["patch"]
    observed = f"{fields['major']}.{fields['minor']}{patch}-{fields['status']}"
    if observed != version:
        raise ValueError(f"Engine source declares {observed}, expected {version}")


def extract(stage):
    tree = unpack_fork(ARCHIVE, LOCK["revision"], stage)
    check_version(tree, VERSION)
    for file in ("LICENSE.txt", "AUTHORS.md", "COPYRIGHT.txt"):
        if sha(tree / file) != sha(ROOT / "notices" / file):
            raise ValueError(f"Update the bundled upstream notice {file}")
    # The staged source has only a HEAD file. Never apply patches to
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
    if not destination.exists() and not offline:
        verify_delta()
    with tempfile.TemporaryDirectory(dir=BUILD) as scratch:
        tree = extract(Path(scratch))
        if destination.exists():
            compare_sources(tree, destination)
        elif offline:
            raise ValueError(f"Missing compiled source directory: {destination}")
        else:
            tree.rename(destination)


def check_timing_change(before, after):
    """Require exactly the reviewed allocation fix while we carry the fork."""
    original = b"\t\tframes[i].timestamp_result_values.resize(max_timestamp_query_elements);"
    initialized = (b"\t\t// Native GLES has no GL_TIMESTAMP query. Keep its unavailable GPU samples at zero.\n"
                   b"\t\tframes[i].timestamp_result_values.resize_initialized(max_timestamp_query_elements);")
    if before.count(original) != 1 or before.replace(original, initialized) != after:
        raise ValueError("Unexpected fork delta in the GLES timestamp implementation")


def contents(archive, revision):
    files = {}
    with tarfile.open(archive, "r:gz", stream=True) as bundle:
        if bundle.pax_headers.get("comment") != revision:
            raise ValueError("Wrong archive revision")
        for item in bundle:
            root, _, name = item.name.partition("/")
            if root != "godot-" + revision or name in files:
                raise ValueError(f"Unexpected archive entry {item.name}")
            if item.isdir():
                continue
            if not item.isfile():
                raise ValueError(f"Expected regular file {item.name}")
            with bundle.extractfile(item) as stream:
                # Keep this one file for checking the hunk, not only its path.
                payload = stream.read() if name == TIMING else hashlib.file_digest(stream, "sha256").digest()
                files[name] = (item.mode & 0o111, payload)
    return files


def check_delta(base, native):
    names = base.keys() | native.keys()
    changed = {name for name in names if base.get(name) != native.get(name)}
    if changed != {TIMING} or TIMING not in base or TIMING not in native:
        raise ValueError(f"Review fork delta, changed paths include {sorted(changed)[:8]}")
    mode, before = base[TIMING]
    check_timing_change(before, native[TIMING][1])
    if mode != native[TIMING][0]:
        raise ValueError("Unexpected fork delta in executable bits")
    return len(names)


def verify_delta():
    if has_gles_patch(LOCK):
        count = check_delta(contents(UPSTREAM, LOCK["upstream_revision"]), contents(ARCHIVE, LOCK["revision"]))
        print(f"Verified {count} files. Only the GLES initialization change differs from upstream.")
    else:
        print("Both roles use the same checked upstream archive. Run test-gles to verify packaged behavior.")
