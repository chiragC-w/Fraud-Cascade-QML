"""One-time final test evaluator. This is the only module that loads test labels."""
from __future__ import annotations

import argparse
import json
import time

import joblib
import numpy as np
from sklearn.calibration import calibration_curve
from sklearn.metrics import (average_precision_score, brier_score_loss, confusion_matrix,
                             f1_score, matthews_corrcoef, precision_score, recall_score,
                             roc_auc_score, roc_curve)

from src.baselines.train import _score
from src.common import ROOT, config, sha256, write_json, provenance
from src.hybrid.cascade import cascade_scores, expected_cost, probability
from src.hybrid.qsvm import raw_scores
from src.quantum.feature_maps import memory_bytes_per_state


def _verify_freeze(force):
    cfg = config()
    out = ROOT / cfg["paths"]["reports"]
    marker_path, manifest_path = out / "freeze_marker.json", out / "model_manifest.json"
    if not marker_path.exists() or not manifest_path.exists():
        raise RuntimeError("Model manifest and freeze marker required before test access")
    marker = json.loads(marker_path.read_text())
    manifest = json.loads(manifest_path.read_text())
    if marker["manifest_sha256"] != sha256(manifest_path):
        raise RuntimeError("Freeze marker does not match manifest")
    for relative, digest in manifest["artifacts"].items():
        if sha256(ROOT / relative) != digest:
            raise RuntimeError(f"Frozen artifact changed: {relative}")
    result_path = out / "results.json"
    start_path = out / "evaluation_started.json"
    if start_path.exists() or result_path.exists():
        raise RuntimeError("Test evaluation already started; create a fresh run")
    return cfg, manifest, marker


def _metrics(y, score, threshold, amount, cfg, do_nothing):
    score = np.clip(np.asarray(score), 0, 1)
    pred = score >= threshold
    tn, fp, fn, tp = confusion_matrix(y, pred, labels=[0, 1]).ravel()
    fpr, tpr, _ = roc_curve(y, score)
    eligible = tpr[fpr <= cfg["evaluation"]["fpr_limit"]]
    top = min(cfg["evaluation"]["top_alerts"], len(y))
    order = np.argsort(score)[::-1]
    return {"average_precision": float(average_precision_score(y, score)),
            "roc_auc": float(roc_auc_score(y, score)), "precision": float(precision_score(y, pred, zero_division=0)),
            "recall": float(recall_score(y, pred)), "f1": float(f1_score(y, pred, zero_division=0)),
            "false_positive_rate": float(fp / (fp + tn)),
            "recall_at_fpr_limit": float(max(eligible)) if len(eligible) else 0.0,
            "precision_top_alerts": float(y[order[:top]].mean()), "mcc": float(matthews_corrcoef(y, pred)),
            "confusion_matrix": [[int(tn), int(fp)], [int(fn), int(tp)]],
            "brier": float(brier_score_loss(y, score)), "accuracy": float((pred == y).mean()),
            "do_nothing_accuracy": do_nothing,
            "expected_cost": expected_cost(y, pred, amount, cfg["cost"]["review_fee"]),
            "threshold": float(threshold)}


def _bootstrap(y, scores, cfg, include_intervals=False):
    rng = np.random.default_rng(cfg["project"]["seed"])
    pos, neg = np.flatnonzero(y == 1), np.flatnonzero(y == 0)
    pairs = [("cascade_quantum", "classical_only"), ("cascade_quantum", "cascade_rbf"),
             ("quantum_only", "like_for_like/rbf_svm")]
    values = {f"{a}_minus_{b}": [] for a, b in pairs}
    model_draws = {name: [] for name in scores}
    for _ in range(cfg["evaluation"]["bootstrap_resamples"]):
        rows = np.r_[rng.choice(pos, len(pos), replace=True), rng.choice(neg, len(neg), replace=True)]
        ap = {name: average_precision_score(y[rows], score[rows]) for name, score in scores.items() if include_intervals or name in {v for pair in pairs for v in pair}}
        if include_intervals:
            for name, value in ap.items():
                model_draws[name].append(value)
        for a, b in pairs:
            values[f"{a}_minus_{b}"].append(ap[a] - ap[b])
    output = {}
    for name, draws in values.items():
        low, high = np.quantile(draws, [0.025, 0.975])
        a, b = next((a, b) for a, b in pairs if f"{a}_minus_{b}" == name)
        observed = average_precision_score(y, scores[a]) - average_precision_score(y, scores[b])
        output[name] = {"difference": float(observed), "bootstrap_mean_difference": float(np.mean(draws)), "ci95": [float(low), float(high)],
                        "interval_excludes_zero": bool(low > 0 or high < 0)}
    if include_intervals:
        return output, {name: np.quantile(draws, [0.025, 0.975]).tolist() for name, draws in model_draws.items()}
    return output


def run(force=False):
    cfg, manifest, marker = _verify_freeze(force)
    out = ROOT / cfg["paths"]["reports"]
    # Exclusive creation reserves holdout access even if two evaluators race.
    with (out / "evaluation_started.json").open("x", encoding="utf-8") as stream:
        json.dump({"manifest_sha256": marker["manifest_sha256"], "freeze_version": marker["version"],
                   "provenance": provenance()}, stream, indent=2)

    # Deliberately below the freeze verification and one-time-start marker.
    processed = ROOT / cfg["paths"]["processed"]
    metadata = json.loads((processed / "data_metadata.json").read_text())
    split = np.load(processed / "split_indices.npz")
    features = np.load(processed / "features.npz")
    X = features["X"][split["test"]]
    amount = features["amount"][split["test"]]
    y = np.load(processed / "sealed_test_labels.npy")
    if len(y) != len(X):
        raise RuntimeError("Test labels and frozen indices differ")
    settings = manifest["frozen_thresholds"]
    threshold_key = settings["deployment_threshold_strategy"]
    cal = joblib.load(ROOT / cfg["paths"]["models"] / "cascade_calibrators.joblib")
    scores, times = {}, {}
    for track in ("full_strength", "like_for_like"):
        for name in ("logistic", "random_forest", "xgboost", "isolation_forest", "autoencoder", "rbf_svm"):
            key = f"{track}/{name}"
            model = joblib.load(ROOT / cfg["paths"]["models"] / f"{track}_{name}.joblib")
            began = time.perf_counter()
            scores[key] = probability(cal[key], _score(model, X))
            times[key] = time.perf_counter() - began
    stage_model = joblib.load(ROOT / settings["stage1"]["model"])
    began = time.perf_counter()
    scores["classical_only"] = probability(cal["stage"], _score(stage_model, X))
    times["classical_only"] = time.perf_counter() - began
    quantum_model = joblib.load(ROOT / cfg["paths"]["models"] / f"qsvm_seed_{cfg['project']['seed']}.joblib")
    began = time.perf_counter()
    scores["quantum_only"] = probability(quantum_model["calibrator"], raw_scores(quantum_model, X))
    times["quantum_only"] = time.perf_counter() - began
    began_single = time.perf_counter()
    raw_scores(quantum_model, X[:1])
    single_transaction_seconds = time.perf_counter() - began_single
    scores["cascade_quantum"], qband = cascade_scores(scores["classical_only"], scores["quantum_only"],
        cal["quantum_combiner"], settings["quantum_cascade"]["low"], settings["quantum_cascade"]["high"])
    scores["cascade_rbf"], rband = cascade_scores(scores["classical_only"], scores["like_for_like/rbf_svm"],
        cal["rbf_combiner"], settings["rbf_cascade"]["low"], settings["rbf_cascade"]["high"])
    began = time.perf_counter()
    if np.any(qband):
        probability(quantum_model["calibrator"], raw_scores(quantum_model, X[qband]))
    times["cascade_quantum"] = times["classical_only"] + time.perf_counter() - began
    rbf_model = joblib.load(ROOT / cfg["paths"]["models"] / "like_for_like_rbf_svm.joblib")
    began = time.perf_counter()
    if np.any(rband):
        probability(cal["like_for_like/rbf_svm"], _score(rbf_model, X[rband]))
    times["cascade_rbf"] = times["classical_only"] + time.perf_counter() - began
    thresholds = {**{key: settings["baseline_thresholds"][key][threshold_key] for key in settings["baseline_thresholds"]},
                  "classical_only": settings["stage1_thresholds"][threshold_key],
                  "quantum_only": settings["quantum_thresholds"][threshold_key],
                  "cascade_quantum": settings["quantum_cascade"]["thresholds"][threshold_key],
                  "cascade_rbf": settings["rbf_cascade"]["thresholds"][threshold_key]}
    do_nothing = float((y == 0).mean())
    measured = {key: _metrics(y, score, thresholds[key], amount, cfg, do_nothing) for key, score in scores.items()}
    for key, value in measured.items():
        value["score_seconds"] = times[key]
        value["backend"] = "ideal" if key in ("quantum_only", "cascade_quantum") else "classical"
    seed_metrics = []
    seed_scores = {}
    for seed in cfg["project"]["seeds"]:
        model = joblib.load(ROOT / cfg["paths"]["models"] / f"qsvm_seed_{seed}.joblib")
        seed_score = probability(model["calibrator"], raw_scores(model, X))
        seed_scores[f"seed_{seed}"] = seed_score
        seed_metrics.append({"seed": seed, "backend": "ideal", "average_precision": float(average_precision_score(y, seed_score))})
    # Preserve row-level evidence for future audits without rereading the holdout.
    evidence_path = out / "test_score_evidence.npz"
    np.savez_compressed(evidence_path, row_indices=split["test"], labels=y, amount=amount, **scores, **seed_scores)
    frac, mean = calibration_curve(y, scores["cascade_quantum"], n_bins=cfg["evaluation"]["reliability_bins"], strategy="quantile")
    result = {"data_type": manifest["data_type"], "data_sha256": metadata["source_sha256"],
              "split_method": metadata.get("split_method", "stratified"),
              "backend": "ideal", "freeze_manifest_sha256": marker["manifest_sha256"],
              "score_evidence": {"file": evidence_path.relative_to(ROOT).as_posix(), "sha256": sha256(evidence_path)},
              "test_rows": len(y), "test_frauds": int(y.sum()), "test_fraud_rate": float(y.mean()),
              "review_fee": cfg["cost"]["review_fee"], "model_metrics": measured,
              "bootstrap_resamples": cfg["evaluation"]["bootstrap_resamples"],
              "quantum_seeds": seed_metrics, "cascade_band": {"quantum_rows": int(qband.sum()), "quantum_frauds": int(y[qband].sum()),
                                                     "rbf_rows": int(rband.sum()), "rbf_frauds": int(y[rband].sum())},
              "reliability": {"predicted": mean.tolist(), "observed": frac.tolist()},
              "state_memory_bytes": memory_bytes_per_state(quantum_model["reducer"].k),
              "quantum_single_transaction_seconds": single_transaction_seconds,
              "quantum_training_kernel_seconds": quantum_model["train_kernel_seconds"]}
    write_json(out / "evaluation_pending.json", result)
    return resume_evidence()


def resume_evidence():
    cfg = config()
    out = ROOT / cfg["paths"]["reports"]
    if (out / "results.json").exists():
        raise RuntimeError("Results already saved; no reevaluation")
    result = json.loads((out / "evaluation_pending.json").read_text())
    if sha256(out / "model_manifest.json") != result["freeze_manifest_sha256"]:
        raise RuntimeError("Frozen manifest changed")
    manifest = json.loads((out / "model_manifest.json").read_text())
    for relative, digest in manifest["artifacts"].items():
        if sha256(ROOT / relative) != digest:
            raise RuntimeError(f"Frozen artifact changed: {relative}")
    path = ROOT / result["score_evidence"]["file"]
    if sha256(path) != result["score_evidence"]["sha256"]:
        raise RuntimeError("Saved score evidence changed")
    with np.load(path) as saved:
        scores = {name: saved[name] for name in result["model_metrics"]}
        stats, intervals = _bootstrap(saved["labels"], scores, cfg, include_intervals=True)
    result["paired_stratified_bootstrap"] = stats
    for name, interval in intervals.items():
        result["model_metrics"][name]["average_precision_ci95"] = interval
    write_json(out / "results.json", result)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--force-rerun-with-new-freeze", action="store_true")
    parser.add_argument("--resume-evidence", action="store_true")
    args = parser.parse_args()
    print((resume_evidence() if args.resume_evidence else run(args.force_rerun_with_new_freeze))["data_type"])
