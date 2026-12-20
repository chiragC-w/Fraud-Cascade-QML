from dataclasses import dataclass
from math import isfinite
from urllib.parse import urlsplit

import httpx
from django.conf import settings

from src.observability import request_id
from src.serve.explanations import METHOD, validated_effects
from src.service_errors import RateLimited, ServiceError, api_message


class InvalidTransaction(ServiceError):
    """Rejected inputs must be corrected before a case is created."""


@dataclass(frozen=True)
class Decision:
    score: float
    stage1: float
    low: float
    high: float
    threshold: float
    decision: str
    stage_used: str
    model_version: str
    latency_ms: float

    @property
    def in_band(self) -> bool:
        return self.low <= self.stage1 <= self.high


def request(path: str, payload: dict | None = None) -> dict:
    try:
        url = urlsplit(settings.API_URL)
        if url.port == 0:
            raise ServiceError(
                "Automation disabled or unavailable. Use the bank staff desk."
            )
        if (
            not url.hostname
            or url.username
            or url.password
            or url.query
            or url.fragment
        ):
            raise ValueError
        if path != "/health" and not settings.API_KEY:
            raise ServiceError(
                "STUDIO_API_KEY is missing. Set the same key in Django and FastAPI, then restart both services."
            )
        if path != "/health" and (
            not settings.API_KEY.isascii()
            or not settings.API_KEY.isprintable()
            or " " in settings.API_KEY
        ):
            raise ServiceError(
                "STUDIO_API_KEY contains invalid characters. Use a printable ASCII key without spaces or line breaks in both services."
            )
        local = url.hostname in {"localhost", "127.0.0.1", "::1"}
        if url.scheme != "https" and not (local and url.scheme == "http"):
            raise ServiceError("Use HTTPS or a local FastAPI address.")
        headers = {"X-API-Key": settings.API_KEY} if path != "/health" else {}
        if identity := request_id.get():
            headers["X-Request-ID"] = identity
        response = httpx.request(
            "POST" if payload else "GET",
            settings.API_URL.rstrip("/") + path,
            json=payload,
            headers=headers,
            timeout=httpx.Timeout(2, connect=4)
            if path == "/health"
            else 5
            if path in ("/explain", "/metadata")
            else 30,
            trust_env=False,
            follow_redirects=False,
        )
        response.raise_for_status()
        try:
            data = response.json()
        except (ValueError, RecursionError):
            data = None
        if isinstance(data, dict):
            return data
    except httpx.HTTPStatusError as exc:
        try:
            body = exc.response.json()
        except (ValueError, RecursionError):
            body = None
        status_code = exc.response.status_code
        if status_code == 429:
            delay = exc.response.headers.get("Retry-After", "")
            if delay.isascii() and delay.isdecimal() and len(delay) <= 4:
                raise RateLimited(max(1, min(3600, int(delay)))) from None
        error = InvalidTransaction if status_code == 422 else ServiceError
        raise error(api_message(status_code, body)) from None
    except httpx.TimeoutException:
        raise ServiceError(
            "FastAPI timed out. Check the service is running at FRAUD_CASCADE_QML_API_URL and retry."
        ) from None
    except httpx.RequestError:
        raise ServiceError(
            "FastAPI offline. Start FastAPI, check FRAUD_CASCADE_QML_API_URL and retry."
        ) from None
    except (ValueError, httpx.InvalidURL):
        raise ServiceError(
            "Check FRAUD_CASCADE_QML_API_URL and use a valid STUDIO_API_KEY without spaces or line breaks."
        ) from None
    raise ServiceError(
        "Expected JSON. Check FRAUD_CASCADE_QML_API_URL points to the studio FastAPI service."
    )


def status(manifest: str | None) -> tuple[bool, str]:
    try:
        if request("/health").get("status") != "ok":
            return False, "Health check failed. Restart FastAPI and retry."
    except ServiceError as exc:
        return False, str(exc)
    try:
        version = request("/metadata").get("model_version")
        if not version or not manifest:
            return (
                True,
                "Unconfirmed. Check results.json and the selected model run with python run_desktop.py doctor.",
            )
        return True, "Verified" if version == manifest else "Run mismatch"
    except ServiceError as exc:
        return True, str(exc)


def score(payload: dict) -> Decision:
    try:
        result = Decision(**request("/score", payload))
        values = (
            result.stage1,
            result.score,
            result.low,
            result.high,
            result.threshold,
        )
        if (
            all(type(x) in (int, float) and 0 <= x <= 1 for x in values)
            and result.low <= result.high
            and isfinite(result.latency_ms)
            and result.decision in ("review", "legitimate")
            and result.stage_used
            in (
                "classical",
                "quantum",
                "drift_fallback",
                "quantum_busy_fallback",
                "quantum_fallback",
            )
            and isinstance(result.model_version, str)
            and result.model_version
        ):
            return result
    except (TypeError, ValueError):
        pass
    raise ServiceError(
        "Incomplete or invalid scoring response. Check the studio API version and retry with a sample."
    )


def explain(payload: dict, result: dict) -> list[dict]:
    try:
        response = request("/explain", payload)
        if (
            response.get("method") == METHOD
            and response["model_version"] == result["model_version"]
            and type(response["stage1"]) in (float, int)
            and response["stage1"] == result["stage1"]
        ):
            return validated_effects(response["effects"])
    except (ServiceError, KeyError, TypeError, ValueError):
        pass
    return []
