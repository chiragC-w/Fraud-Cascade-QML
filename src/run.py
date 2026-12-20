"""Portable fresh-run and serving entry point; imports models only in children."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys

SOURCE = Path(__file__).resolve().parents[1]
STAGES = ("data.prepare", "hybrid.qsvm", "baselines.train", "diagnostics.run",
          "diagnostics.scaling", "hybrid.cascade", "evaluate.final", "evaluate.report")


def run_path(run_id):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}", run_id):
        raise ValueError("run_id must contain only letters, digits, underscores or hyphens")
    path = SOURCE / "runs" / run_id
    if path.resolve().parent != (SOURCE / "runs").resolve():
        raise ValueError("Run must stay inside runs/")
    return path


def create_run(run_id, smoke=False):
    import yaml
    root = run_path(run_id)
    cfg = yaml.safe_load((SOURCE / "configs/experiment.yaml").read_text())
    # Synthetic is explicit: never consult the repository's raw CSV.
    cfg["paths"] = {"raw": "data/raw/creditcard.csv", "processed": "data/processed",
                    "models": "models", "reports": "reports"}
    cfg["project"]["run_id"] = run_id
    cfg["project"]["profile"] = "synthetic-smoke" if smoke else "synthetic-full"
    if smoke:
        cfg["data"].update(synthetic_rows=1000, synthetic_fraud_rate=0.05, cv_folds=2)
        cfg["project"]["seeds"] = [42]
        cfg["baselines"].update(trials=2, autoencoder_epochs=2, undersample_draws=1)
        cfg["reduce"].update(methods=["pca"], k_values=[4], default_k=4)
        cfg["quantum"].update(trials=2, scaling_rows=[100, 200, 300], scaling_qubits=[4],
                              nystrom_landmarks=[20], concentration_samples=30, noise_sample_rows=3)
        cfg["evaluation"]["bootstrap_resamples"] = 20
    # Atomic reservation: never resume, delete, or overwrite an existing run.
    root.parent.mkdir(parents=True, exist_ok=True)
    root.mkdir(exist_ok=False)
    for folder in ("configs", "data/raw", "data/processed", "models", "reports/figures", "docs", "logs"):
        (root / folder).mkdir(parents=True, exist_ok=True)
    (root / "configs/experiment.yaml").write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    env = {**os.environ, "FRAUD_CASCADE_QML_RUN_ROOT": str(root.resolve())}
    # Record actual installed transitive versions and source hashes for this run.
    import hashlib
    source_hashes = {p.relative_to(SOURCE).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                     for p in (SOURCE / "src").rglob("*.py")}
    (root / "source_hashes.json").write_text(json.dumps(source_hashes, indent=2), encoding="utf-8")
    packages = subprocess.check_output([sys.executable, "-m", "pip", "freeze"], text=True)
    (root / "requirements.resolved.txt").write_text(packages, encoding="utf-8")
    for stage in STAGES:
        print(f"Running {stage} -> {root}", flush=True)
        with (root / "logs" / f"{stage}.log").open("w", encoding="utf-8") as log:
            subprocess.run([sys.executable, "-m", f"src.{stage}"], cwd=SOURCE, env=env,
                           stdout=log, stderr=subprocess.STDOUT, check=True)
    (root / "complete.json").write_text(json.dumps({"run_id": run_id, "profile": cfg["project"]["profile"],
                                                  "data_type": cfg["project"]["synthetic_label"]}), encoding="utf-8")
    print(f"Completed {root}; results: {root / 'reports/results.json'}", flush=True)
    return root


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    fresh = sub.add_parser("fresh")
    fresh.add_argument("--run-id", required=True)
    fresh.add_argument("--synthetic", required=True, action="store_true")
    fresh.add_argument("--smoke", action="store_true", help="Reduced-budget reproducibility check, not a benchmark")
    serve = sub.add_parser("serve")
    serve.add_argument("--run-id", required=True)
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    try:
        if args.command == "fresh":
            create_run(args.run_id, args.smoke)
        else:
            root = run_path(args.run_id)
            if not (root / "complete.json").is_file():
                raise ValueError("Chosen run is not complete")
            env = {**os.environ, "FRAUD_CASCADE_QML_RUN_ROOT": str(root.resolve())}
            os.environ["FRAUD_CASCADE_QML_RUN_ROOT"] = str(root.resolve())
            import uvicorn
            uvicorn.run("src.serve.api:app", host=args.host, port=args.port)
    except (ValueError, FileExistsError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"{exc}\nRun directories are never reused; inspect logs and choose a new run_id.\n")


if __name__ == "__main__":
    main()
