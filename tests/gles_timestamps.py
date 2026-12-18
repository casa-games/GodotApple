"""Check GLES GPU time on a dirty heap, with upstream as a negative control."""
import fcntl
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "scripts")]
import framework
import runtime
import source
from simulator import run, simulator


def build_probes(folder):
    key = runtime.inputs()
    runtime.verify_artifact(runtime.OUTPUT, key)
    tree = runtime.source_dir(key)
    source.prepare(tree, offline=True)
    library = runtime.OUTPUT / "ios-arm64-simulator" / framework.LIBRARY
    ios = key["apple"]["ios"]
    sdk = run("--sdk", "iphonesimulator", "--show-sdk-path")
    compiler = ["--sdk", "iphonesimulator", "clang++", "-isysroot", sdk,
                "-target", f"arm64-apple-ios{ios}-simulator", "-std=c++17", "-O2", "-Werror",
                "-fobjc-arc", "-fno-exceptions", "-fvisibility=hidden", "-Wl,-dead_strip",
                "-DAPPLE_EMBEDDED_ENABLED", "-DIOS_ENABLED", "-DUNIX_ENABLED", "-DGLES3_ENABLED",
                "-DGLES_SILENCE_DEPRECATION", "-Wno-ambiguous-macro",
                "-I", tree / "platform/ios", "-I", tree,
                "-I", Path(sdk) / "System/Library/Frameworks/OpenGLES.framework/Headers",
                "-framework", "Foundation", "-framework", "UIKit", "-framework", "OpenGLES",
                HERE / "gles_timestamps.mm"]
    # Supply the original translation unit ahead of the archive so the linker
    # uses the upstream constructor for the control. The actual check links
    # only the packaged implementation. Keep both builds out of the source cache.
    if source.has_gles_patch(source.LOCK):
        original = folder / "utilities.cpp"
        name = f"godot-{source.LOCK['upstream_revision']}/drivers/gles3/storage/utilities.cpp"
        original.write_bytes(subprocess.check_output(["tar", "-xOf", source.UPSTREAM, name]))
        run(*compiler, "-I", tree / "drivers/gles3/storage", original, library, "-o", folder / "control")
    run(*compiler, library, "-o", folder / "packaged")
    return ios


def probe():
    with tempfile.TemporaryDirectory() as scratch:
        folder = Path(scratch)
        with (source.BUILD / "build.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            ios = build_probes(folder)
        with simulator("GLES timestamps", ios) as device:
            programs = ("control", "packaged") if source.has_gles_patch(source.LOCK) else ("packaged",)
            for name in programs:
                result = run("simctl", "spawn", device, folder / name)
                validate_samples(name, result)


def validate_samples(name, result):
    count, zero, dirty = map(int, result.split())
    print(f"{name}: {count} GPU slots, {zero} zero, {dirty} with allocator pattern")
    if count != 768:
        raise ValueError("Expected all three frames of 256 timestamp slots")
    if name == "control" and (dirty != count or zero):
        raise ValueError("Failed to reproduce stale timestamps. Reassess the patch and control.")
    if name == "packaged" and (zero != count or dirty):
        raise ValueError("Native GLES returned unavailable GPU timestamps as measurements")


if __name__ == "__main__":
    try:
        probe()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f"GLES timestamp check failed. {error}")
