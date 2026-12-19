"""Authenticated HTTP app from backend.create_app().

load_frozen and score remain legacy offline helpers for compatibility checks.
"""
from __future__ import annotations

import json
import logging
from functools import lru_cache

from src.local_config import load_env

load_env()

import joblib
import numpy as np
import pandas as pd
from fastapi import HTTPException
from src.serve.schemas import Transaction

from src.baselines.train import _score
from src.common import ROOT, config, sha256
from src.data.prepare import SCHEMA, features
from src.hybrid.cascade import probability, safe_cascade_score
from src.hybrid.qsvm import raw_scores

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def load_frozen():
    cfg = config()
    out = ROOT / cfg["paths"]["reports"]
    marker = json.loads((out / "freeze_marker.json").read_text())
    manifest_path = out / "model_manifest.json"
    if sha256(manifest_path) != marker["manifest_sha256"]:
        raise RuntimeError("Manifest is not frozen")
    manifest = json.loads(manifest_path.read_text())
    for path, digest in manifest["artifacts"].items():
        if sha256(ROOT / path) != digest:
            raise RuntimeError(f"Frozen artifact changed: {path}")
    settings = manifest["frozen_thresholds"]
    stage = joblib.load(ROOT / settings["stage1"]["model"])
    cal = joblib.load(ROOT / cfg["paths"]["models"] / "cascade_calibrators.joblib")
    quantum = joblib.load(ROOT / cfg["paths"]["models"] / f"qsvm_seed_{cfg['project']['seed']}.joblib")
    return cfg, settings, stage, cal, quantum


def health():
    return {"status": "ok"}


def score(transaction: Transaction):
    """Legacy offline helper only; HTTP routes are defined in backend.py."""
    try:
        cfg, settings, stage, cal, quantum = load_frozen()
    except (FileNotFoundError, RuntimeError) as exc:
        raise HTTPException(503, str(exc)) from exc
    row = {"Time": transaction.Time, **{f"V{i}": transaction.V[i - 1] for i in range(1, 29)},
           "Amount": transaction.Amount, "Class": 0}
    X = features(pd.DataFrame([row], columns=SCHEMA), cfg["data"]["time_period_seconds"]).to_numpy(dtype=float)
    stage_score = probability(cal["stage"], _score(stage, X))
    band = settings["quantum_cascade"]
    def quantum_fn(mask):
        raw = raw_scores(quantum, X[mask])
        return probability(quantum["calibrator"], raw)
    result, route = safe_cascade_score(stage_score, quantum_fn, cal["quantum_combiner"],
        band["low"], band["high"], timeout=cfg["hybrid"]["timeout_seconds"],
        drift_ok=float(np.max(np.abs(stage["prepare"].transform(X)))) <= cfg["hybrid"]["drift_max_mean_shift"], logger=logger.warning)
    threshold_set = settings["stage1_thresholds"] if "fallback" in route else band["thresholds"]
    threshold = threshold_set[settings["deployment_threshold_strategy"]]
    return {"fraud_probability": float(result[0]), "alert": bool(result[0] >= threshold),
            "route": route, "backend": "ideal" if route == "quantum" else "classical",
            "data_type": json.loads((ROOT / cfg["paths"]["processed"] / "data_metadata.json").read_text())["data_type"]}

# The public service uses authenticated, persistent endpoints.
from src.serve.backend import create_app
app = create_app()
