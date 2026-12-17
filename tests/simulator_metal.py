"""Can the pinned iOS simulator SDK compile Godot's Metal backend?

Use a disposable source tree. This never changes package settings or artifacts.
"""
import argparse
import fcntl
from pathlib import Path
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import framework
import source
import toolchain

GUARD = '''    if env["metal"] and env["simulator"]:
        print_warning("iOS Simulator does not support the Metal rendering driver")
        env["metal"] = False
'''
FLAGS = ["simulator=yes", "rendering_device=yes", "metal=yes", "opengl3=no"]
SURFACE = ("platform/ios/display_layer_ios", "platform/ios/libgodot_ios", "platform/ios/display_server_ios",
           "drivers/apple_embedded/display_server_apple_embedded",
           "drivers/apple_embedded/godot_app_delegate_service_apple_embedded")


def probe(tree, jobs):
    detect = tree / "platform/ios/detect.py"
    original = detect.read_text()
    if original.count(GUARD) != 1:
        raise ValueError("Upstream simulator detection changed. Reassess whether this experiment is needed.")
    detect.write_text(original.replace(GUARD, ""))
    metal = sorted(p.relative_to(tree).with_suffix("").as_posix() for p in (tree / "drivers/metal").glob("*.cpp"))
    if "drivers/metal/rendering_device_driver_metal3" not in metal:
        raise ValueError("Reassess Metal driver coverage")
    targets = [f"bin/obj/{name}.ios.template_release.arm64.simulator.o" for name in (*SURFACE, *metal)]
    log = source.BUILD / "simulator-metal.log"
    print(f"Compiling {len(targets)} simulator objects. See {log}", flush=True)
    framework.compile_targets(tree, FLAGS, jobs, log, targets)
    symbols = set()
    for name in targets:
        path = tree / name
        commands = subprocess.check_output(["xcrun", "otool", "-l", path], text=True)
        framework.validate_target(commands, name, "simulator")
        symbols.update(subprocess.check_output(["xcrun", "nm", "-u", path], text=True).splitlines())
    if "_OBJC_CLASS_$_CAMetalLayer" not in symbols or any(re.search(r"^_gl[A-Z]|EAGLContext", s) for s in symbols):
        raise ValueError("Unexpected graphics imports in simulator objects")
    print(f"Verified {len(targets)} Metal-only simulator objects. No engine linked or frame rendered.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-j", type=int, required=True)
    args = parser.parse_args()
    if args.j < 1:
        parser.error("Specify a positive job count")
    source.BUILD.mkdir(exist_ok=True)
    try:
        with (source.BUILD / "build.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            toolchain.identity()
            source.fetch(offline=False)
            toolchain.install_tools()
            with tempfile.TemporaryDirectory(dir=source.BUILD) as scratch:
                probe(source.extract(Path(scratch)), args.j)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f"Simulator Metal probe failed. {error}")
