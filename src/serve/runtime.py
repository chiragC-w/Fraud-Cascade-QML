"""Shared controls for the Studio and historical scoring services."""

import json
import logging
import math
import os
import re
import secrets
import threading
import time
from collections import OrderedDict, deque
from contextlib import contextmanager
from contextvars import ContextVar
from ipaddress import ip_address

from fastapi import Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.datastructures import Headers, MutableHeaders

from src.observability import access, api_log, emit, request_id, safe_id
from src.serve.metrics import Metrics

current = ContextVar("request_context", default=None)
LIMITED = {"/score", "/score/batch", "/explain", "/datasets", "/reload"}
LIMITED_READS = {
    "/audit",
    "/jobs/{job_id}/scores",
    "/datasets/{dataset_id}",
    "/transactions/{transaction_id}/explanation",
}


def endpoint(scope):
    # Raw URL paths can contain user input even for a 404.
    return getattr(
        scope.get("route"),
        "path",
        scope["path"] if scope["path"] in LIMITED else "unmatched",
    )


def report(event, exc=None, *, job_id=None):
    scope = current.get()
    emit(
        api_log,
        event,
        exc=exc,
        job_id=job_id,
        endpoint=endpoint(scope) if scope else None,
        method=scope["method"] if scope else None,
    )


class Quota:
    """Sliding window. Authenticated buckets are bounded by the configured keys."""

    def __init__(self):
        raw = os.getenv("FRAUD_CASCADE_QML_RATE_LIMIT", "60/minute")
        match = re.fullmatch(r"([1-9]\d{0,5})(?:/(second|minute|hour))?", raw)
        if not match:
            raise RuntimeError(
                "Set FRAUD_CASCADE_QML_RATE_LIMIT to a positive count, e.g. 60/minute"
            )
        self.count = int(match[1])
        self.window = {"second": 1, "minute": 60, "hour": 3600}[match[2] or "minute"]
        self.users = {}
        self.clients = OrderedDict()
        self.failures = OrderedDict()
        self.lock = threading.Lock()
        raw_limit = os.getenv("FRAUD_CASCADE_QML_AUTH_AUDIT_LIMIT", "3")
        if not re.fullmatch(r"[1-9][0-9]{0,2}", raw_limit):
            raise RuntimeError("Set FRAUD_CASCADE_QML_AUTH_AUDIT_LIMIT to an integer from 1 to 999")
        self.audit_limit = int(raw_limit)
        try:
            self.proxies = {
                ip_address(item.strip())
                for item in os.getenv("FRAUD_CASCADE_QML_TRUSTED_PROXIES", "").split(",")
                if item.strip()
            }
        except ValueError:
            raise RuntimeError("FRAUD_CASCADE_QML_TRUSTED_PROXIES requires IP addresses") from None

    def client(self, scope):
        peer = (scope.get("client") or ("local",))[0]
        if not self.proxies:
            return peer
        try:
            if ip_address(peer) not in self.proxies:
                return peer
        except ValueError:
            return peer
        chain = Headers(scope=scope).get("x-forwarded-for", "")
        if len(chain) <= 1024:
            # Walk from the trusted edge inward: only the rightmost untrusted
            # hop was appended by a proxy we trust. Invalid entries fail closed.
            for item in reversed(chain.split(",")):
                item = item.strip()
                if not item or "%" in item:
                    return peer
                try:
                    hop = ip_address(item)
                except ValueError:
                    return peer
                if hop not in self.proxies:
                    return str(hop)
        return peer

    @staticmethod
    def bucket(mapping, client):
        bucket = mapping.setdefault(client, deque())
        mapping.move_to_end(client)
        if len(mapping) > 1024:
            mapping.popitem(last=False)
        return bucket

    def audit_failure(self, scope):
        return not self._retry(self.failures, self.client(scope), self.audit_limit)

    def retry(self, scope, key):
        state = scope["app"].state
        identity = None
        provided = key.encode()
        for i, secret in enumerate([*state.keys.values(), state.admin]):
            if secret and secrets.compare_digest(provided, secret.encode()):
                if identity is None:
                    identity = i
        if identity is None:
            return self._retry(self.clients, self.client(scope), self.count)
        return self._retry(self.users, identity, self.count)

    def _retry(self, mapping, identity, limit):
        with self.lock:
            now = time.monotonic()
            if mapping is self.users:
                bucket = mapping.setdefault(identity, deque())
            else:
                bucket = self.bucket(mapping, identity)
            while bucket and bucket[0] <= now - self.window:
                bucket.popleft()
            if len(bucket) >= limit:
                return max(1, math.ceil(bucket[0] + self.window - now))
            bucket.append(now)
            return 0


class RequestControls:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = Headers(scope=scope)
        state = scope["app"].state
        rid = safe_id(
            headers, (*getattr(state, "keys", {}).values(), getattr(state, "admin", ""))
        )
        identity_token = request_id.set(rid)
        start = time.monotonic()
        status = 500
        scope.setdefault("state", {})["request_id"] = rid
        token = current.set(scope)
        started = False

        async def respond(message):
            nonlocal started, status
            if message["type"] == "http.response.start":
                started = True
                MutableHeaders(scope=message)["X-Request-ID"] = rid
                status = message["status"]
            await send(message)

        try:
            if scope["method"] == "POST" and scope["path"] in LIMITED:
                retry = scope["app"].state.quota.retry(
                    scope, headers.get("x-api-key", "")
                )
                if retry:
                    response = JSONResponse(
                        {"detail": "Too many requests"},
                        429,
                        {"Retry-After": str(retry)},
                    )
                    return await response(scope, receive, respond)
            await self.app(scope, receive, respond)
        except Exception as exc:
            report("request_failed", exc)
            if started:
                # Abort a partial stream without passing exception text to Uvicorn.
                raise RuntimeError("HTTP response interrupted") from None
            await JSONResponse({"detail": "Internal server error"}, 500)(
                scope, receive, respond
            )
        finally:
            try:
                route = endpoint(scope)
                state.metrics.request(route, status, time.monotonic() - start)
                access(api_log, scope["method"], route, status, start)
            finally:
                current.reset(token)
                request_id.reset(identity_token)


def configured_runs(root):
    try:
        choices = json.loads(os.getenv("FRAUD_CASCADE_QML_MODEL_RUNS", "{}"))
    except ValueError:
        raise RuntimeError("FRAUD_CASCADE_QML_MODEL_RUNS must be a JSON object") from None
    if not isinstance(choices, dict):
        raise RuntimeError("FRAUD_CASCADE_QML_MODEL_RUNS must map names to run directories")
    override = os.getenv("FRAUD_CASCADE_QML_RUN_ROOT")
    if override:
        try:
            choices["default"] = (
                (root.parent / override).resolve().relative_to(root).as_posix()
            )
        except ValueError:
            raise RuntimeError("FRAUD_CASCADE_QML_RUN_ROOT must be under runs/") from None
    for name, value in choices.items():
        if not name.strip() or not isinstance(value, str) or not value.strip():
            raise RuntimeError("FRAUD_CASCADE_QML_MODEL_RUNS requires nonempty names and paths")
        resolved = (root / value).resolve()
        if (
            resolved == root
            or not resolved.is_relative_to(root)
            or not (resolved / "complete.json").is_file()
        ):
            raise RuntimeError(
                f"FRAUD_CASCADE_QML_MODEL_RUNS entry {name!r} needs a completed run under runs/"
            )
    return choices


class Registries:
    """Publish a fully initialized replacement, then drain the old readers."""

    def __init__(self, state, factory):
        self.state = state
        self.factory = factory
        self.lock = threading.Lock()
        self.reloading = threading.Lock()
        self.readers = {}
        state.registry = factory()
        self.simulator = state.registry is None

    @contextmanager
    def borrow(self):
        with self.lock:
            registry = self.state.registry
            self.readers[registry] = self.readers.get(registry, 0) + 1
        try:
            yield registry
        finally:
            with self.lock:
                self.readers[registry] -= 1
                if not self.readers[registry]:
                    del self.readers[registry]
                    if registry is not None and registry is not self.state.registry:
                        registry.close()

    def replace(self, registry):
        with self.lock:
            old, self.state.registry = self.state.registry, registry
            self.simulator = registry is None
            if old is not None and old not in self.readers:
                old.close()


def initialize(app, keys, factory):
    # Uvicorn access records include the raw URL and query string.
    logging.getLogger("uvicorn.access").disabled = True
    state = app.state
    state.keys = keys
    state.admin = os.getenv(
        "FRAUD_CASCADE_QML_ADMIN_KEY", next(iter(keys.values())) if len(keys) == 1 else ""
    )
    if state.admin and len(state.admin) < 32:
        raise RuntimeError("FRAUD_CASCADE_QML_ADMIN_KEY requires at least 32 characters")
    state.quota = Quota()
    state.metrics = Metrics()
    state.models = Registries(state, factory)


def install(app, *, persistent=False):
    app.add_middleware(RequestControls)

    @app.exception_handler(RequestValidationError)
    async def invalid_input(request, exc):
        return JSONResponse(
            {
                "detail": [
                    {"loc": e["loc"], "type": e["type"], "msg": "Invalid input"}
                    for e in exc.errors()
                ]
            },
            status_code=422,
        )

    @app.get("/metrics")
    def metrics(request: Request, x_api_key: str = Header(default="")):
        state = request.app.state
        key = os.getenv("FRAUD_CASCADE_QML_METRICS_KEY", state.admin)
        if len(key) < 32 or not secrets.compare_digest(key.encode(), x_api_key.encode()):
            raise HTTPException(401, "Invalid or missing API key")
        return state.metrics.render(state)

    @app.get("/healthz")
    def live():
        return {"status": "ok"}

    @app.get("/readyz")
    def ready(request: Request):
        state = request.app.state
        try:
            with state.models.borrow() as registry:
                if registry is None and not state.models.simulator:
                    raise RuntimeError("Model registry unavailable")
                if registry is not None:
                    if not registry.choices:
                        raise RuntimeError("No models configured")
                    for name in registry.choices:
                        model = registry.get(name)
                        if not model.version:
                            raise RuntimeError("No model version")
                        if hasattr(model, "check_artifacts"):
                            model.check_artifacts()
                if persistent:
                    if registry is None or not state.worker.thread.is_alive():
                        raise RuntimeError("Scoring worker unavailable")
                    state.store.check_ready()
        except Exception as exc:
            report("readiness_failed", exc)
            raise HTTPException(503, "Service not ready") from None
        return {"status": "ready"}

    @app.post("/reload")
    def reload_models(request: Request, x_api_key: str = Header(default="")):
        state = request.app.state
        if not state.admin or not secrets.compare_digest(
            x_api_key.encode(), state.admin.encode()
        ):
            raise HTTPException(401, "Invalid or missing API key")
        models = state.models
        if not models.reloading.acquire(blocking=False):
            raise HTTPException(409, "Reload already in progress")
        try:
            models.replace(models.factory())
        except Exception as exc:
            report("reload_failed", exc)
            raise HTTPException(503, "Model reload failed") from None
        finally:
            models.reloading.release()
        return {"status": "reloaded"}
