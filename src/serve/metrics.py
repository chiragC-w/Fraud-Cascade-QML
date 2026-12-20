"""Bounded, per-application Prometheus series for the single-worker APIs."""

import os
import sqlite3
import threading
from contextlib import closing

from fastapi import Response
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)


def version_info(model_version):
    return {
        "git_sha": os.getenv("GIT_SHA", "unknown"),
        "build_date": os.getenv("BUILD_DATE", "unknown"),
        "model_version": model_version,
    }


class Metrics:
    def __init__(self):
        self.lock = threading.Lock()
        self.registry = registry = CollectorRegistry()
        labels = ("route", "status")
        self.requests = Counter(
            "fraud_cascade_qml_http_requests_total", "HTTP responses", labels, registry=registry
        )
        self.latency = Histogram(
            "fraud_cascade_qml_http_request_duration_seconds", "HTTP duration including streaming",
            labels, registry=registry,
        )
        self.scores = Counter(
            "fraud_cascade_qml_scoring_total", "Scored transactions", ("mode", "route"), registry=registry
        )
        self.fallbacks = Counter(
            "fraud_cascade_qml_quantum_fallbacks_total", "Quantum mode fallbacks", registry=registry
        )
        self.loaded = Gauge(
            "fraud_cascade_qml_model_loaded", "All configured frozen models loaded", registry=registry
        )
        self.jobs = Gauge(
            "fraud_cascade_qml_jobs", "Stored jobs by status", ("status",), registry=registry
        )

    def request(self, route, status, seconds):
        self.requests.labels(route, status).inc()
        self.latency.labels(route, status).observe(seconds)

    def scored(self, mode, route):
        self.scores.labels(mode, route).inc()
        if mode == "quantum" and route.endswith("_fallback"):
            self.fallbacks.inc()

    def render(self, state):
        with self.lock:
            with state.models.borrow() as models:
                try:
                    loaded = bool(models and models.choices) and all(
                        models.get(name).version for name in models.choices
                    )
                except Exception:
                    loaded = False
            self.loaded.set(int(loaded))
            counts = {}
            if hasattr(state, "store"):
                uri = state.store.path.resolve().as_uri() + "?mode=ro"
                with closing(sqlite3.connect(uri, uri=True, timeout=1)) as db:
                    counts = dict(db.execute("SELECT status, COUNT(*) FROM jobs GROUP BY status"))
            for status in ("queued", "running", "completed", "failed"):
                self.jobs.labels(status).set(counts.get(status, 0))
            return Response(generate_latest(self.registry), media_type=CONTENT_TYPE_LATEST)
