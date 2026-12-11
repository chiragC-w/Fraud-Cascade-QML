"""Validation-fitted cascade, RBF control, fallback, and pre-test freeze."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import shutil

import joblib
import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_curve

from src.baselines.train import _score
from src.common import ROOT, config, sha256, write_json
from src.data.prepare import development_data
from src.hybrid.qsvm import raw_scores


def expected_cost(y, prediction, amount, review_fee):
    y, prediction, amount = np.asarray(y), np.asarray(prediction), np.asarray(amount)
    return float(amount[(y == 1) & (prediction == 0)].sum() + review_fee * ((y == 0) & (prediction == 1)).sum())


def thresholds(y, score, amount):
    cfg = config()
    fee = cfg["cost"]["review_fee"]
    candidates = np.unique(np.r_[0, score, 1, np.nextafter(1.0, 2.0)])
    order = np.argsort(score)
    sorted_score, sorted_y, sorted_amount = np.asarray(score)[order], np.asarray(y)[order], np.asarray(amount)[order]
    cutoff = np.searchsorted(sorted_score, candidates, side="left")
    cumulative_pos = np.r_[0, np.cumsum(sorted_y == 1)]
    cumulative_neg = np.r_[0, np.cumsum(sorted_y == 0)]
    cumulative_missed_amount = np.r_[0, np.cumsum(sorted_amount * (sorted_y == 1))]
    tp = cumulative_pos[-1] - cumulative_pos[cutoff]
    fp = cumulative_neg[-1] - cumulative_neg[cutoff]
    fn = cumulative_pos[cutoff]
    denominator = 2 * tp + fp + fn
    f1_values = np.divide(2 * tp, denominator, out=np.zeros_like(denominator, dtype=float), where=denominator > 0)
    costs = cumulative_missed_amount[cutoff] + fee * fp
    fpr, tpr, roc_thresholds = roc_curve(y, score)
    eligible = np.flatnonzero(fpr <= cfg["baselines"]["threshold_fpr"])
    at_fpr = int(eligible[np.argmax(tpr[eligible])])
    return {"max_f1": float(candidates[np.argmax(f1_values)]),
            "min_expected_cost": float(candidates[np.argmin(costs)]),
            "max_recall_at_fpr_limit": float(roc_thresholds[at_fpr] if np.isfinite(roc_thresholds[at_fpr]) else np.nextafter(1.0, 2.0)),
            "validation_min_cost": float(np.min(costs))}


def fit_calibrator(raw, y, seed):
    return LogisticRegression(random_state=seed).fit(np.asarray(raw).reshape(-1, 1), y)


def probability(calibrator, raw):
    return calibrator.predict_proba(np.asarray(raw).reshape(-1, 1))[:, 1]


def cascade_scores(stage1, second, combiner, low, high):
    result = np.asarray(stage1).copy()
    band = (stage1 >= low) & (stage1 <= high)
    if np.any(band):
        result[band] = combiner.predict_proba(np.column_stack([stage1[band], second[band]]))[:, 1]
    return result, band


def safe_cascade_score(stage1, quantum_fn, combiner, low, high, *, timeout, drift_ok=True, logger=None):
    band = (stage1 >= low) & (stage1 <= high)
    if not np.any(band):
        return np.asarray(stage1).copy(), "no_band"
    if not drift_ok:
        if logger: logger("drift_fallback")
        return np.asarray(stage1).copy(), "drift_fallback"
    try:
        pool = ThreadPoolExecutor(max_workers=1)
        future = pool.submit(quantum_fn, band)
        try:
            second = future.result(timeout=timeout)
        finally:
            pool.shutdown(wait=False, cancel_futures=True)
        second = np.asarray(second, dtype=float)
        if second.shape != (int(band.sum()),) or not np.isfinite(second).all() or np.any((second < 0) | (second > 1)):
            raise ValueError("Invalid quantum probabilities")
        result = np.asarray(stage1).copy()
        combined = combiner.predict_proba(np.column_stack([stage1[band], second]))[:, 1]
        if not np.isfinite(combined).all() or np.any((combined < 0) | (combined > 1)):
            raise ValueError("Invalid combined probabilities")
        result[band] = combined
        return result, "quantum"
    except Exception as exc:
        if logger: logger(f"quantum_fallback:{type(exc).__name__}")
        return np.asarray(stage1).copy(), "quantum_fallback"


def _band_search(stage, second, y, amount, seed):
    cfg = config()
    combiner = LogisticRegression(random_state=seed).fit(np.column_stack([stage, second]), y)
    quantiles = cfg["hybrid"]["cascade_band_quantiles"]
    best = None
    for left in quantiles:
        for right in quantiles:
            if left + right >= 1:
                continue
            low, high = float(np.quantile(stage, left)), float(np.quantile(stage, 1 - right))
            score, band = cascade_scores(stage, second, combiner, low, high)
            selection = thresholds(y, score, amount)
            if best is None or selection["validation_min_cost"] < best["thresholds"]["validation_min_cost"]:
                best = {"low": low, "high": high, "thresholds": selection, "band_count": int(band.sum()),
                        "band_frauds": int(y[band].sum()), "score": score}
    return combiner, best


def run(new_freeze=False):
    cfg = config()
    out = ROOT / cfg["paths"]["reports"]
    models_dir = ROOT / cfg["paths"]["models"]
    old_manifest = None
    if (out / "freeze_marker.json").exists():
        if not new_freeze:
            raise RuntimeError("Existing freeze; rerun requires --new-freeze with changed model artifacts")
        old_manifest = json.loads((out / "model_manifest.json").read_text())
        changed_inputs = [relative for relative, digest in old_manifest["artifacts"].items()
                          if (relative.startswith("models/") or relative == "configs/experiment.yaml")
                          and (not (ROOT / relative).exists() or sha256(ROOT / relative) != digest)]
        if not changed_inputs:
            raise RuntimeError("New freeze requires a changed model or config before cascade fitting")
    data = development_data()
    y = data["y_validation"]
    splits = np.load(ROOT / cfg["paths"]["processed"] / "split_indices.npz")
    amounts = np.load(ROOT / cfg["paths"]["processed"] / "features.npz")["amount"][splits["validation"]]
    baseline = json.loads((out / "baseline_trials.json").read_text())
    stage_path = ROOT / baseline["stage1"]["model"]
    stage_model = joblib.load(stage_path)
    stage_raw = _score(stage_model, data["X_validation"])
    stage_cal = fit_calibrator(stage_raw, y, cfg["project"]["seed"])
    stage = probability(stage_cal, stage_raw)
    stage_thresholds = thresholds(y, stage, amounts)
    q_path = models_dir / f"qsvm_seed_{cfg['project']['seed']}.joblib"
    q_model = joblib.load(q_path)
    reducer_path = models_dir / "selected_reducer.joblib"
    scaler_path = models_dir / "selected_scaler.joblib"
    matrix_path = models_dir / "selected_qsvm_M.npy"
    joblib.dump(q_model["reducer"], reducer_path)
    joblib.dump(q_model["reducer"].scaler_, scaler_path)
    np.save(matrix_path, q_model["M"])
    q_raw = raw_scores(q_model, data["X_validation"])
    quantum = probability(q_model["calibrator"], q_raw)
    q_thresholds = thresholds(y, quantum, amounts)
    rbf_path = models_dir / "like_for_like_rbf_svm.joblib"
    rbf_model = joblib.load(rbf_path)
    rbf_raw = _score(rbf_model, data["X_validation"])
    rbf_cal = fit_calibrator(rbf_raw, y, cfg["project"]["seed"])
    rbf = probability(rbf_cal, rbf_raw)
    q_combiner, q_band = _band_search(stage, quantum, y, amounts, cfg["project"]["seed"])
    r_combiner, r_band = _band_search(stage, rbf, y, amounts, cfg["project"]["seed"])
    calibrators = {"stage": stage_cal, "rbf": rbf_cal, "quantum_combiner": q_combiner, "rbf_combiner": r_combiner}
    baseline_thresholds = {}
    baseline_paths = []
    for track in ("full_strength", "like_for_like"):
        for name in ("logistic", "random_forest", "xgboost", "isolation_forest", "autoencoder", "rbf_svm"):
            key = f"{track}/{name}"
            path = ROOT / baseline["results"][key]["model"]
            baseline_paths.append(path)
            raw = np.load(out / f"validation_{track}_{name}.npy")
            cal = fit_calibrator(raw, y, cfg["project"]["seed"])
            calibrators[key] = cal
            baseline_thresholds[key] = thresholds(y, probability(cal, raw), amounts)
    cal_path = models_dir / "cascade_calibrators.joblib"
    joblib.dump(calibrators, cal_path)
    settings = {"backend": "ideal", "stage1": baseline["stage1"], "stage1_thresholds": stage_thresholds,
                "quantum_thresholds": q_thresholds, "rbf_thresholds": thresholds(y, rbf, amounts),
                "quantum_cascade": {k: v for k, v in q_band.items() if k != "score"},
                "rbf_cascade": {k: v for k, v in r_band.items() if k != "score"},
                "deployment_threshold_strategy": cfg["baselines"]["deployment_threshold_strategy"],
                "review_fee": cfg["cost"]["review_fee"], "baseline_thresholds": baseline_thresholds}
    write_json(out / "cascade_validation.json", settings)
    np.save(out / "validation_cascade_quantum.npy", q_band["score"])
    np.save(out / "validation_cascade_rbf.npy", r_band["score"])
    seed_models = [models_dir / f"qsvm_seed_{seed}.joblib" for seed in cfg["project"]["seeds"]]
    files = baseline_paths + seed_models + [stage_path, q_path, reducer_path, scaler_path, matrix_path, rbf_path, cal_path, ROOT / "configs" / "experiment.yaml",
             ROOT / cfg["paths"]["processed"] / "split_indices.npz",
             ROOT / cfg["paths"]["processed"] / "features.npz",
             ROOT / cfg["paths"]["processed"] / "development_labels.npz", out / "cascade_validation.json"]
    manifest = {"version": 1 if old_manifest is None else old_manifest["version"] + 1,
                "data_type": json.loads((ROOT / cfg["paths"]["processed"] / "data_metadata.json").read_text())["data_type"],
                "backend": "ideal", "artifacts": {p.relative_to(ROOT).as_posix(): sha256(p) for p in files},
                "stage1": baseline["stage1"], "frozen_thresholds": settings}
    if old_manifest is not None:
        shutil.copy2(out / "model_manifest.json", out / f"model_manifest_v{old_manifest['version']}.json")
        shutil.copy2(out / "freeze_marker.json", out / f"freeze_marker_v{old_manifest['version']}.json")
    write_json(out / "model_manifest.json", manifest)
    write_json(out / "freeze_marker.json", {"manifest_sha256": sha256(out / "model_manifest.json"), "version": manifest["version"]})
    return settings


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--new-freeze", action="store_true")
    args = parser.parse_args()
    print(run(args.new_freeze))
