"""Build, audit, and package a pinned GodotApple XCFramework."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import plistlib
import platform
import shutil
import subprocess
import sys
import tempfile
import zipfile

import framework
import source
import toolchain
from source import BUILD, LOCK, NATIVE, PATCHES, ROOT, VERSION, files, prepare, sha

OUTPUT = BUILD / framework.FRAMEWORK
RECEIPT = BUILD / "libgodot.json"
NOTICES = ROOT / "notices"
PROJECT_NOTICES = {"NOTICE": ROOT / "NOTICE", "GodotApple.txt": ROOT / "LICENSE"}


def stage_notices(destination):
    shutil.copytree(NOTICES, destination)
    for filename, source in PROJECT_NOTICES.items():
        shutil.copyfile(source, destination / filename)


def inputs():
    source.has_gles_patch(LOCK)
    for name, opened in (("godot", LOCK), ("apple", toolchain.APPLE)):
        if json.loads((ROOT / f"config/{name}.json").read_text()) != opened:
            raise ValueError(f"Configuration changed during build: {name}")
    # Capture the compiler and SDK, not the machine's absolute paths.
    return {
        "godot": LOCK,
        "patches": {path.name: sha(path) for path in PATCHES},
        "native": files(NATIVE),
        "notices": {**files(NOTICES), **{name: sha(path) for name, path in PROJECT_NOTICES.items()}},
        "scripts": {name: sha(ROOT / "scripts" / name)
                    for name in ("framework.py", "runtime.py", "source.py", "toolchain.py")},
        "requirements": sha(ROOT / "requirements.txt"),
        **toolchain.identity(),
        "options": {name: framework.COMMON + flags for name, flags in framework.FLAGS.items()},
    }


def source_dir(key):
    # Keep SCons work when only packaging or orchestration changes. A full
    # source comparison still runs before reusing any incremental tree.
    compile_key = {k: v for k, v in key.items() if k not in ("notices", "scripts")}
    encoded = json.dumps(compile_key, sort_keys=True).encode()
    return BUILD / f"godot-{VERSION}-{hashlib.sha256(encoded).hexdigest()[:16]}"


def replace_dir(candidate, target):
    """Retain the previous usable output if the final rename fails."""
    previous = candidate.parent / "previous"
    if target.exists():
        target.rename(previous)
    try:
        candidate.rename(target)
    except OSError:
        if previous.exists():
            previous.rename(target)
        raise


def cache_dir(key):
    digest = hashlib.sha256(json.dumps(key, sort_keys=True).encode()).hexdigest()
    return BUILD / "frameworks" / key["godot"]["revision"] / digest


def publish(stage):
    """Switch the two public paths together or restore both on failure."""
    if OUTPUT.is_symlink() or RECEIPT.is_symlink():
        raise ValueError("Refusing to replace a linked framework or receipt")
    old = stage / "previous"
    if OUTPUT.exists():
        OUTPUT.rename(old)
    try:
        (stage / framework.FRAMEWORK).rename(OUTPUT)
        try:
            (stage / RECEIPT.name).replace(RECEIPT)
        except OSError:
            OUTPUT.rename(stage / framework.FRAMEWORK)
            raise
    except OSError:
        if old.exists():
            old.rename(OUTPUT)
        raise


def activate(cache, key):
    # Copy, never hard-link. An edit to the public staging path must not
    # change the cached payload for a later checkout of the same revision.
    with tempfile.TemporaryDirectory(dir=BUILD) as scratch:
        stage = Path(scratch)
        staged = stage / framework.FRAMEWORK
        if sys.platform == "darwin":
            # Prefer an independent copy-on-write clone on APFS.
            subprocess.run(["/bin/cp", "-cR", cache / framework.FRAMEWORK, staged], check=True)
        else:
            shutil.copytree(cache / framework.FRAMEWORK, staged, symlinks=True)
        shutil.copyfile(cache / RECEIPT.name, stage / RECEIPT.name)
        verify_artifact(staged, key)
        publish(stage)


def reuse(key):
    """Trust only the receipt of a previously validated local assembly."""
    cache = cache_dir(key)
    stamp = cache / "receipt.sha256"
    receipt = cache / RECEIPT.name
    try:
        if (cache.is_symlink() or stamp.is_symlink() or receipt.is_symlink() or
                stamp.read_text().strip() != sha(receipt)):
            return False
        if RECEIPT.is_file() and not RECEIPT.is_symlink() and RECEIPT.read_bytes() == receipt.read_bytes():
            try:
                verify_artifact(OUTPUT, key)
            except (ValueError, FileNotFoundError):
                pass  # A damaged staging copy can be recovered from the cache.
            else:
                print(f"Verified staged framework {cache.name[:12]}. Skipping compilation.")
                return True
        verify_artifact(cache / framework.FRAMEWORK, key)
    except (FileNotFoundError, ValueError, KeyError, TypeError, NotADirectoryError):
        return False
    activate(cache, key)
    print(f"Restored verified framework {cache.name[:12]}. Skipping compilation.")
    return True


def build(tree, key, jobs):
    toolchain.install_tools()
    framework.build(tree, jobs)
    with tempfile.TemporaryDirectory(dir=BUILD) as scratch:
        stage = Path(scratch)
        framework.assemble(tree, stage)
        candidate = stage / framework.FRAMEWORK
        stage_notices(candidate / "Notices")
        empty = framework.validate(tree, candidate)
        receipt = {"inputs": key, "python": key["apple"]["python"], "files": files(candidate),
                   "symbol_free_objects": empty}
        if inputs() != key:
            raise ValueError("Engine inputs changed during compilation. Retry make build.")
        entry = stage / "entry"
        entry.mkdir()
        candidate.rename(entry / framework.FRAMEWORK)
        receipt_file = entry / RECEIPT.name
        receipt_file.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n")
        (entry / "receipt.sha256").write_text(sha(receipt_file) + "\n")
        cache = cache_dir(key)
        cache.parent.mkdir(parents=True, exist_ok=True)
        replace_dir(entry, cache)
        activate(cache, key)


def package():
    """Produce repeatable SwiftPM ZIPs for identical framework bytes."""
    with tempfile.TemporaryDirectory(dir=BUILD) as scratch:
        stage = Path(scratch) / "release"
        stage.mkdir()
        archive = stage / "libgodot-ios.xcframework.zip"
        checksum = write_zip(OUTPUT, archive)
        shutil.copyfile(RECEIPT, stage / RECEIPT.name)
        (stage / "SHA256SUMS").write_text(f"{checksum}  {archive.name}\n{sha(RECEIPT)}  {RECEIPT.name}\n")
        replace_dir(stage, BUILD / "dist")
        print(f"{checksum}  build/dist/{archive.name}")


def write_zip(folder, archive):
    with zipfile.ZipFile(archive, "w") as dest:
        for path in sorted(folder.rglob("*")):
            if path.is_file():
                info = zipfile.ZipInfo(path.relative_to(folder.parent).as_posix())
                info.external_attr = 0o100644 << 16
                info.compress_type = zipfile.ZIP_DEFLATED
                with path.open("rb") as src, dest.open(info, "w") as target:
                    shutil.copyfileobj(src, target)
    return sha(archive)


def verify_artifact(folder, expected):
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError(f"Expected a regular XCFramework directory at {folder}")
    manifest = folder.parent / RECEIPT.name
    if manifest.is_symlink():
        raise ValueError("Unexpected linked framework receipt")
    receipt = json.loads(manifest.read_text())
    if (receipt["inputs"] != expected or receipt["python"] != expected["apple"]["python"]
            or files(folder) != receipt["files"]):
        raise ValueError("Build inputs or framework changed. Run make build.")
    return receipt


def run(action, jobs, folder=OUTPUT):
    if action == "doctor":
        print(json.dumps(toolchain.identity(), indent=2))
        return
    key = inputs()
    if action == "probe-metal":
        tree = source_dir({**key, "probe": "metal-only"})
        prepare(tree, offline=False)
        toolchain.install_tools()
        framework.probe_metal(tree, jobs)
        return
    tree = source_dir(key)
    if action == "build":
        if reuse(key):
            return
        prepare(tree, offline=False)
        build(tree, key, jobs)
        return
    if action == "rebuild":
        # A release verification can explicitly bypass both levels of reuse.
        with tempfile.TemporaryDirectory(dir=BUILD) as scratch:
            fresh = Path(scratch) / tree.name
            prepare(fresh, offline=False)
            build(fresh, key, jobs)
            replace_dir(fresh, tree)
        return
    receipt = verify_artifact(folder, key)
    if action == "verify-artifact":
        tree = None
    else:
        prepare(tree, offline=True)
    if framework.validate(tree, folder) != receipt["symbol_free_objects"]:
        raise ValueError("Unexpected change in symbol-free archive members")
    if action == "package":
        source.verify_delta()
        package()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("doctor", "probe-metal", "build", "rebuild", "verify", "verify-artifact", "package"))
    parser.add_argument("-j", type=int, default=os.cpu_count() or 4)
    parser.add_argument("--framework", type=Path, help="XCFramework for verify-artifact")
    args = parser.parse_args()
    if args.framework and args.action != "verify-artifact":
        parser.error("--framework requires verify-artifact")
    if args.j < 1:
        parser.error("Specify a positive number of build jobs.")
    if sys.platform != "darwin" or platform.machine() != "arm64":
        parser.error("Use an Apple Silicon Mac with Xcode installed.")
    try:
        BUILD.mkdir(exist_ok=True)
        with (BUILD / "build.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            run(args.action, args.j, args.framework or OUTPUT)
    except BlockingIOError:
        sys.exit("A GodotApple build is already running.")
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError, plistlib.InvalidFileException) as error:
        sys.exit(f"GodotApple: {error}")
