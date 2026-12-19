"""Read-only prerequisite inspection. Does not load pickles or run experiments."""

import subprocess
import sys

from desk.datasets import ULB_SHA, digest
from desk.evidence import inspect_run


def diagnose(root, python, state):
    print("Python", sys.version.split()[0], "· desktop packages ready", python)
    if python.exists():
        result = subprocess.run(
            [python, "-c", "import fastapi,uvicorn,qiskit,sklearn,torch,xgboost"],
            capture_output=True,
            timeout=90,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        print(
            "Inference dependencies ready"
            if not result.returncode
            else "Repair .venv with requirements.txt: "
            + result.stderr.decode(errors="replace")[-300:]
        )
    else:
        print(
            "Optional inference unavailable. Install requirements.txt in .venv for frozen scoring."
        )
    path = root / "data/raw/creditcard.csv"
    print(
        "ULB CSV verified"
        if path.is_file() and digest(path) == ULB_SHA
        else "Missing or mismatched ULB data. Supply the registered data/raw/creditcard.csv."
    )
    complete = list((root / "runs").rglob("complete.json"))
    if not complete:
        print("No completed frozen runs. Demo and manual checks available.")
    for marker in complete:
        run = marker.parent
        print(run.relative_to(root / "runs").as_posix(), end=" · ")
        try:
            print(inspect_run(run), "· SHA-256 verified")
        except (ValueError, KeyError, OSError, TypeError) as exc:
            print("Unavailable. Restore trusted run files.", exc)
    print(
        "Local credentials come from setup or environment overrides. Staff IDs are self-declared."
    )
    print(state or "Stopped")
