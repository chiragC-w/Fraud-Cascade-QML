"""Equal-budget classical baselines on full and like-for-like tracks."""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import joblib
import numpy as np
from imblearn.pipeline import Pipeline as ImbPipeline
from imblearn.over_sampling import SMOTE
from imblearn.under_sampling import RandomUnderSampler
from sklearn.base import BaseEstimator
from sklearn.ensemble import IsolationForest, RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score
from sklearn.model_selection import StratifiedKFold, train_test_split
from sklearn.preprocessing import RobustScaler
from sklearn.svm import SVC
from xgboost import XGBClassifier

from src.common import ROOT, config, set_all_seeds, write_json, require_unfrozen
from src.data.prepare import development_data
from src.checkpoints import cached
from src.reduce.transform import make_reducer


NAMES = ("logistic", "random_forest", "xgboost", "isolation_forest", "autoencoder", "rbf_svm")


class AnomalyAutoencoder(BaseEstimator):
    def __init__(self, seed=42, epochs=20, hidden=16, lr=0.001):
        self.seed, self.epochs, self.hidden, self.lr = seed, epochs, hidden, lr

    def fit(self, X, y):
        import torch
        from torch import nn
        set_all_seeds(self.seed)
        X = np.asarray(X, dtype=np.float32)
        normal = torch.tensor(X[np.asarray(y) == 0])
        self.model_ = nn.Sequential(nn.Linear(X.shape[1], self.hidden), nn.ReLU(),
                                    nn.Linear(self.hidden, 8), nn.ReLU(),
                                    nn.Linear(8, self.hidden), nn.ReLU(), nn.Linear(self.hidden, X.shape[1]))
        opt = torch.optim.Adam(self.model_.parameters(), lr=self.lr)
        for _ in range(self.epochs):
            for batch in normal.split(256):
                opt.zero_grad()
                loss = ((self.model_(batch) - batch) ** 2).mean()
                loss.backward()
                opt.step()
        self.model_.eval()
        return self

    def decision_function(self, X):
        import torch
        X = torch.tensor(np.asarray(X, dtype=np.float32))
        with torch.no_grad():
            return ((self.model_(X) - X) ** 2).mean(dim=1).numpy()


def sample_fit_rows(y, seed, ratio):
    pos = np.flatnonzero(y == 1)
    neg = np.flatnonzero(y == 0)
    take = min(len(neg), ratio * len(pos))
    sampler = RandomUnderSampler(sampling_strategy={0: take, 1: len(pos)}, random_state=seed)
    sampler.fit_resample(np.arange(len(y)).reshape(-1, 1), y)
    return np.sort(sampler.sample_indices_)


def trial_params(name, rng, cfg):
    grid = cfg["baselines"]["search"]
    def pick(key):
        value = grid[key][int(rng.integers(len(grid[key])))]
        return value.item() if isinstance(value, np.generic) else value
    def loguniform(key):
        lower, upper = grid[key]
        return float(np.exp(rng.uniform(np.log(lower), np.log(upper))))
    def integer(key):
        lower, upper = grid[key]
        return int(rng.integers(lower, upper + 1))
    if name == "logistic":
        return {"C": loguniform("logistic_C_bounds")}
    if name == "random_forest":
        return {"n_estimators": integer("random_forest_n_estimators_bounds"), "max_depth": pick("random_forest_max_depth"),
                "min_samples_leaf": pick("random_forest_min_samples_leaf")}
    if name == "xgboost":
        return {"n_estimators": integer("xgboost_n_estimators_bounds"), "max_depth": pick("xgboost_max_depth"),
                "learning_rate": loguniform("xgboost_learning_rate_bounds")}
    if name == "isolation_forest":
        return {"n_estimators": integer("isolation_n_estimators_bounds"), "max_samples": float(rng.uniform(*grid["isolation_max_samples_bounds"]))}
    if name == "autoencoder":
        return {"hidden": int(rng.choice([8, 16, 32, 64])), "lr": float(rng.choice([0.0001, 0.001, 0.01]))}
    return {"C": loguniform("svm_C_bounds"), "gamma": loguniform("svm_gamma_bounds")}


def make_model(name, params, seed, y):
    if name == "logistic":
        return LogisticRegression(C=params["C"], class_weight="balanced", max_iter=1000, random_state=seed)
    if name == "random_forest":
        return RandomForestClassifier(**params, class_weight="balanced_subsample", n_jobs=config()["baselines"].get("n_jobs", -1), random_state=seed)
    if name == "xgboost":
        ratio = float((y == 0).sum() / max(1, (y == 1).sum()))
        return XGBClassifier(**params, scale_pos_weight=ratio, eval_metric="logloss", n_jobs=config()["baselines"].get("n_jobs", -1), random_state=seed)
    if name == "isolation_forest":
        return IsolationForest(**params, random_state=seed, n_jobs=config()["baselines"].get("n_jobs", -1))
    if name == "autoencoder":
        return AnomalyAutoencoder(seed=seed, epochs=config()["baselines"]["autoencoder_epochs"], **params)
    return SVC(kernel="rbf", class_weight="balanced", cache_size=config()["baselines"].get("svm_cache_mb", 200), **params, random_state=seed)


def _score(model, X):
    last = model[-1]
    if hasattr(last, "predict_proba"):
        return model.predict_proba(X)[:, 1]
    if isinstance(last, IsolationForest):
        return -model.decision_function(X)
    return model.decision_function(X)


def fit_candidate(name, params, X, y, seed, track, reducer_spec=None):
    cfg = config()
    if track == "like_for_like":
        rows = sample_fit_rows(y, seed, cfg["baselines"]["undersample_ratio"])
        X, y = X[rows], y[rows]
        method, k, gamma = reducer_spec
        prep = make_reducer(method, k, gamma, seed)
    else:
        cap = cfg["baselines"].get("full_rbf_max_rows")
        if name == "rbf_svm" and cap and len(y) > cap:
            rows, _ = train_test_split(np.arange(len(y)), train_size=cap, stratify=y, random_state=seed)
            X, y = X[rows], y[rows]
        prep = RobustScaler()
    model = make_model(name, params, seed, y)
    if name == "isolation_forest":
        # Match the QSVM representation; only the anomaly estimator excludes frauds.
        transformed = prep.fit_transform(X, y)
        model.fit(transformed[y == 0])
        return ImbPipeline([("prepare", prep), ("model", model)])
    return ImbPipeline([("prepare", prep), ("model", model)]).fit(X, y)


def run():
    require_unfrozen()
    cfg = config()
    seed = cfg["project"]["seed"]
    set_all_seeds(seed)
    data = development_data()
    X, y = data["X_train"], data["y_train"]
    Xv, yv = data["X_validation"], data["y_validation"]
    selection_path = ROOT / cfg["paths"]["reports"] / "quantum_selection.json"
    selection = json.loads(selection_path.read_text()) if selection_path.exists() else {"method": "mutual_info", "k": cfg["reduce"]["default_k"], "gamma": cfg["quantum"]["gamma_values"][1]}
    reducer_spec = (selection["method"], selection["k"], selection["gamma"])
    rng = np.random.default_rng(seed)
    out = ROOT / cfg["paths"]["reports"]
    model_dir = ROOT / cfg["paths"]["models"]
    model_dir.mkdir(parents=True, exist_ok=True)
    all_results = {}
    best_stage1 = None
    for track in ("full_strength", "like_for_like"):
        for name in NAMES:
            trials = []
            best = None
            for trial in range(cfg["baselines"]["trials"]):
                params = trial_params(name, rng, cfg)
                folds = StratifiedKFold(cfg["data"]["cv_folds"], shuffle=True, random_state=seed)
                scores = []
                began = time.perf_counter()
                for fold_id, (fit_rows, held_rows) in enumerate(folds.split(X, y)):
                    def compute_fold():
                        model = fit_candidate(name, params, X[fit_rows], y[fit_rows], seed + trial, track, reducer_spec)
                        return float(average_precision_score(y[held_rows], _score(model, X[held_rows])))
                    scores.append(cached(f"baseline/{track}/{name}/{trial}/fold-{fold_id}", compute_fold))
                entry = {"trial": trial, "params": params, "fold_average_precision": scores,
                         "mean_average_precision": float(np.mean(scores)), "seconds": time.perf_counter() - began}
                trials.append(entry)
                print(f"{track}/{name}: trial {trial + 1}/{cfg['baselines']['trials']} complete", flush=True)
                if best is None or entry["mean_average_precision"] > best["mean_average_precision"]:
                    best = entry
            final = cached(f"baseline/{track}/{name}/final", lambda: fit_candidate(name, best["params"], X, y, seed, track, reducer_spec))
            path = model_dir / f"{track}_{name}.joblib"
            joblib.dump(final, path)
            score = _score(final, Xv)
            np.save(out / f"validation_{track}_{name}.npy", score)
            val_ap = float(average_precision_score(yv, score))
            all_results[f"{track}/{name}"] = {"trials": trials, "selected": best, "validation_average_precision": val_ap, "model": path.relative_to(ROOT).as_posix()}
            if track == "full_strength" and (best_stage1 is None or val_ap > best_stage1["validation_average_precision"]):
                best_stage1 = {"name": name, "validation_average_precision": val_ap, "model": path.relative_to(ROOT).as_posix(), "score_file": f"reports/validation_{track}_{name}.npy"}
            write_json(out / "baseline_trials.json", {"data_type": json.loads((ROOT / cfg["paths"]["processed"] / "data_metadata.json").read_text())["data_type"], "results": all_results, "stage1": best_stage1})
    # Comparison only: SMOTE is fit inside each fold, never on validation or test.
    smote_trials = []
    best_logistic = all_results["full_strength/logistic"]["selected"]["params"]
    for trial in range(cfg["baselines"]["trials"]):
        seed_trial = seed + trial
        fold_scores = []
        for fold_id, (fit_rows, held_rows) in enumerate(StratifiedKFold(cfg["data"]["cv_folds"], shuffle=True, random_state=seed).split(X, y)):
            def compute_smote():
                model = ImbPipeline([("scale", RobustScaler()), ("smote", SMOTE(random_state=seed_trial)),
                                     ("model", LogisticRegression(C=best_logistic["C"], max_iter=1000, random_state=seed_trial))])
                model.fit(X[fit_rows], y[fit_rows])
                return float(average_precision_score(y[held_rows], model.predict_proba(X[held_rows])[:, 1]))
            fold_scores.append(cached(f"smote/{trial}/fold-{fold_id}", compute_smote))
        smote_trials.append({"seed": seed_trial, "fold_average_precision": fold_scores, "mean_average_precision": float(np.mean(fold_scores))})
    write_json(out / "smote_comparison.json", {"data_type": json.loads((ROOT / cfg["paths"]["processed"] / "data_metadata.json").read_text())["data_type"],
                                                "comparison": "fold-local SMOTE plus logistic regression", "trials": smote_trials})
    return best_stage1


if __name__ == "__main__":
    argparse.ArgumentParser().parse_args()
    # Import through the canonical module name so custom estimators pickle portably.
    from src.baselines.train import run as canonical_run
    print(canonical_run())
