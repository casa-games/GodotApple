"""Build an isolated macOS editor with deprecated APIs disabled for binding tests."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
import source
import toolchain

WORK = source.BUILD / "strict"
TREE = WORK / f"godot-{source.VERSION}"
EDITOR = TREE / "bin/godot.macos.editor.arm64"
RECEIPT = WORK / "editor.json"
FLAGS = ["platform=macos", "arch=arm64", "target=editor", "deprecated=no", "optimize=none",
         "accesskit=no", "angle=no", "vulkan=no", "metal=yes"]


def prepare(offline):
    source.fetch_upstream(offline)
    with tempfile.TemporaryDirectory(dir=WORK) as scratch:
        subprocess.run(["tar", "-xf", source.UPSTREAM, "-C", scratch], check=True)
        clean = Path(scratch) / TREE.name
        if (clean / ".git/HEAD").read_text().strip() != source.LOCK["upstream_revision"]:
            raise ValueError("Unexpected Godot source revision")
        # The archive has HEAD but no commit history. Reuse the timestamp fix
        # alone so that this host does not contain the iOS embedding changes.
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        subprocess.run(["git", "apply", "--include=methods.py", "--whitespace=error", source.PATCHES[0]],
                       cwd=clean, env={**env, "GIT_CEILING_DIRECTORIES": scratch}, check=True)
        if TREE.exists():
            source.compare_sources(clean, TREE)
        elif offline:
            raise ValueError("Missing strict editor sources. Run make strict-editor.")
        else:
            clean.rename(TREE)


def compile_editor(jobs, inputs):
    # SCons can reuse objects across an SDK update at the same path. Guard
    # interrupted builds too, before a successful editor receipt exists.
    stamp = TREE / ".scons-strict-inputs"
    if stamp.exists() and json.loads(stamp.read_text()) != inputs:
        raise ValueError(f"Strict editor inputs changed. Move {WORK} aside before rebuilding.")
    log = WORK / "editor.log"
    toolchain.install_tools()
    stamp.write_text(json.dumps(inputs, sort_keys=True) + "\n")
    print(f"Compiling Godot {source.VERSION} with deprecated=no. Log at {log}", flush=True)
    with log.open("w") as output:
        proc = subprocess.run([toolchain.PYTHON, "-IB", "-m", "SCons", *FLAGS, f"-j{jobs}"],
                              cwd=TREE, stdout=output, stderr=subprocess.STDOUT)
    if diagnostic := re.search(r"^.*(?:warning|error|fatal):.*$", log.read_text(), re.I | re.M):
        (TREE / ".scons-rejected").touch()
        raise ValueError(f"{diagnostic[0]} in {log}")
    proc.check_returncode()


def run(offline, jobs):
    # The strict editor never builds the fork or any iOS-specific files.
    editor = dict(version=source.VERSION, revision=source.LOCK["upstream_revision"],
                  sha256=source.LOCK["upstream_sha256"])
    key = {"godot": editor, "options": FLAGS, "tools": toolchain.identity(),
           "requirements": source.sha(toolchain.REQUIREMENTS)}
    WORK.mkdir(exist_ok=True)
    if (TREE / ".scons-rejected").exists():
        raise ValueError(f"Inspect {WORK / 'editor.log'} and move {WORK} aside before retrying.")
    prepare(offline)
    if not offline:
        compile_editor(jobs, key)
    receipt = {"inputs": key, "sha256": source.sha(EDITOR)}
    if offline and json.loads(RECEIPT.read_text()) != receipt:
        raise ValueError("Strict editor or build inputs changed. Run make strict-editor.")
    subprocess.run([sys.executable, "-IB", HERE / "abi/run.py", "--strict", EDITOR], check=True)
    if not offline:
        RECEIPT.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n")
    print(f"Verified strict headless editor at {EDITOR}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("strict-editor", "verify-strict", "strict-path"))
    parser.add_argument("-j", type=int, required=True)
    args = parser.parse_args()
    if args.action == "strict-path":
        print(EDITOR)
        sys.exit(0)
    if args.j < 1:
        parser.error("Specify a positive number of build jobs.")
    if sys.platform != "darwin" or os.uname().machine != "arm64":
        parser.error("Use an Apple silicon Mac with Xcode installed.")
    try:
        source.BUILD.mkdir(exist_ok=True)
        with (source.BUILD / "build.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            run(args.action == "verify-strict", args.j)
    except BlockingIOError:
        sys.exit("A GodotApple build is already running.")
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f"Strict editor: {error}")
