"""Single-environment bootstrap shared by both platform scripts and the desktop."""

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from launcher.dependencies import LOCK, portal_lock

from desk.evidence import inspect_run
from src.local_config import ROOT, ensure_credentials, ensure_env, load_env

PYTHON = ROOT / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def validate_python(version):
    current = tuple(version[:2])
    if current < (3, 11):
        raise RuntimeError(
            "Python 3.11+ required. Install Python 3.13 or select it with -Python or PYTHON."
        )
    if current != (3, 13):
        print(
            f"Warning: using Python {current[0]}.{current[1]}. Python 3.13 is recommended for the reference dependencies.",
            file=sys.stderr,
        )


def call(args):
    subprocess.run(
        args,
        cwd=ROOT,
        check=True,
        creationflags=FLAGS,
        stdout=sys.stdout,
        stderr=sys.stderr,
    )


def install(full=True, *, refresh=False):
    if not PYTHON.is_file():
        validate_python(sys.version_info)
        print("Creating .venv with", sys.executable, flush=True)
        call([sys.executable, "-m", "venv", str(PYTHON.parents[1])])
    else:
        version = json.loads(
            subprocess.check_output(
                [
                    PYTHON,
                    "-c",
                    "import sys,json;print(json.dumps(sys.version_info[:2]))",
                ],
                creationflags=FLAGS,
            )
        )
        validate_python(version)
    lock = LOCK.read_text(encoding="utf-8")
    desktop = portal_lock(lock)
    stamp = PYTHON.parents[1] / (".fraud-cascade-qml-full" if full else ".fraud-cascade-qml-desktop")
    signature = (lock if full else desktop).encode()
    if refresh or not stamp.exists() or stamp.read_bytes() != signature:
        print(
            "Installing dependencies in .venv. A first install can take several minutes.",
            flush=True,
        )
        with tempfile.TemporaryDirectory() as directory:
            requirements = LOCK
            if not full:
                requirements = Path(directory) / "portal.txt"
                requirements.write_text(desktop, encoding="utf-8")
            call(
                [
                    PYTHON,
                    "-m",
                    "pip",
                    "install",
                    "--require-hashes",
                    "--disable-pip-version-check",
                    "--quiet",
                    "--no-compile",
                    "-r",
                    requirements,
                ]
            )
        call([PYTHON, "-m", "pip", "check"])
        stamp.write_bytes(signature)
        if full:
            (PYTHON.parents[1] / ".fraud-cascade-qml-desktop").write_bytes(desktop.encode())
    call(
        [
            PYTHON,
            "-c",
            "import django,fastapi,httpx,uvicorn,waitress"
            + (",webview,clr" if os.name == "nt" else ""),
        ]
    )


def ensure_demo(root=ROOT):
    path = root / "runs/demo"
    if not path.exists() and not path.is_symlink():
        print("Building runs/demo using synthetic transactions only.", flush=True)
        call(
            [
                PYTHON,
                "-m",
                "src.run",
                "fresh",
                "--run-id",
                "demo",
                "--synthetic",
                "--smoke",
            ]
        )
    if not (path / "complete.json").is_file() or path.is_symlink():
        raise RuntimeError(
            "runs/demo is incomplete or linked. Preserved it. Inspect its logs and use an isolated checkout for a new demo."
        )
    marker = json.loads((path / "complete.json").read_text())
    if marker.get("profile") != "synthetic-smoke" or "SYNTHETIC" not in inspect_run(
        path
    ):
        raise RuntimeError(
            "runs/demo is not the expected synthetic smoke run. Left it untouched."
        )
    print(
        "Verified runs/demo (synthetic smoke): manifest, artifacts and score evidence.",
        flush=True,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--setup-only", action="store_true")
    args = parser.parse_args()
    # Explicit setup repairs missing packages even when the launcher's stamp is current.
    ensure_env()
    load_env()
    install(refresh=True)
    ensure_credentials(principal=os.environ.get("FRAUD_CASCADE_QML_UI_PRINCIPAL") or "analyst")
    ensure_demo()
    if not args.setup_only:
        call(
            [
                PYTHON,
                "run_desktop.py",
                "start",
                *(["--no-browser"] if args.no_browser else []),
            ]
        )
    command = ".\\.venv\\Scripts\\python.exe" if os.name == "nt" else ".venv/bin/python"
    if args.setup_only:
        print("Setup complete. Start the portal to see its allocated local URL.")
    print(f"Start: {command} run_desktop.py start")
    print(f"Status: {command} run_desktop.py status")
    print(f"Stop: {command} run_desktop.py stop")


if __name__ == "__main__":
    try:
        main()
    except (
        ValueError,
        RuntimeError,
        OSError,
        KeyError,
        subprocess.CalledProcessError,
    ) as exc:
        sys.exit(f"Setup failed: {exc}")
