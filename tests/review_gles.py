"""Confirm that the proposed Godot patch is exactly the implementation tested on iOS."""
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fork_delta import TIMING, source


def review(repo):
    def git(*args):
        return subprocess.check_output(["git", "-C", repo, *args], text=True).strip()

    def blob(ref):
        return git("rev-parse", f"{ref}:{TIMING}")

    base = source.LOCK["upstream_revision"]
    native = source.LOCK["revision"]
    target = git("rev-parse", "upstream/master")
    candidate = git("rev-parse", "casa/4.9-gles-timestamps")
    if git("rev-parse", f"{candidate}^") != target:
        raise ValueError("The local master ref has changed. Recheck applicability before review.")
    for parent, patch in [(base, native), (target, candidate)]:
        if git("diff", "--name-only", parent, patch) != TIMING:
            raise ValueError(f"Unexpected changes in {patch}")
        git("diff", "--check", parent, patch)
    if blob(base) != blob(target) or blob(native) != blob(candidate) or blob(native) == blob(base):
        raise ValueError("Source differs from the tested before/after pair. Re-run the native comparison.")
    print(f"Identical GLES source delta for {base} -> {native} and {target} -> {candidate}")
    print("Local refs only. This checks source identity, not a second engine build.")


if __name__ == "__main__":
    review(sys.argv[1])
