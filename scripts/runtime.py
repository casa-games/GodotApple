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
from source import BUILD, LOCK, NATIVE, PATCH, ROOT, VERSION, files, prepare, sha

OUTPUT = BUILD / framework.FRAMEWORK
RECEIPT = BUILD / "libgodot.json"
NOTICES = ROOT / "notices"


def inputs():
    # Capture the compiler and SDK, not the machine's absolute paths.
    return {
        "godot": LOCK,
        "patch": sha(PATCH),
        "native": files(NATIVE),
        "notices": {**files(NOTICES), "NOTICE": sha(ROOT / "NOTICE")},
        "scripts": {path.name: sha(path) for path in (ROOT / "scripts").glob("*.py")},
        "requirements": sha(ROOT / "requirements.txt"),
        "xcode": subprocess.check_output(["xcodebuild", "-version"], text=True).strip(),
        "sdk": {name: subprocess.check_output(["xcrun", "--sdk", name, "--show-sdk-build-version"],
                                               text=True).strip() for name in ("iphoneos", "iphonesimulator")},
        "options": {name: framework.COMMON + flags for name, flags in framework.FLAGS.items()},
    }


def source_dir(key):
    encoded = json.dumps(key, sort_keys=True).encode()
    return BUILD / f"godot-{VERSION}-{hashlib.sha256(encoded).hexdigest()[:16]}"


def install_tools():
    python = BUILD / "venv/bin/python"
    if not python.is_file():
        subprocess.run(["uv", "venv", "--no-config", "--no-project", "--no-python-downloads",
                        "--python", sys.executable, python.parent.parent], check=True)
    subprocess.run(["uv", "pip", "sync", "--no-config", "--no-python-downloads", "--python", python,
                    "--strict", "--only-binary", ":all:", "--require-hashes", ROOT / "requirements.txt"],
                   check=True)
    return subprocess.check_output([python, "-IB", "-c", "import platform; print(platform.python_version())"],
                                   text=True).strip()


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
    python = install_tools()
    framework.build(tree, jobs)
    with tempfile.TemporaryDirectory(dir=BUILD) as scratch:
        stage = Path(scratch)
        framework.assemble(tree, stage)
        candidate = stage / framework.FRAMEWORK
        shutil.copytree(NOTICES, candidate / "Notices")
        shutil.copyfile(ROOT / "NOTICE", candidate / "Notices/NOTICE")
        empty = framework.validate(tree, candidate)
        receipt = {"inputs": key, "python": python, "files": files(candidate), "symbol_free_objects": empty}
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


def run(action, jobs):
    key = inputs()
    tree = source_dir(key)
    if action == "build":
        prepare(tree, offline=False)
        build(tree, key, jobs)
        return
    receipt = json.loads(RECEIPT.read_text())
    if key != receipt["inputs"] or files(OUTPUT) != receipt["files"]:
        raise ValueError("Build inputs or framework changed. Run make build.")
    prepare(tree, offline=True)
    if framework.validate(tree, OUTPUT) != receipt["symbol_free_objects"]:
        raise ValueError("Unexpected change in symbol-free archive members")
    if action == "package":
        package()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("build", "verify", "package"))
    parser.add_argument("-j", type=int, default=os.cpu_count() or 4)
    args = parser.parse_args()
    if args.j < 1:
        parser.error("Specify a positive number of build jobs.")
    if sys.platform != "darwin" or platform.machine() != "arm64":
        parser.error("Use an Apple Silicon Mac with Xcode installed.")
    try:
        BUILD.mkdir(exist_ok=True)
        with (BUILD / "build.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            run(args.action, args.j)
    except BlockingIOError:
        sys.exit("A GodotApple build is already running.")
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError, plistlib.InvalidFileException) as error:
        sys.exit(f"GodotApple: {error}")
