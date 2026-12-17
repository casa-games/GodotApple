"""Compare the two checked source archives before applying Apple-specific patches."""
import hashlib
from pathlib import Path
import sys
import tarfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import source

TIMING = "drivers/gles3/storage/utilities.cpp"


def contents(archive, prefix, upstream=False):
    files = {}
    with tarfile.open(archive, "r|*") as bundle:
        for item in bundle:
            root, _, name = item.name.partition("/")
            if root != prefix or name in files:
                raise ValueError(f"Unexpected archive entry {item.name}")
            if item.isdir():
                continue
            if not item.isfile():
                raise ValueError(f"Expected regular file {item.name}")
            with bundle.extractfile(item) as stream:
                if upstream and name == ".git/HEAD":
                    if stream.read().decode().strip() != source.LOCK["upstream_revision"]:
                        raise ValueError("Wrong upstream revision")
                else:
                    files[name] = (item.mode & 0o111, hashlib.file_digest(stream, "sha256").digest())
    return files


def check_delta(base, native):
    names = base.keys() | native.keys()
    changed = {name for name in names if base.get(name) != native.get(name)}
    if changed != {TIMING} or TIMING not in base or TIMING not in native:
        raise ValueError(f"Review fork delta, changed paths include {sorted(changed)[:8]}")
    return len(names)


if __name__ == "__main__":
    source.fetch(offline=True)
    count = check_delta(contents(source.UPSTREAM, f"godot-{source.VERSION}", upstream=True),
                        contents(source.ARCHIVE, f"godot-{source.LOCK['revision']}"))
    print(f"Verified {count} source files. Only {TIMING} differs from official Godot.")
