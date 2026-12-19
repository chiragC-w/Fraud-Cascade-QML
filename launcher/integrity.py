"""Compare frozen files before and after tests without writing into runs."""

import argparse
import codecs
import hashlib
from pathlib import Path

from desk.datasets import digest as file_digest


def snapshot(root: Path, directories: tuple[str, ...]) -> str:
    digest = hashlib.sha256()
    for directory in directories:
        for file in sorted((root / directory).rglob("*")):
            if file.is_file():
                digest.update(file.relative_to(root).as_posix().encode("utf-8") + b"\0")
                digest.update(bytes.fromhex(file_digest(file)))
    return digest.hexdigest()


def tree_digest(root: Path) -> str:
    if not (root / "complete.json").is_file():
        raise ValueError("Missing completed demo")
    return snapshot(root, (".",))


def read_baseline(path: Path) -> str:
    # Windows PowerShell 5 writes UTF-16LE with a BOM when redirecting with >.
    data = path.read_bytes()
    encoding = "utf-16" if data.startswith(codecs.BOM_UTF16_LE) else "utf-8-sig"
    return data.decode(encoding).strip()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--all", action="store_true", help="Include all runs, reports and data"
    )
    parser.add_argument("baseline", nargs="?", type=Path)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    value = (
        snapshot(root, ("runs", "reports", "data"))
        if args.all
        else tree_digest(root / "runs/demo")
    )
    if args.baseline and read_baseline(args.baseline) != value:
        raise SystemExit("Frozen files changed")
    print(value)
