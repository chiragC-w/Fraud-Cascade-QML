"""One shared scoring callback for desktop singles and background batches."""

import hashlib
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from functools import partial

from src.observability import correlated, emit, portal_log, request_id
from src.service_errors import RateLimited, ServiceError

from . import datasets, evidence

pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="desk")
lock = threading.Lock()
shutting_down = threading.Event()


def enqueue(store, source, rows=None, score=None, path=None, run=None):
    kind = "ULB preflight" if path else "Batch"
    identity = [store.workspace, kind, source, rows if rows else datasets.digest(path)]
    key = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    with lock:
        if not store.submit(key, kind, len(rows) if rows else 284807, source):
            return key, False
        pool.submit(
            partial(_run, request_id.get()), store, key, source, rows, score, path, run
        )
    return key, True


def _run(identity, *args):
    # Carry only the ID into the shared executor, never the Django request.
    with correlated(identity):
        process(*args)


def process(store, key, source, rows, score, path, run=None):
    done = 0
    try:
        if path:
            store.begin_job(key, 0)
            info = datasets.assess(path, lambda n: store.progress(key, n))
            if run:
                store.progress(key, info["rows"])
                try:
                    evidence.inspect_run(run)
                    summary = json.loads((run / "reports/results.json").read_text())
                    if (
                        summary["data_sha256"] != info["sha"]
                        or summary["freeze_manifest_sha256"] != store.workspace
                    ):
                        raise ValueError
                    info["assessment"] = {
                        "version": store.workspace,
                        "rows": summary["test_rows"],
                        "routed": summary["cascade_band"]["quantum_rows"],
                        "metrics": [
                            [
                                name,
                                metric["average_precision"],
                                metric["recall"],
                                metric["precision"],
                                metric["false_positive_rate"],
                                metric["expected_cost"],
                            ]
                            for name, metric in summary["model_metrics"].items()
                            if name
                            in ("classical_only", "cascade_quantum", "cascade_rbf")
                        ],
                    }
                except (OSError, KeyError, ValueError, TypeError):
                    info["blocker"] = (
                        "Could not verify run evidence against this dataset. Run desktop doctor."
                    )
            store.progress(key, info["rows"], "complete", info)
            return
        with store.db() as db:
            done = db.execute(
                "SELECT count(*) FROM cases WHERE job=?", (key,)
            ).fetchone()[0]
        store.begin_job(key, done)
        for i in range(done, len(rows)):
            if shutting_down.is_set():
                return
            transaction = rows[i]
            for attempt in range(4):
                try:
                    result, mode = score(transaction)
                    break
                except RateLimited as exc:
                    if attempt == 3:
                        raise
                    if shutting_down.wait(exc.seconds):
                        return
            store.create(transaction, result, source, mode, key, i + 1)
            done = i + 1
        with store.db() as db:
            routes = dict(
                db.execute(
                    "SELECT route,count(*) FROM cases WHERE job=? GROUP BY route",
                    (key,),
                )
            )
        store.progress(key, done, "complete", {"routes": routes})
    except Exception as exc:
        emit(portal_log, "job_failed", exc=exc, job_id=key)
        message = (
            str(exc)
            if isinstance(exc, (ValueError, ServiceError))
            and not isinstance(exc, UnicodeError)
            else "Service unavailable. Restore scoring and resubmit to resume."
        )
        store.progress(key, done, "failed", {"error": message})
