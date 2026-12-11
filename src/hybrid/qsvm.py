"""Fold-safe QSVM selection, ideal-state quadratic scoring, and validation calibration."""
from __future__ import annotations

import argparse
from itertools import product
import json
import time

import joblib
import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score
from sklearn.model_selection import StratifiedKFold
from sklearn.svm import SVC

from src.baselines.train import sample_fit_rows
from src.checkpoints import cached
from src.common import ROOT, config, set_all_seeds, write_json, require_unfrozen
from src.data.prepare import development_data
from src.quantum.feature_maps import kernel, states
from src.reduce.transform import make_reducer


def quadratic_matrix(svc, training_states):
    support = training_states[svc.support_]
    weights = svc.dual_coef_.ravel()
    return np.einsum("s,si,sj->ij", weights, support, support.conj(), optimize=True)


def quadratic_scores(X_reduced, model, chunk_rows=256):
    M = model["M"]
    scores = []
    for start in range(0, len(X_reduced), chunk_rows):
        psi = states(X_reduced[start:start + chunk_rows], model["reps"], model["map_name"])
        scores.append((np.einsum("bi,ij,bj->b", psi.conj(), M, psi, optimize=True).real + model["intercept"]))
    return np.concatenate(scores) if scores else np.array([])


def fit_qsvm(X, y, method, k, gamma, C, seed):
    cfg = config()
    rows = sample_fit_rows(y, seed, cfg["baselines"]["undersample_ratio"])
    reducer = make_reducer(method, k, gamma, seed).fit(X[rows], y[rows])
    Z = reducer.transform(X[rows])
    start = time.perf_counter()
    psi = states(Z, cfg["quantum"]["reps"], cfg["quantum"]["primary_map"])
    K = np.abs(psi.conj() @ psi.T) ** 2
    svc = SVC(kernel="precomputed", C=C, class_weight="balanced", random_state=seed).fit(K, y[rows])
    M = quadratic_matrix(svc, psi)
    elapsed = time.perf_counter() - start
    return {"reducer": reducer, "svc": svc, "M": M, "intercept": float(svc.intercept_[0]),
            "train_states": psi, "training_rows": rows, "train_kernel_seconds": elapsed,
            "reps": cfg["quantum"]["reps"], "map_name": cfg["quantum"]["primary_map"], "backend": "ideal"}


def raw_scores(model, X):
    return quadratic_scores(model["reducer"].transform(X), model, config()["quantum"]["chunk_rows"])


def verify_shortcut(model, X):
    Z = model["reducer"].transform(X)
    direct = model["svc"].decision_function(np.abs(states(Z, model["reps"], model["map_name"]).conj() @ model["train_states"].T) ** 2)
    fast = quadratic_scores(Z, model)
    return float(np.max(np.abs(direct - fast)))


def chunked_kernel_scores(svc, train_states, Z, cfg):
    """Same fidelity-kernel decisions, bounded by chunk_rows instead of fold size."""
    values = []
    chunk = cfg["quantum"]["chunk_rows"]
    for start in range(0, len(Z), chunk):
        held = states(Z[start:start+chunk], cfg["quantum"]["reps"], cfg["quantum"]["primary_map"])
        K = np.abs(held.conj() @ train_states.T) ** 2
        values.append(svc.decision_function(K))
    return np.concatenate(values)


def run():
    require_unfrozen()
    cfg = config()
    set_all_seeds(cfg["project"]["seed"])
    data = development_data()
    X, y = data["X_train"], data["y_train"]
    Xv, yv = data["X_validation"], data["y_validation"]
    folds = list(StratifiedKFold(cfg["data"]["cv_folds"], shuffle=True,
                                 random_state=cfg["project"]["seed"]).split(X, y))
    trials = []
    best = None
    combinations = list(product(cfg["reduce"]["methods"], cfg["reduce"]["k_values"],
                                cfg["quantum"]["gamma_values"], cfg["quantum"]["C_values"]))
    rng = np.random.default_rng(cfg["project"]["seed"])
    chosen = [combinations[i] for i in rng.choice(len(combinations), size=cfg["quantum"]["trials"], replace=False)]
    grouped = {}
    for method, k, gamma, C in chosen:
        grouped.setdefault((method, k, gamma), []).append(C)
    for (method, k, gamma), selected_C in grouped.items():
                began = time.perf_counter()
                fold_scores = {C: [] for C in selected_C}
                for fold_id, (fit_rows, held_rows) in enumerate(folds):
                    def compute_fold():
                        rows = sample_fit_rows(y[fit_rows], cfg["project"]["seed"], cfg["baselines"]["undersample_ratio"])
                        fit_X, fit_y = X[fit_rows][rows], y[fit_rows][rows]
                        reducer = make_reducer(method, k, gamma, cfg["project"]["seed"]).fit(fit_X, fit_y)
                        Z_train, Z_hold = reducer.transform(fit_X), reducer.transform(X[held_rows])
                        train_states = states(Z_train, cfg["quantum"]["reps"], cfg["quantum"]["primary_map"])
                        K_train = np.abs(train_states.conj() @ train_states.T) ** 2
                        values = {}
                        for C in selected_C:
                            svc = SVC(kernel="precomputed", C=C, class_weight="balanced", random_state=cfg["project"]["seed"]).fit(K_train, fit_y)
                            decision = chunked_kernel_scores(svc, train_states, Z_hold, cfg)
                            values[C] = float(average_precision_score(y[held_rows], decision))
                        return values
                    values = cached(f"qsvm/{method}/{k}/{gamma}/{selected_C}/fold-{fold_id}", compute_fold)
                    for C in selected_C:
                        fold_scores[C].append(values[C])
                for C, scores in fold_scores.items():
                    item = {"method": method, "k": k, "gamma": gamma, "C": C,
                            "fold_average_precision": scores, "mean_average_precision": float(np.mean(scores)),
                            "seconds": time.perf_counter() - began, "backend": "ideal"}
                    trials.append(item)
                    print(f"QSVM: trial {len(trials)}/{cfg['quantum']['trials']} complete", flush=True)
                    if best is None or item["mean_average_precision"] > best["mean_average_precision"]:
                        best = item
    out = ROOT / cfg["paths"]["reports"]
    write_json(out / "quantum_trials.json", {"data_type": json.loads((ROOT / cfg["paths"]["processed"] / "data_metadata.json").read_text())["data_type"],
                                                     "trials": trials, "selected": best, "trial_budget": cfg["quantum"]["trials"], "backend": "ideal"})
    write_json(out / "quantum_selection.json", {**{key: best[key] for key in ("method", "k", "gamma", "C", "mean_average_precision")}, "backend": "ideal"})
    models = ROOT / cfg["paths"]["models"]
    models.mkdir(exist_ok=True)
    seed_results = []
    for seed in cfg["project"]["seeds"]:
        model = cached(f"qsvm/final-seed-{seed}", lambda: fit_qsvm(X, y, best["method"], best["k"], best["gamma"], best["C"], seed))
        score = raw_scores(model, Xv)
        calibrator = LogisticRegression(random_state=seed).fit(score.reshape(-1, 1), yv)
        model["calibrator"] = calibrator
        path = models / f"qsvm_seed_{seed}.joblib"
        joblib.dump(model, path)
        np.save(out / f"validation_qsvm_seed_{seed}.npy", calibrator.predict_proba(score.reshape(-1, 1))[:, 1])
        seed_results.append({"seed": seed, "validation_average_precision": float(average_precision_score(yv, score)),
                             "shortcut_max_abs_error": verify_shortcut(model, Xv[:min(100, len(Xv))]),
                             "training_kernel_seconds": model["train_kernel_seconds"], "training_rows": len(model["training_rows"]),
                             "support_vectors": len(model["svc"].support_), "backend": "ideal"})
    write_json(out / "qsvm_validation.json", {"selected": best, "seeds": seed_results, "backend": "ideal"})
    return best


if __name__ == "__main__":
    argparse.ArgumentParser().parse_args()
    print(run())
