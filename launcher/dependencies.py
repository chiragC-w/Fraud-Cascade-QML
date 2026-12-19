"""Select the desktop subset or list every version for an offline lock parse."""

import argparse
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from collections import defaultdict
from itertools import zip_longest

LOCK = Path(__file__).resolve().parents[1] / "requirements.txt"
DIVIDER = "# Full environment"


def portal_lock(text):
    portal, separator, full = text.partition(DIVIDER)
    if not separator or not portal.strip() or not full.strip():
        raise ValueError("Missing dependency profile")
    return portal


def audit_pins(text):
    # Include every marker branch and check Linux CPU builds under the
    # corresponding public torch release in the advisory database.
    pins = set()
    for line in text.replace(chr(92) + "\n", " ").splitlines():
        if (
            not line
            or line.startswith("#")
            or line == "--find-links https://download.pytorch.org/whl/cpu/torch/"
        ):
            continue
        requirement, *hashes = line.split("--hash=")
        if not hashes or not all(
            re.fullmatch(r"sha256:[a-f0-9]{64}", h.strip()) for h in hashes
        ):
            raise ValueError(f"Missing or invalid hash for {requirement}")
        name, version = re.fullmatch(
            r"([A-Za-z0-9_.-]+)==[=]?([A-Za-z0-9.+_-]+)",
            requirement.split(";")[0].strip(),
        ).groups()
        if name == "torch":
            version = version.removesuffix("+cpu")
        pins.add(f"{name}=={version}")
    return sorted(pins)


def audit(text):
    # pip-audit rejects duplicate names, including disjoint marker branches.
    versions = defaultdict(list)
    for pin in audit_pins(text):
        versions[pin.split("==")[0]].append(pin)
    if not versions:
        raise ValueError("Empty dependency lock")
    failed = False
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "pins.txt"
        for batch in zip_longest(*versions.values()):
            path.write_text("\n".join(filter(None, batch)), encoding="utf-8")
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "pip_audit",
                    "--strict",
                    "--disable-pip",
                    "--no-deps",
                    "--progress-spinner",
                    "off",
                    "-r",
                    str(path),
                ],
                check=False,
            )
            failed |= result.returncode != 0
    return int(failed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("profile", choices=("portal", "audit"))
    profile = parser.parse_args().profile
    lock = LOCK.read_text(encoding="utf-8")
    if profile == "portal":
        print(portal_lock(lock))
    else:
        raise SystemExit(audit(lock))
