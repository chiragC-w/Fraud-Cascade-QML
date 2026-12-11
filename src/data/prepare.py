"""Prepare ULB or labelled synthetic data without exposing the test labels."""
from __future__ import annotations

import argparse
import hashlib
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.datasets import make_classification
from sklearn.model_selection import train_test_split

from src.common import ROOT, config, set_all_seeds, sha256, write_json, require_unfrozen


SCHEMA = ["Time", *[f"V{i}" for i in range(1, 29)], "Amount", "Class"]


def synthetic_data(n: int, fraud_rate: float, seed: int) -> pd.DataFrame:
    X, y = make_classification(n_samples=n, n_features=28, n_informative=12, n_redundant=8,
                               weights=[1 - fraud_rate], flip_y=0, random_state=seed)
    rng = np.random.default_rng(seed)
    frame = pd.DataFrame(X, columns=[f"V{i}" for i in range(1, 29)])
    frame.insert(0, "Time", np.sort(rng.uniform(0, 2 * 86400, n)))
    frame["Amount"] = rng.lognormal(3.0, 1.0, n)
    frame["Class"] = y.astype(int)
    return frame[SCHEMA]


def validate(frame: pd.DataFrame):
    if list(frame.columns) != SCHEMA:
        raise ValueError("Unexpected CSV schema; expected Time, V1..V28, Amount, Class")
    if frame.isna().any().any() or not np.isfinite(frame.to_numpy(dtype=float)).all():
        raise ValueError("Missing or non-finite values")
    if set(frame.Class.unique()) != {0, 1}:
        raise ValueError("Class must contain 0 and 1")
    if (frame.Amount < 0).any():
        raise ValueError("Amount must be nonnegative")


def features(frame: pd.DataFrame, period: float) -> pd.DataFrame:
    X = frame.drop(columns="Class").copy()
    angle = 2 * np.pi * (X.pop("Time") % period) / period
    X["Time_sin"] = np.sin(angle)
    X["Time_cos"] = np.cos(angle)
    X["Amount_log1p"] = np.log1p(X.pop("Amount"))
    return X


def split_indices(y: np.ndarray, seed: int, fractions: tuple[float, float, float]):
    indices = np.arange(len(y))
    train, rest = train_test_split(indices, train_size=fractions[0], stratify=y, random_state=seed)
    valid, test = train_test_split(rest, train_size=fractions[1] / (fractions[1] + fractions[2]),
                                   stratify=y[rest], random_state=seed)
    return {"train": np.sort(train), "validation": np.sort(valid), "test": np.sort(test)}


def prepare() -> dict:
    require_unfrozen()
    cfg = config()
    set_all_seeds(cfg["project"]["seed"])
    raw = ROOT / cfg["paths"]["raw"]
    synthetic = not raw.exists()
    if cfg["data"].get("require_real") and synthetic:
        raise FileNotFoundError("Explicit real-data run requires its CSV; synthetic fallback is disabled")
    if cfg["data"].get("raw_sha256") and sha256(raw) != cfg["data"]["raw_sha256"]:
        raise RuntimeError("Raw CSV does not match the preregistered SHA-256")
    frame = synthetic_data(cfg["data"]["synthetic_rows"], cfg["data"]["synthetic_fraud_rate"], cfg["data"]["split_seed"]) if synthetic else pd.read_csv(raw)
    validate(frame)
    duplicate_mask = frame.duplicated(keep="first")
    duplicates = int(duplicate_mask.sum())
    duplicate_frauds = int(frame.loc[duplicate_mask, "Class"].sum())
    frame = frame.loc[~duplicate_mask].reset_index(drop=True)
    y = frame.Class.to_numpy(dtype=np.uint8)
    X = features(frame, cfg["data"]["time_period_seconds"]).to_numpy(dtype=np.float64)
    splits = split_indices(y, cfg["data"]["split_seed"],
                           (cfg["data"]["train_fraction"], cfg["data"]["validation_fraction"], cfg["data"]["test_fraction"]))
    time_order = np.argsort(frame.Time.to_numpy(), kind="stable")
    a = int(len(y) * cfg["data"]["train_fraction"])
    b = int(len(y) * (cfg["data"]["train_fraction"] + cfg["data"]["validation_fraction"]))
    ordered = {"train": time_order[:a], "validation": time_order[a:b], "test": time_order[b:]}
    split_method = cfg["data"].get("split_method", "stratified")
    if split_method == "time_ordered":
        splits = ordered
    elif split_method != "stratified":
        raise ValueError(f"Unknown split method: {split_method}")
    out = ROOT / cfg["paths"]["processed"]
    out.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(out / "split_indices.npz", **splits)
    np.savez_compressed(out / "time_split_indices.npz", **ordered)
    np.savez_compressed(out / "features.npz", X=X, columns=np.asarray(features(frame, cfg["data"]["time_period_seconds"]).columns, dtype=str),
                        amount=frame.Amount.to_numpy(dtype=np.float64))
    np.savez_compressed(out / "development_labels.npz", train=y[splits["train"]], validation=y[splits["validation"]])
    np.save(out / "sealed_test_labels.npy", y[splits["test"]])
    source_hash = hashlib.sha256(frame.to_csv(index=False).encode("utf-8")).hexdigest() if synthetic else sha256(raw)
    meta = {"data_type": cfg["project"]["synthetic_label"] if synthetic else "ULB creditcard.csv",
            "source_sha256": source_hash, "raw_sha256": None if synthetic else source_hash, "rows_after_dedup": len(y),
            "frauds_total_before_split": int(y.sum()), "exact_duplicates_removed": duplicates,
            "duplicate_frauds_removed": duplicate_frauds, "feature_columns": list(features(frame, cfg["data"]["time_period_seconds"]).columns),
            "do_nothing_accuracy": float(1 - y.mean()), "split_seed": cfg["data"]["split_seed"], "split_method": split_method}
    write_json(out / "data_metadata.json", meta)
    card = f"# Data card\n\nData type: **{meta['data_type']}**.\n\nRows after exact deduplication: {len(y)}. Fraud rows: {int(y.sum())}. Exact duplicates removed: {duplicates}, including {duplicate_frauds} frauds.\n\nSource SHA-256: `{meta['source_sha256']}` (generated CSV content for synthetic data, raw file for ULB). Missing/nonfinite values: none after validation.\n\nThe split is {split_method} 60/20/20 with seed {cfg['data']['split_seed']}; indices are saved and reused. A separate time ordered 60/20/20 split is saved for robustness. No validation or test resampling occurs.\n\n`Time` is elapsed seconds from the first transaction, **not actual clock time**. Its sine/cosine transform uses a 24-hour period. `Amount` is transformed with log1p.\n\nThe always-legitimate accuracy computed from this dataset is {meta['do_nothing_accuracy']:.6f}.\n"
    (ROOT / "docs" / "data_card.md").write_text(card, encoding="utf-8")
    return meta


def development_data():
    cfg = config()
    out = ROOT / cfg["paths"]["processed"]
    split = np.load(out / "split_indices.npz")
    feature_file = np.load(out / "features.npz")
    labels = np.load(out / "development_labels.npz")
    return {"X_train": feature_file["X"][split["train"]], "y_train": labels["train"],
            "X_validation": feature_file["X"][split["validation"]], "y_validation": labels["validation"],
            "columns": feature_file["columns"].tolist(), "train_indices": split["train"], "validation_indices": split["validation"]}


if __name__ == "__main__":
    argparse.ArgumentParser().parse_args()
    print(prepare())
