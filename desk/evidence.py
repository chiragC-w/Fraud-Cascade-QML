"""Validate a trusted frozen run without loading models or executing experiments."""

import json

from .datasets import digest


def inspect_run(run):
    reports = run / "reports"
    manifest = reports / "model_manifest.json"
    marker = json.loads((reports / "freeze_marker.json").read_text())
    results = json.loads((reports / "results.json").read_text())
    if (
        digest(manifest) != marker["manifest_sha256"]
        or digest(manifest) != results["freeze_manifest_sha256"]
    ):
        raise ValueError("Manifest and report do not match.")
    for name, expected in json.loads(manifest.read_text())["artifacts"].items():
        path = (run / name).resolve()
        if not path.is_relative_to(run.resolve()) or digest(path) != expected:
            raise ValueError(f"Check frozen artifact {name}")
    evidence = results.get("score_evidence")
    if evidence and digest(reports / "test_score_evidence.npz") != evidence["sha256"]:
        raise ValueError("Score evidence mismatch.")
    return results["data_type"]
