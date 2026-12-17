"""Ask one disposable simulator which Metal features it actually implements."""
from pathlib import Path
import subprocess
import sys
import tempfile
import uuid

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
import toolchain


def run(*args):
    return subprocess.check_output(["xcrun", *args], text=True, timeout=120).strip()


def probe():
    toolchain.identity()
    ios = toolchain.APPLE["ios"]
    sdk = run("--sdk", "iphonesimulator", "--show-sdk-path")
    with tempfile.TemporaryDirectory() as folder:
        binary = Path(folder) / "capabilities"
        run("--sdk", "iphonesimulator", "swiftc", "-warnings-as-errors", "-sdk", sdk,
            "-target", f"arm64-apple-ios{ios}-simulator", HERE / "simulator_gpu.swift", "-o", binary)
        device = str(uuid.UUID(run("simctl", "create", "GodotApple Metal capabilities",
                                   "com.apple.CoreSimulator.SimDeviceType.iPhone-15-Pro-Max",
                                   "com.apple.CoreSimulator.SimRuntime.iOS-" + ios.replace(".", "-"))))
        try:
            run("simctl", "boot", device)
            print(run("simctl", "spawn", device, binary))
        finally:
            try:
                run("simctl", "shutdown", device)
            finally:
                run("simctl", "delete", device)


if __name__ == "__main__":
    try:
        probe()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f"Could not measure simulator GPU capabilities. {error}")
