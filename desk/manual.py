"""Advisory rules only. No account, card or payment actions."""

import math
import os


def check(row: dict) -> dict:
    try:
        limit = float(os.getenv("DESK_AMOUNT_LIMIT", "1000"))
        deviation = float(os.getenv("DESK_FEATURE_LIMIT", "4"))
        if not all(math.isfinite(x) and x > 0 for x in (limit, deviation)):
            raise ValueError
    except ValueError:
        return {
            "tier": "High",
            "reasons": [
                "Checks unavailable. Escalate and ask an administrator to set positive finite DESK_AMOUNT_LIMIT and DESK_FEATURE_LIMIT."
            ],
            "limits": None,
        }
    reasons = []
    if row.get("Amount") is None:
        reasons.append("Amount missing. Obtain the amount before clearing.")
    elif row["Amount"] >= limit:
        reasons.append(f"Amount reaches the configured {limit:g} review limit.")
    if row.get("Time") is None:
        reasons.append("Elapsed time unavailable. Check transaction timing.")
    if len(row.get("V", [])) != 28:
        reasons.append("Transaction signals incomplete. Seek independent verification.")
    else:
        unusual = [f"V{i}" for i, x in enumerate(row["V"], 1) if abs(x) >= deviation]
        if unusual:
            reasons.append(
                f"Unusual signals (absolute value ≥ {deviation:g}): "
                + ", ".join(unusual)
            )
    if row.get("pattern"):
        reasons.append("Staff reported unusual timing or activity.")
    urgent = (
        row.get("Amount") is None
        or (row.get("Amount") or 0) >= limit
        or len(reasons) >= 3
    )
    return {
        "tier": "High" if urgent else "Moderate" if reasons else "Low",
        "reasons": reasons or ["No configured flag. Still verify independently."],
        "limits": {"amount": limit, "feature": deviation},
    }
