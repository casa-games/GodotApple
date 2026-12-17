"""Own a disposable iOS simulator for native runtime checks."""
from contextlib import contextmanager
import subprocess
import uuid


def run(*args):
    return subprocess.check_output(["xcrun", *args], text=True, timeout=120).strip()


@contextmanager
def simulator(name, ios):
    device = str(uuid.UUID(run("simctl", "create", "GodotApple " + name,
                               "com.apple.CoreSimulator.SimDeviceType.iPhone-15-Pro-Max",
                               "com.apple.CoreSimulator.SimRuntime.iOS-" + ios.replace(".", "-"))))
    try:
        run("simctl", "boot", device)
        yield device
    finally:
        try:
            run("simctl", "shutdown", device)
        finally:
            run("simctl", "delete", device)
