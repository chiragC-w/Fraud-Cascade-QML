"""Local sensitivity in calibrated Stage 1 probability units."""

import hashlib
import json
import time

METHOD = "stage1_zero_ablation_v1"
FEATURE_NAMES = frozenset({"Time", "Amount", *(f"V{i}" for i in range(1, 29))})


def validated_effects(values: object) -> list[dict]:
    """Accept a complete, uniquely attributed, finite vector or no explanation."""
    if not isinstance(values, list) or len(values) != len(FEATURE_NAMES):
        return []
    clean = []
    seen = set()
    for item in values:
        if not isinstance(item, dict):
            return []
        name = item.get("feature")
        delta = item.get("delta")
        changed = item.get("changes_band")
        if (
            not isinstance(name, str)
            or name not in FEATURE_NAMES
            or name in seen
            or type(delta) not in (float, int)
            or not -1 <= delta <= 1
            or not isinstance(changed, bool)
        ):
            return []
        seen.add(name)
        clean.append({"feature": name, "delta": delta, "changes_band": changed})
    return sorted(clean, key=lambda item: -abs(item["delta"]))


def transaction_hash(transaction):
    """Only the validated model inputs and explanation algorithm affect the result."""
    inputs = [METHOD, transaction.Time, transaction.Amount, transaction.V]
    encoded = json.dumps(inputs, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode("ascii")).hexdigest()


def top_features(ordered):
    """Take the largest nonzero effects from a validated, magnitude-sorted vector."""
    return [
        {
            **item,
            "direction": "increased" if item["delta"] > 0 else "decreased",
            "magnitude": abs(item["delta"]),
        }
        for item in ordered[:5]
        if item["delta"]
    ]


def stage_probability(model, transaction):
    result, _ = model.score(transaction, mode="classical")
    value = float(result["score"])
    if (
        result["model_version"] != model.version
        or result["stage_used"] != "classical"
        or not 0 <= value <= 1
    ):
        raise ValueError("Invalid Stage 1 response")
    return value


def attribution(model, transaction):
    band = model.settings["quantum_cascade"]
    base = stage_probability(model, transaction)
    effects = explain(model, transaction, base, band["low"], band["high"])
    return response(model.version, base, effects)


def response(version, base, effects):
    return {
        "model_version": version,
        "method": METHOD,
        "stage1": base,
        "effects": effects,
        "top_features": top_features(effects),
    }


def explain(model, transaction, baseline: float, low: float, high: float) -> list[dict]:
    """Local sensitivity of the stage that determines entry to the band."""
    deadline = time.monotonic() + 4
    effects = []
    for name in ["Time", "Amount", *(f"V{i}" for i in range(1, 29))]:
        if time.monotonic() > deadline:
            raise TimeoutError("Local explanation exceeded its budget")
        row = transaction.model_copy(deep=True)
        if name.startswith("V"):
            index = int(name[1:]) - 1
            original = row.V[index]
            row.V[index] = 0
        else:
            original = getattr(row, name)
            setattr(row, name, 0)
        other = baseline if original == 0 else stage_probability(model, row)
        effects.append(
            {
                "feature": name,
                "delta": baseline - other,
                "changes_band": (low <= other <= high) != (low <= baseline <= high),
            }
        )
    return sorted(effects, key=lambda item: -abs(item["delta"]))
