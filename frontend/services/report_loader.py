"""Read presentation data only from the operator's report directory."""

import ast
import json
import math
import struct
import zipfile
import zlib
from functools import lru_cache
from itertools import groupby
from pathlib import Path

from django.conf import settings

MODELS = {
    "classical_only": "Classical only",
    "cascade_rbf": "RBF control",
    "cascade_quantum": "Quantum cascade",
}


def read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        return ""


def report(name: str) -> dict:
    path = (
        settings.STATUS_FILE
        if name == "test_status"
        else settings.REPORTS / (name + ".json")
    )
    try:
        data = json.loads(read(path))
        return data if isinstance(data, dict) else {}
    except (ValueError, RecursionError):
        return {}


def logs() -> dict[str, str]:
    return {
        "Audit · docs/audit.md": read(settings.ROOT / "docs/audit.md"),
        **{p.name: read(p) for p in sorted(settings.REPORTS.glob("*.json"))},
    }


def vector(archive, key, size):
    """Decode only the fixed-width, flat numeric NPY v1 columns in the score report."""
    item = archive.getinfo(key + ".npy")
    if item.file_size > 8 * size + 4096:
        raise ValueError
    raw = archive.read(item)
    if raw[:8] != b"\x93NUMPY\x01\x00":
        raise ValueError
    start = 10 + int.from_bytes(raw[8:10], "little")
    header = ast.literal_eval(raw[10:start].decode("ascii").strip())
    fmt = {"|u1": "B", "<i8": "q", "<f4": "f", "<f8": "d"}[header["descr"]]
    if header["shape"] != (size,):
        raise ValueError
    values = struct.unpack(f"<{size}{fmt}", raw[start:])
    if not all(map(math.isfinite, values)):
        raise ValueError
    return values


def curve(scores, labels, amounts, fee):
    # Aggregate ties before taking operating points. Preserve every recall change.
    positive = sum(labels)
    negative = len(labels) - positive
    missed = sum(a for a, y in zip(amounts, labels) if y)
    tp = fp = 0
    points = []
    rows = sorted(zip(scores, labels, amounts), reverse=True)
    for threshold, group in groupby(rows, key=lambda row: row[0]):
        before = tp
        for _, label, amount in group:
            if label == 1:
                tp += 1
                missed -= amount
            else:
                fp += 1
        if (
            before != tp
            or not points
            or tp + fp - points[-1][-1] >= len(rows) / 400
            or tp + fp == len(rows)
        ):
            points.append(
                [
                    threshold,
                    tp / positive,
                    tp / (tp + fp),
                    fp / negative,
                    max(0, missed) + fee * fp,
                    tp + fp,
                ]
            )
    return [row[:-1] for row in points]


@lru_cache(maxsize=4)
def curves(path, size, fee, modified):
    with zipfile.ZipFile(path) as archive:
        y = vector(archive, "labels", size)
        if set(y) != {0, 1}:
            raise ValueError
        amount = vector(archive, "amount", size)
        return [curve(vector(archive, key, size), y, amount, fee) for key in MODELS]


def benchmarks(data: dict, *, include_curves: bool = True) -> dict:
    charts = {"names": list(MODELS.values())}
    try:
        metrics = [data["model_metrics"][key] for key in MODELS]
        charts["ap"] = [row["average_precision"] for row in metrics]
        charts["operating"] = [
            [
                row[field]
                for field in (
                    "threshold",
                    "recall",
                    "false_positive_rate",
                    "precision",
                    "expected_cost",
                )
            ]
            for row in metrics
        ]
    except (KeyError, TypeError):
        pass
    try:
        total = data["test_rows"]
        routed = data["cascade_band"]["quantum_rows"]
        charts["traffic"] = [total - routed, routed]
    except (KeyError, TypeError):
        pass
    try:
        charts["ci"] = [
            data["paired_stratified_bootstrap"]["cascade_quantum_minus_" + key]
            for key in ("classical_only", "cascade_rbf")
        ]
    except (KeyError, TypeError):
        pass
    if not include_curves or not data.get("score_evidence"):
        return charts
    try:
        path = settings.REPORTS / "test_score_evidence.npz"
        charts["curves"] = curves(
            path, data["test_rows"], data["review_fee"], path.stat().st_mtime_ns
        )
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        SyntaxError,
        struct.error,
        zipfile.BadZipFile,
        zlib.error,
        EOFError,
        RuntimeError,
    ):
        pass
    return charts
