"""Check interface availability, ptrcall results and StringName ownership on a locked arm64 Mac host."""
import argparse
import itertools
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
MATRIX = ("adopt", "balanced_copy", "copy_only")
LOOKUPS = (0, 1, 100, 10_000, 20_000, 100_000)
# The C side also checks each exact value and both guard words.
RESULTS = [
    ("Image.get_reference_count", "8"),
    ("RefCounted.reference", "1"),
    ("RefCounted.get_reference_count", "8"),
    ("RefCounted.unreference", "1"),
    ("Image.get_reference_count", "8"),
    ("RefCounted.unreference", "1"),
]


def validate(log, mode, calls):
    lines = log.splitlines()
    if (lines.count("PROBE failures=0") != 1 or lines.count(f"NAMES mode={mode} calls={calls}") != 1
            or re.search(r"ERROR:|WARNING:|CHECK FAILED|ObjectDB instances leaked", log)):
        raise ValueError("probe failed, did not finish or produced unexpected diagnostics")
    slots = re.findall(r"^SLOT method=(\S+) .* changed_bytes=(\d+) guards_ok=1$", log, re.M)
    if slots != RESULTS or log.count("SLOT method=") != len(RESULTS):
        raise ValueError("incorrect ptrcall widths or corrupted adjacent words")

    # One distinct interned name can still represent many unreleased references.
    expected = []
    if calls and mode == "copy_only":
        expected = [f"Orphan StringName: Image (static: 0, total: {calls})",
                    "StringName: 1 unclaimed string names at exit."]
    observed = [line for line in lines if "Orphan StringName:" in line or "unclaimed string names" in line]
    if observed != expected:
        raise ValueError(f"expected {expected}, saw {observed}")


def validate_interface(log, entries, strict):
    # Godot 4.8 registers these two even with DISABLE_DEPRECATED defined.
    retained = {"string_new_with_utf8_chars_and_len", "string_new_with_utf16_chars_and_len"}
    names = [item["name"] for item in entries]
    if not names or len(set(names)) != len(names):
        raise ValueError("empty or duplicated interface inventory")
    deprecated = {item["name"] for item in entries if "deprecated" in item}
    missing = deprecated - retained if strict else set()
    if strict and not {"classdb_construct_object", "classdb_register_extension_class2"} <= missing:
        raise ValueError("missing deprecated construction or registration control")
    expected = [f"INTERFACE {name} {int(name not in missing)}" for name in names]
    observed = [line for line in log.splitlines() if line.startswith("INTERFACE ")]
    if observed != expected:
        raise ValueError(f"resolver mismatch ({len(observed)}/{len(expected)} lookups): {sorted(set(expected) ^ set(observed))}")
    # Each deliberate lookup of an absent symbol emits exactly one diagnostic.
    errors = [line for line in log.splitlines() if re.search(r"ERROR:|WARNING:|CHECK FAILED|ObjectDB instances leaked", line)]
    if sorted(errors) != sorted(f"ERROR: Attempt to get non-existent interface function: '{name}'." for name in missing):
        raise ValueError(f"unexpected resolver diagnostics: {errors}")
    return len(missing)


def run(executable, work, strict=False):
    home = work / "home"
    home.mkdir()
    env = dict(os.environ, HOME=str(home), CFFIXED_USER_HOME=str(home), TMPDIR=str(work))
    env.pop("GODOTAPPLE_ABI_INVENTORY", None)
    lock = json.loads((HERE.parents[1] / "config/godot.json").read_text())
    apple = json.loads((HERE.parents[1] / "config/apple.json").read_text())
    kind = "custom_build" if strict else "official"
    expected = lock["version"].replace("-", ".") + f".{kind}." + lock["upstream_revision"][:9]
    host = subprocess.check_output([executable, "--version"], cwd=work, env=env, text=True, timeout=30).strip()
    if host != expected:
        raise SystemExit(f"Expected Godot editor {expected}, found {host}")
    for option in ("--dump-gdextension-interface", "--dump-gdextension-interface-json"):
        subprocess.run([executable, "--headless", option], cwd=work, env=env, timeout=30, check=True)
    entries = json.loads((work / "gdextension_interface.json").read_text())["interface"]

    project = work / "project"
    shutil.copytree(HERE / "project", project, ignore=shutil.ignore_patterns(".godot", "*.uid"))
    (project / ".godot").mkdir()
    (project / ".godot/extension_list.cfg").write_text("res://slot.gdextension\n")

    def launch(**settings):
        return subprocess.run([executable, "--headless", "--verbose", "--path", project,
                               "--log-file", work / "godot.log", "--quit-after", "2"],
                              cwd=work, env=dict(env, **settings), stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, text=True, timeout=30)

    launches = 0
    for opt in ("-O0", "-O2"):
        subprocess.run(["xcrun", "clang", "-target", f"arm64-apple-macosx{apple['macos']}",
                        "-std=c17", opt, "-Wall", "-Wextra", "-Werror", "-dynamiclib",
                        "-I.", HERE / "slot.c", "-o", project / "slot.dylib"],
                       cwd=work, env=env, check=True)
        if opt == "-O0":
            names = work / "symbols.txt"
            names.write_text("".join(entry["name"] + "\n" for entry in entries))
            proc = launch(GODOTAPPLE_ABI_INVENTORY=str(names))
            try:
                proc.check_returncode()
                removed = validate_interface(proc.stdout, entries, strict)
            except (ValueError, subprocess.CalledProcessError) as error:
                raise SystemExit(f"Interface probe failed ({error})\n{proc.stdout}") from error
            print(f"PASS. {len(entries)} interface lookups on {host}, {removed} expected absences.")
        for mode, calls in itertools.product(MATRIX, LOOKUPS):
            proc = launch(NAME_BEHAVIOR=mode, NAME_CALLS=str(calls))
            try:
                proc.check_returncode()
                validate(proc.stdout, mode, calls)
            except (ValueError, subprocess.CalledProcessError) as error:
                raise SystemExit(f"{opt} {mode} {calls} failed ({error})\n{proc.stdout}") from error
            launches += 1
    print(f"PASS. {launches} independent Godot processes, {launches * len(RESULTS)} return-slot measurements.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("godot", type=Path, help="Path to the macOS Godot editor executable")
    parser.add_argument("--strict", action="store_true", help="Expect a custom editor with deprecated=no")
    args = parser.parse_args()
    if platform.system() != "Darwin" or platform.machine() != "arm64":
        parser.error("Expected Apple silicon macOS")
    if not args.godot.is_file():
        parser.error("Set GODOT_BIN to the path of the Godot editor executable")
    with tempfile.TemporaryDirectory(prefix="godotapple-abi-") as directory:
        run(args.godot.resolve(), Path(directory), args.strict)
