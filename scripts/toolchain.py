"""Pin the tools actually used by the engine build, including the isolated interpreter."""
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys

from source import BUILD, ROOT, sha

APPLE = json.loads((ROOT / "config/apple.json").read_text())
REQUIREMENTS = ROOT / "requirements.txt"
PYTHON = BUILD / "venv/bin/python"
UV = os.environ.get("UV", "uv")
SDKS = ("iphoneos", "iphonesimulator", "macosx")


def output(*args):
    return subprocess.check_output(args, text=True, stderr=subprocess.STDOUT, timeout=45).strip()


def require(tool, observed, expected):
    if observed != expected:
        raise ValueError(f"{tool} {observed!r} must match {expected!r} in the supported toolchain")


def macos_version(value):
    if not re.fullmatch(r"[0-9]+\.[0-9]+(?:\.[0-9]+)?", value):
        raise ValueError(f"Expected a stable macOS version, got {value!r}")
    major, minor, patch = (value.split(".") + ["0"])[:3]
    return int(major), int(minor), int(patch)


def host_version():
    observed = output("sw_vers", "-productVersion")
    minimum = APPLE["macos"]
    if macos_version(observed) < macos_version(minimum):
        raise ValueError(f"macOS {observed} is below the minimum {minimum}")
    return observed


def check_declarations():
    manifest = (ROOT / "Package.swift").read_text()
    if (f'// swift-tools-version: {APPLE["swift"]}\n' not in manifest or
            f'platforms: [.iOS("{APPLE["ios"]}")]' not in manifest):
        raise ValueError("Match the Swift tools and iOS version in Package.swift to config/apple.json")
    patch = (ROOT / "patches/ios-sdk.patch").read_text()
    for target in ("ios-simulator", "iphoneos"):
        for flag in ("ASFLAGS", "CCFLAGS"):
            expected = f'{flag}=["-m{target}-version-min={APPLE["ios"]}"]'
            if not any(line.startswith("+") and expected in line for line in patch.splitlines()):
                raise ValueError(f"Missing {expected} in ios-sdk.patch")
    for suffix in ("", "-simulator"):
        if f'+        target_suffix = "ios{APPLE["ios"]}{suffix}"' not in patch:
            raise ValueError(f'Missing Swift ios{APPLE["ios"]}{suffix} target in ios-sdk.patch')


def scons_version():
    match = re.fullmatch(r"scons==([0-9.]+) \\", REQUIREMENTS.read_text().splitlines()[0])
    if not match:
        raise ValueError("Pin SCons with a version and wheel hash in requirements.txt")
    return match[1]


def identity():
    check_declarations()
    require("Python", platform.python_version(), APPLE["python"])
    host = host_version()
    xcode = output("xcodebuild", "-version")
    require("Xcode", xcode.splitlines()[0], "Xcode " + APPLE["xcode"])
    swift = output("xcrun", "swiftc", "--version").splitlines()[0]
    if f"Apple Swift version {APPLE['swift']} " not in swift:
        raise ValueError(f"Expected Apple Swift {APPLE['swift']}, got {swift}")
    uv = shutil.which(UV)
    if not uv:
        raise ValueError(f"Cannot find uv at {UV}")
    require("uv", output(uv, "--version").split()[1], APPLE["uv"])
    sdk = {}
    for name in SDKS:
        require(name, output("xcrun", "--sdk", name, "--show-sdk-version"),
                APPLE["macos_sdk"] if name == "macosx" else APPLE["ios"])
        sdk[name] = output("xcrun", "--sdk", name, "--show-sdk-build-version")
    return {
        "apple": APPLE,
        "os_version": host,
        "os_build": output("sw_vers", "-buildVersion"),
        "xcode": xcode,
        "sdk": sdk,
        "swift": swift,
        "clang": output("xcrun", "clang", "--version").splitlines()[0],
        "python_sha256": sha(Path(sys.executable)),
        "uv_sha256": sha(Path(uv)),
        "scons": scons_version(),
    }


def interpreter_matches(python):
    if not python.is_file():
        return False
    try:
        version = output(python, "-IB", "-c", "import platform; print(platform.python_version())")
        return version == APPLE["python"] and python.samefile(sys.executable)
    except (OSError, subprocess.SubprocessError):
        return False


def install_tools():
    venv = PYTHON.parent.parent
    if venv.is_symlink() or (venv.exists() and not (venv / "pyvenv.cfg").is_file()):
        raise ValueError(f"Refusing to replace a linked or unrecognized environment: {venv}")
    if not interpreter_matches(PYTHON):
        subprocess.run([UV, "venv", "--clear", "--no-config", "--no-project", "--no-python-downloads",
                        "--python", sys.executable, venv], check=True)
    if not interpreter_matches(PYTHON):
        raise ValueError("The SCons interpreter does not match the selected Python")
    subprocess.run([UV, "pip", "sync", "--no-config", "--no-python-downloads", "--python", PYTHON,
                    "--strict", "--only-binary", ":all:", "--require-hashes", REQUIREMENTS], check=True)
    require("SCons", output(PYTHON, "-IB", "-c", "import SCons; print(SCons.__version__)"), scons_version())
