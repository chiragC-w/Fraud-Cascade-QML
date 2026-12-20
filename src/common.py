"""Config, determinism, hashing and provenance for every artifact."""
from __future__ import annotations

import hashlib
import importlib.metadata
import json
import os
import random
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import yaml

SOURCE_ROOT = Path(__file__).resolve().parents[1]
ROOT = Path(os.environ.get("FRAUD_CASCADE_QML_RUN_ROOT", SOURCE_ROOT)).resolve()
CONFIG = ROOT / "configs" / "experiment.yaml"
PACKAGES = ("numpy", "pandas", "scikit-learn", "imbalanced-learn", "xgboost", "torch", "qiskit", "qiskit-aer", "qiskit-machine-learning", "matplotlib", "seaborn", "fastapi", "uvicorn", "pydantic", "PyYAML", "streamlit", "pytest")


def config():
    return yaml.safe_load(CONFIG.read_text(encoding="utf-8"))


def require_unfrozen():
    """Training/preparation must never overwrite an evaluated experiment."""
    reports = ROOT / config()["paths"]["reports"]
    if any((reports / name).exists() for name in ("freeze_marker.json", "evaluation_started.json", "results.json")):
        raise RuntimeError("Frozen experiment: use an isolated new experiment directory before preparing or training")


def set_all_seeds(seed: int):
    random.seed(seed)
    np.random.seed(seed)
    try:
        import torch
        torch.manual_seed(seed)
        if torch.cuda.is_available():
            torch.cuda.manual_seed_all(seed)
    except ImportError:
        pass
    try:
        from qiskit.utils import algorithm_globals
        algorithm_globals.random_seed = seed
    except ImportError:
        pass
    return seed


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def git_hash() -> str | None:
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=SOURCE_ROOT, stderr=subprocess.DEVNULL, text=True).strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return None


def provenance() -> dict:
    versions = {}
    for name in PACKAGES:
        try:
            versions[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            versions[name] = None
    return {"created_utc": datetime.now(timezone.utc).isoformat(), "git_commit": git_hash(), "config_sha256": sha256(CONFIG), "python": __import__("sys").version, "packages": versions}


def write_json(path: Path, payload: dict):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    record = {**payload, "provenance": provenance()}
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(record, indent=2, sort_keys=True, default=_json_default), encoding="utf-8")
    temp.replace(path)


def _json_default(value):
    if isinstance(value, (np.integer, np.floating)):
        return value.item()
    if isinstance(value, np.ndarray):
        return value.tolist()
    raise TypeError(f"Cannot serialize {type(value)}")
