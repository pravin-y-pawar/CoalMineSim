"""
Check that the default benchmark is byte-identical to the published one.

  python generate_benchmark.py --out data/check
  python experiments/check_reproducible.py data/check

Compares the MD5 of every CSV file with the reference values below
(line endings are normalised, so Windows and Linux give the same result).
Exit code 0 = identical, 1 = different.
"""

import hashlib
import sys
from pathlib import Path

REFERENCE = {
    "clean.csv": "ce680a8912f9bb01089942639d2153c4",
    "episodes.csv": "ea490a90c9962bff26836e30d585f556",
    "fault_events.csv": "16af4e7d59d2254ed59e93eb4b10de34",
    "faults.csv": "060eb3a08002dad983a9f10fa99a61be",
    "labels.csv": "1e12647cfdf4ccce08ed987a4e86b913",
    "noisy.csv": "810e37c2c3ebf07b3f0f8f194652be00",
}


def md5(path: Path) -> str:
    return hashlib.md5(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def main() -> int:
    folder = Path(sys.argv[1] if len(sys.argv) > 1 else "data/benchmark/v2")
    bad = 0
    for name, ref in REFERENCE.items():
        got = md5(folder / name)
        ok = got == ref
        bad += not ok
        print(f"{'PASS' if ok else 'FAIL'}  {name}  {got}")
    print("benchmark identical to the reference" if not bad else f"{bad} file(s) differ")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
