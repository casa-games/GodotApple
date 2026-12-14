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
    # Capture the compiler and SDK, not the machine's absolute paths.
    return {
        "godot": LOCK,
        "patches": {path.name: sha(path) for path in PATCHES},
        "native": files(NATIVE),
        "notices": {**files(NOTICES), **{name: sha(path) for name, path in PROJECT_NOTICES.items()}},
        "scripts": {path.name: sha(path) for path in (ROOT / "scripts").glob("*.py")},
        "requirements": sha(ROOT / "requirements.txt"),
        **toolchain.identity(),
        "options": {name: framework.COMMON + flags for name, flags in framework.FLAGS.items()},
    }


def source_dir(key):
    encoded = json.dumps(key, sort_keys=True).encode()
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
        receipt_file = stage / RECEIPT.name
        receipt_file.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n")
        replace_dir(candidate, OUTPUT)
        receipt_file.replace(RECEIPT)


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
    receipt = json.loads((folder.parent / RECEIPT.name).read_text())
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
        prepare(tree, offline=False)
        build(tree, key, jobs)
        return
    receipt = verify_artifact(folder, key)
    if action == "verify-artifact":
        tree = None
    else:
        prepare(tree, offline=True)
    if framework.validate(tree, folder) != receipt["symbol_free_objects"]:
        raise ValueError("Unexpected change in symbol-free archive members")
    if action == "package":
        package()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("doctor", "probe-metal", "build", "verify", "verify-artifact", "package"))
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
