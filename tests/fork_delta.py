"""Compare both commit archives before applying the Apple adapter."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import source

TIMING = source.TIMING


if __name__ == "__main__":
    source.fetch(offline=True)
    source.verify_delta()
