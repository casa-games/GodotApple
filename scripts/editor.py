"""Share one verified Apple Silicon editor across games and binding generators."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import source
import toolchain

FLAGS = ("platform=macos", "arch=arm64", "target=editor", "vulkan=no", "metal=yes",
         "opengl3=yes", "debug_symbols=no", "accesskit=no", "angle=no")
ROOT = source.BUILD / "editors" / source.LOCK["revision"]
TREE = ROOT / "tree"
EDITOR = TREE / "bin/godot.macos.editor.arm64"
RECEIPT = ROOT / "editor.json"


def version(lock):
    return f"{lock['version'].replace('-', '.')}.custom_build.{lock['revision'][:9]}"


def inputs():
    return {"source": source.LOCK["revision"], "archive": source.LOCK["sha256"],
            "version": version(source.LOCK), "flags": list(FLAGS),
            "tools": source.sha(toolchain.REQUIREMENTS), "apple": toolchain.APPLE}


def selected():
    return Path(os.getenv("GODOT_BIN") or EDITOR).absolute()


def probe(exe):
    actual = subprocess.check_output([exe, "--version"], text=True, timeout=45).strip()
    if actual != version(source.LOCK):
        raise ValueError(f"Wrong editor {actual} at {exe}. Expected {version(source.LOCK)}")


def verify(exe, host=None):
    if not RECEIPT.is_file():
        raise ValueError("No editor receipt. Run make editor.")
    receipt = json.loads(RECEIPT.read_text())
    if receipt.get("inputs") != inputs() or (host is not None and receipt.get("host") != host):
        raise ValueError("Editor build inputs changed. Run make editor.")
    if not exe.is_file() or source.sha(exe) != receipt.get("binary"):
        raise ValueError(f"Editor does not match the verified build at {EDITOR}. Run make editor.")
    probe(exe)


def compile_editor(jobs, host):
    source.fetch_archive(source.ARCHIVE, source.URL, source.LOCK["sha256"], False)
    with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
        clean = source.unpack_fork(source.ARCHIVE, source.LOCK["revision"], Path(tmp))
        if TREE.exists():
            source.compare_sources(clean, TREE)
        else:
            clean.rename(TREE)
    # A consumer can still be using a previously published executable. Relink
    # from SCons' checked object graph and publish a receipt only after success.
    RECEIPT.unlink(missing_ok=True)
    EDITOR.unlink(missing_ok=True)
    log = ROOT / "editor.log"
    env = dict(os.environ, BUILD_NAME="custom_build", GIT_CEILING_DIRECTORIES=str(ROOT))
    for key in ("GODOT_VERSION_STATUS", "SCONSFLAGS", "SCONS_LIB_DIR", "GIT_DIR", "GIT_WORK_TREE"):
        env.pop(key, None)
    print(f"Compiling {version(source.LOCK)}. Log at {log}", flush=True)
    with log.open("w") as output:
        subprocess.run([toolchain.PYTHON, "-IB", "-m", "SCons", f"-j{jobs}", *FLAGS],
                       check=True, cwd=TREE, env=env, stdout=output, stderr=subprocess.STDOUT)
    probe(EDITOR)
    receipt = {"inputs": inputs(), "host": host, "binary": source.sha(EDITOR)}
    tmp = ROOT / "editor.json.new"
    tmp.write_text(json.dumps(receipt, indent=2) + "\n")
    tmp.replace(RECEIPT)


def tools_ready():
    if not toolchain.interpreter_matches(toolchain.PYTHON):
        return False
    result = subprocess.run([toolchain.PYTHON, "-IB", "-c", "import SCons; print(SCons.__version__)"],
                            capture_output=True, text=True)
    return result.returncode == 0 and result.stdout.strip() == toolchain.scons_version()


def setup(jobs):
    ROOT.mkdir(parents=True, exist_ok=True)
    with (ROOT / "editor.lock").open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        host = toolchain.identity()
        try:
            verify(EDITOR, host)
        except (ValueError, OSError, subprocess.SubprocessError):
            if not tools_ready():
                with (source.BUILD / "build.lock").open("a") as native:
                    fcntl.flock(native, fcntl.LOCK_EX)
                    toolchain.install_tools()
            compile_editor(jobs, host)
        else:
            print(f"Editor cache hit for {version(source.LOCK)}")
        verify(selected(), host)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("path", "setup", "verify"))
    parser.add_argument("-j", "--jobs", type=int, default=6)
    args = parser.parse_args()
    if args.jobs < 1:
        parser.error("Set a positive job count")
    if args.action == "setup":
        setup(args.jobs)
    elif args.action == "verify":
        verify(selected())
    print(selected())


if __name__ == "__main__":
    try:
        main()
    except (OSError, KeyError, ValueError, subprocess.SubprocessError) as exc:
        sys.exit(f"Editor {source.VERSION} failed. {exc}")
