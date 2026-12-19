"""Application orchestration. No models, credentials in responses or artifact loading."""

import csv
import hashlib
import io
import json
import math
import sys
import threading
from dataclasses import asdict
from functools import lru_cache
from importlib.util import find_spec

from django.conf import settings

from desk import datasets, jobs, manual
from src.serve.explanations import top_features
from desk.store import Store

from . import report_loader as reports
from . import scoring_client as api


def submission(origin: str, token: str | None, row: dict) -> str | None:
    """Bind each form submission to its inputs so edits can create fresh cases."""
    if not token:
        return None
    return hashlib.sha256(
        json.dumps([origin, token, row], sort_keys=True).encode()
    ).hexdigest()


def version():
    return (
        "synthetic-simulator-v1"
        if settings.DEMO
        else reports.report("results").get("freeze_manifest_sha256")
    )


@lru_cache(maxsize=8)
def connect(path, workspace):
    store = Store(path, workspace)
    if settings.INSTANCE:
        with store.db(True) as db:
            db.execute(
                """UPDATE jobs SET state='failed',info=? WHERE workspace=? AND state IN ('queued','running')""",
                (
                    '{"error":"Interrupted. Submit the same batch to resume."}',
                    workspace,
                ),
            )
    return store


_connection_lock = threading.Lock()


def store():
    # Concurrent cache misses must not run interruption recovery twice.
    workspace = version() or "unverified"
    with _connection_lock:
        return connect(settings.DB_PATH, workspace)


def onboarding(online: bool, integrity: str, staff: bool) -> dict:
    samples = datasets.samples()
    ready = bool(samples and len(samples[0].get("V", [])) == 28)
    verified = online and integrity == "Verified"
    scored = store().has_score()
    return {
        "samples": len(samples) if ready else 0,
        "verified": verified,
        "enabled": verified and not staff,
        "scored": scored,
        "completed": sum((ready, verified, scored)),
    }


def sample_csv() -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(datasets.FEATURES)
    for row in datasets.samples():
        writer.writerow([row["Time"], *row["V"], row["Amount"]])
    return buffer.getvalue()


def sample_fields() -> dict:
    samples = datasets.samples()
    if not samples:
        raise ValueError(
            "Sample inputs unavailable. Enter a transaction or check the demo installation."
        )
    row = samples[0]
    return {
        "Time": row["Time"],
        "Amount": row["Amount"],
        **{f"V{i}": value for i, value in enumerate(row["V"], 1)},
    }


def readiness():
    raw = settings.ULB_PATH
    return {
        "python": sys.version.split()[0],
        "env": sys.prefix != sys.base_prefix,
        "key": bool(settings.API_KEY),
        "csv": raw.is_file(),
        "inference": all(
            find_spec(name) is not None
            for name in ("qiskit", "torch", "sklearn", "xgboost")
        ),
        "split_runs": [
            p.parent.relative_to(settings.ROOT / "runs").as_posix()
            for p in (settings.ROOT / "runs").rglob("complete.json")
        ],
    }


class ModelMismatch(api.ServiceError):
    def __init__(self, decision):
        super().__init__(
            "Model and report mismatch. Check the active run before saving."
        )
        self.decision = decision


def automated(row):
    decision = api.score(row)
    if decision.model_version != version():
        raise ModelMismatch(decision)
    return asdict(decision), "simulator" if settings.DEMO else "automated"


def rules(row):
    return manual.check(row), "manual_fallback"


def score_single(
    row: dict, token: str | None, *, staff: bool, online: bool, issue: str = ""
) -> dict:
    """Use the batch scorer, saving only matched decisions or explicit manual checks."""
    try:
        if staff:
            raise api.ServiceError("Staff mode selected. Manual checks only.")
        if not online and settings.INSTANCE:
            raise api.ServiceError(issue or "FastAPI offline. Start FastAPI and retry.")
        result, mode = automated(row)
        effects = api.explain(row, result)
        detail = {"result": api.Decision(**result), "effects": effects}
    except api.InvalidTransaction as exc:
        return {"error": str(exc), "rejected": True}
    except ModelMismatch as exc:
        return {"result": exc.decision, "mismatch": True}
    except api.ServiceError as exc:
        result, mode = rules(row)
        result["reason"] = str(exc)
        effects = None
        detail = {"manual": result, "error": str(exc)}
    detail["cid"] = store().create(
        row,
        result,
        "Studio input · unverified",
        mode,
        effects=effects,
        submission=submission("studio", token, row),
    )
    return detail


def effect_context(effects: object) -> dict:
    ordered = api.validated_effects(effects)
    ranked = top_features(ordered)
    for item in ranked:
        item["scale"] = item["magnitude"] / ranked[0]["magnitude"]
    return {
        "effects": ordered,
        "ranked": ranked,
    }


def effects_for(case):
    if case["score"] is None:
        return []
    if not api.validated_effects(case["effects"]):
        effects = api.explain(case["payload"], case["result"])
        if effects:
            store().cache(case["id"], effects)
        return effects
    return case["effects"]


def submit(fields, file, staff):
    kind = fields.get("kind")
    if kind == "assess":
        return jobs.enqueue(
            store(),
            "ULB file · local preflight",
            path=settings.ULB_PATH,
            run=settings.REPORTS.parent
            if reports.report("results").get("data_sha256") == datasets.ULB_SHA
            else None,
        )
    if kind == "slice":
        if (
            settings.DEMO
            or reports.report("results").get("data_sha256") != datasets.ULB_SHA
        ):
            raise ValueError("Start a completed ULB run before scoring real data.")
        start = int(fields.get("start", "0"))
        rows = datasets.slice_rows(
            settings.ULB_PATH, start, int(fields.get("count", "40"))
        )
        source = f"Real ULB · verified · row offset {start}"
    elif kind == "upload" and file:
        if file.size > 10_000_000:
            raise ValueError("CSV must be under 10 MB.")
        rows = datasets.upload(file.read())
        source = "Uploaded CSV · unverified origin"
    elif kind == "samples":
        rows = datasets.samples()
        source = "Synthetic data · guided demo"
    else:
        raise ValueError("Choose a CSV or use the sample batch.")
    manual_mode = staff or fields.get("manual") == "yes"
    source += (
        " · Manual rules"
        if manual_mode
        else " · Simulator"
        if settings.DEMO
        else " · Frozen model"
    )
    return jobs.enqueue(store(), source, rows, rules if manual_mode else automated)


def handoff(case, fields) -> bool:
    actor = fields.get("actor", "").strip()
    token = fields.get("key", "")
    if not actor or len(actor) > 80 or not token:
        raise ValueError("Enter a staff ID of up to 80 characters and retry.")
    workspace = store()
    body = json.dumps(
        [
            "rescore",
            workspace.workspace,
            case["id"],
            actor,
            hashlib.sha256(fields.get("original", "").encode()).hexdigest(),
        ]
    )
    if workspace.seen(token, body):
        return False
    if case["route"] != "manual":
        raise ValueError("Only pending manual cases can be rescored.")
    row = case["payload"]
    if (
        row.get("Time") is None
        or row.get("Amount") is None
        or len(row.get("V", [])) != 28
    ):
        try:
            full = json.loads(fields.get("original", ""))
            if (
                set(full) != {"Time", "Amount", "V"}
                or not isinstance(full["V"], list)
                or len(full["V"]) != 28
                or not all(
                    type(v) in (int, float) and math.isfinite(v)
                    for v in [full["Time"], full["Amount"], *full["V"]]
                )
                or min(full["Time"], full["Amount"]) < 0
                or any(
                    row.get(k) is not None and row[k] != full[k]
                    for k in ("Time", "Amount")
                )
            ):
                raise ValueError
            row = full
        except (TypeError, ValueError, OverflowError, RecursionError):
            raise ValueError(
                "Supply original numeric Time, Amount and 28 V values matching the recorded details."
            ) from None
    payload = {k: row[k] for k in ("Time", "Amount", "V")}
    result, _ = automated(payload)
    return workspace.handoff(
        case["id"],
        result,
        api.explain(payload, result),
        actor,
        token,
        payload,
        request_body=body,
    )
