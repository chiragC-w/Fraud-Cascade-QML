"""Illustrative simulator, used only in the inference process."""

import math
import time
from typing import ClassVar

from src.serve.explanations import explain as explain


class Simulator:
    version = "synthetic-simulator-v1"
    settings: ClassVar[dict] = {
        "stage1_thresholds": {"demo": 0.65},
        "deployment_threshold_strategy": "demo",
        "quantum_cascade": {"low": 0.25, "high": 0.65, "thresholds": {"demo": 0.65}},
    }

    def score(self, transaction, mode="quantum", *, include_stage1=False):
        start = time.perf_counter()
        v = transaction.V
        # Constructed teaching function. No fitted probabilities or quantum computation.
        z = (
            -2
            + 0.12 * math.log1p(transaction.Amount)
            + 0.12 * math.sin(transaction.Time / 86400 * math.tau)
            + sum(0.35 * max(-5, min(5, x)) for x in v)
            - 1.1 * v[13]
            - 0.95 * v[16]
            - 0.9 * v[11]
        )
        stage1 = 1 / (1 + math.exp(-max(-40, min(z, 40))))
        value = stage1
        route = "classical"
        if mode == "quantum" and 0.25 <= value <= 0.65:
            if max(map(abs, v)) > 10:
                route = "drift_fallback"
            else:
                route = "quantum"
                value = (value + 1 / (1 + math.exp(-math.sin(sum(v))))) / 2
        result = {
            "score": value,
            "stage_used": route,
            "model_version": self.version,
            "decision": "review" if value >= 0.65 else "legitimate",
            "latency_ms": 1000 * (time.perf_counter() - start),
        }
        if include_stage1:
            result["stage1"] = stage1
        return result, []
