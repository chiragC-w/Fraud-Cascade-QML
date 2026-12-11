"""Development-only measured row, qubit, and Nyström scaling curves."""
from __future__ import annotations

import argparse
import json
import time

import numpy as np
from sklearn.metrics import average_precision_score
from sklearn.svm import LinearSVC, SVC

from src.common import ROOT, config, require_unfrozen, write_json
from src.data.prepare import development_data
from src.quantum.feature_maps import states
from src.reduce.transform import make_reducer


def _sample(y, n, seed):
    rng = np.random.default_rng(seed)
    pos, neg = np.flatnonzero(y == 1), np.flatnonzero(y == 0)
    return np.sort(np.r_[pos, rng.choice(neg, min(len(neg), max(0, n - len(pos))), replace=False)])


def _measure(X, y, Xv, yv, rows, method, k, gamma, C, seed, cfg):
    began = time.perf_counter()
    reducer = make_reducer(method, k, gamma, seed).fit(X[rows], y[rows])
    train_states = states(reducer.transform(X[rows]), cfg["quantum"]["reps"])
    K = np.abs(train_states.conj() @ train_states.T) ** 2
    svc = SVC(kernel="precomputed", C=C, class_weight="balanced", random_state=seed).fit(K, y[rows])
    fit_seconds = time.perf_counter() - began
    began = time.perf_counter()
    val_states = states(reducer.transform(Xv), cfg["quantum"]["reps"])
    Kval = np.abs(val_states.conj() @ train_states.T) ** 2
    score = svc.decision_function(Kval)
    score_seconds = time.perf_counter() - began
    return {"rows": len(rows), "qubits": k, "seed": seed, "fit_seconds": fit_seconds,
            "score_seconds": score_seconds, "validation_average_precision": float(average_precision_score(yv, score)),
            "kernel_memory_bytes": int(K.nbytes), "backend": "ideal"}


def _nystrom(X, y, Xv, yv, rows, method, k, gamma, C, landmarks, seed, cfg):
    rng = np.random.default_rng(seed)
    began = time.perf_counter()
    reducer = make_reducer(method, k, gamma, seed).fit(X[rows], y[rows])
    train_states = states(reducer.transform(X[rows]), cfg["quantum"]["reps"])
    landmark_rows = rng.choice(len(rows), min(landmarks, len(rows)), replace=False)
    landmark_states = train_states[landmark_rows]
    W = np.abs(landmark_states.conj() @ landmark_states.T) ** 2
    eig, vectors = np.linalg.eigh(W)
    inverse_root = (vectors * (1 / np.sqrt(np.clip(eig, cfg["quantum"]["kernel_tolerance"], None)))) @ vectors.T
    train_features = (np.abs(train_states.conj() @ landmark_states.T) ** 2) @ inverse_root
    model = LinearSVC(C=C, class_weight="balanced", random_state=seed).fit(train_features, y[rows])
    fit_seconds = time.perf_counter() - began
    began = time.perf_counter()
    val_states = states(reducer.transform(Xv), cfg["quantum"]["reps"])
    val_features = (np.abs(val_states.conj() @ landmark_states.T) ** 2) @ inverse_root
    score = model.decision_function(val_features)
    return {"landmarks": len(landmark_rows), "rows": len(rows), "qubits": k,
            "fit_seconds": fit_seconds, "score_seconds": time.perf_counter() - began,
            "validation_average_precision": float(average_precision_score(yv, score)), "backend": "ideal"}


def run():
    require_unfrozen()
    cfg = config()
    data = development_data()
    X, y, Xv, yv = data["X_train"], data["y_train"], data["X_validation"], data["y_validation"]
    selection = json.loads((ROOT / cfg["paths"]["reports"] / "quantum_selection.json").read_text())
    method, gamma, C = selection["method"], selection["gamma"], selection["C"]
    seed = cfg["project"]["seed"]
    k_default = cfg["reduce"]["default_k"]
    rows_curve = []
    for n in cfg["quantum"]["scaling_rows"]:
        for draw in range(cfg["baselines"]["undersample_draws"]):
            rows_curve.append(_measure(X, y, Xv, yv, _sample(y, n, seed + draw), method, k_default, gamma, C, seed + draw, cfg))
    rows = _sample(y, cfg["quantum"]["scaling_rows"][2], seed)
    qubits_curve = [_measure(X, y, Xv, yv, rows, method, k, gamma, C, seed, cfg) for k in cfg["quantum"]["scaling_qubits"]]
    largest = _sample(y, cfg["quantum"]["scaling_rows"][-1], seed)
    nystrom = [_nystrom(X, y, Xv, yv, largest, method, k_default, gamma, C, n, seed, cfg) for n in cfg["quantum"]["nystrom_landmarks"]]
    payload = {"data_type": cfg["project"]["synthetic_label"], "backend": "ideal",
               "row_curve": rows_curve, "qubit_curve": qubits_curve, "nystrom": nystrom,
               "validation_only": True}
    write_json(ROOT / cfg["paths"]["reports"] / "scaling.json", payload)
    return payload


if __name__ == "__main__":
    argparse.ArgumentParser().parse_args()
    print(run()["data_type"])
