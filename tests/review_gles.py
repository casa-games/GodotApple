"""Confirm that the proposed Godot patch is exactly the implementation tested on iOS."""
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fork_delta import TIMING, source


def review(repo):
    def git(*args):
        return subprocess.check_output(["git", "-C", repo, *args], text=True).strip()

    base = source.LOCK["upstream_revision"]
    native = source.LOCK["revision"]
    target = git("rev-parse", "upstream/master")
    if target != base:
        raise ValueError("The local master ref has changed. Recheck applicability before review.")
    if not source.has_gles_patch(source.LOCK):
        print(f"Native engine already tracks upstream {base} without a fork change.")
        return
    if git("rev-parse", f"{native}^") != base or git("diff", "--name-only", base, native) != TIMING:
        raise ValueError(f"Unexpected parent or changed files in {native}")
    git("diff", "--check", base, native)
    before, after = (subprocess.check_output(["git", "-C", repo, "show", f"{ref}:{TIMING}"])
                     for ref in (base, native))
    source.check_timing_change(before, after)
    print(f"Verified local GLES source delta for {base} -> {native}.")


if __name__ == "__main__":
    review(sys.argv[1])
