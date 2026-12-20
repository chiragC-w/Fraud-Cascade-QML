"""Shared, allowlisted JSON events. No framework or ML dependencies."""

import json
import logging
import os
import re
import time
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone

request_id = ContextVar("fraud_cascade_qml_request_id", default=None)
METHODS = {"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "TRACE"}


def _logger(name):
    log = logging.getLogger(name)
    log.setLevel(logging.INFO)
    if not log.handlers:
        log.addHandler(logging.StreamHandler())  # stderr, including successful requests
    return log


api_log = _logger("fraud_cascade_qml.service")
portal_log = _logger("fraud_cascade_qml.portal")


def safe_id(headers, secrets=()):
    value = headers.get("X-Request-ID", "")
    if re.fullmatch(r"[a-zA-Z0-9_.:-]{1,96}", value):
        # Never reflect credentials accidentally copied into a correlation header.
        protected = [
            *secrets,
            headers.get("X-API-Key"),
            headers.get("Authorization", "").split(" ")[-1],
            os.getenv("STUDIO_API_KEY"),
            os.getenv("FRAUD_CASCADE_QML_ADMIN_KEY"),
            os.getenv("FRAUD_CASCADE_QML_METRICS_KEY"),
            os.getenv("DJANGO_SECRET_KEY"),
        ]
        try:
            keys = json.loads(os.getenv("FRAUD_CASCADE_QML_API_KEYS", "{}"))
            if isinstance(keys, dict):
                protected.extend(keys.values())
        except ValueError:
            pass
        if not any(isinstance(key, str) and key and key in value for key in protected):
            return value
    return uuid.uuid4().hex


@contextmanager
def correlated(identity):
    token = request_id.set(identity)
    try:
        yield
    finally:
        request_id.reset(token)


def emit(
    log,
    event,
    *,
    method=None,
    endpoint=None,
    status=None,
    start=None,
    exc=None,
    job_id=None,
    level=logging.WARNING,
):
    record = {
        "timestamp": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "level": logging.getLevelName(level),
        "logger": log.name,
        "message": event,
        "event": event,
        "request_id": request_id.get(),
    }
    if method:
        record["method"] = method if method in METHODS else "OTHER"
    if endpoint:
        record["endpoint"] = endpoint
    if status is not None:
        record["status"] = status
    if start is not None:
        record["duration_ms"] = round((time.monotonic() - start) * 1000, 3)
    if exc is not None:
        record["error_type"] = type(exc).__name__
    if job_id and re.fullmatch(r"[0-9a-f]{32,64}", job_id):
        record["job_id"] = job_id
    log.log(level, json.dumps(record, separators=(",", ":")))


def access(log, method, endpoint, status, start):
    emit(
        log,
        "http_error" if status >= 400 else "request_completed",
        method=method,
        endpoint=endpoint,
        status=status,
        start=start,
        level=logging.ERROR
        if status >= 500
        else logging.WARNING
        if status >= 400
        else logging.INFO,
    )


class RequestMiddleware:
    """Outermost Django middleware, including security and CSRF responses."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        from django.conf import settings

        start = time.monotonic()
        identity = safe_id(request.headers, (settings.SECRET_KEY, settings.API_KEY))
        request.request_id = identity
        with correlated(identity):
            status = 500
            try:
                response = self.get_response(request)
                response["X-Request-ID"] = identity
                status = response.status_code
                return response
            finally:
                route = getattr(request.resolver_match, "route", None)
                endpoint = "/" + route if route is not None else "unmatched"
                access(portal_log, request.method, endpoint, status, start)


class DjangoErrorHandler(logging.Handler):
    """Replace Django messages that may include raw paths, bodies or tracebacks."""

    def emit(self, record):
        if record.levelno < logging.ERROR:
            return
        req = getattr(record, "request", None)
        with correlated(getattr(req, "request_id", request_id.get())):
            emit(
                portal_log,
                "django_error",
                level=logging.ERROR,
                status=getattr(record, "status_code", None),
                exc=record.exc_info[1] if record.exc_info else None,
            )
