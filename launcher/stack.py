"""Compose processes share loopback and a private, runtime-only API credential."""

import argparse
import json
import os
import secrets
import signal
import tempfile
from pathlib import Path
from urllib.request import ProxyHandler, Request, build_opener

AUTH = Path(__file__).resolve().parents[1] / "auth"
API = "http://127.0.0.1:8000"
PORTAL = "http://127.0.0.1:8001"


def credential(directory: Path, *, create: bool) -> str:
    """Only the API can initialize the volume. Never replace an existing key."""
    path = directory / "studio.key"
    if create and not path.exists():
        with tempfile.NamedTemporaryFile(dir=directory, delete=False) as temp:
            temp.write(secrets.token_hex(32).encode("ascii"))
        try:
            os.link(temp.name, path)
        except FileExistsError:
            pass
        finally:
            Path(temp.name).unlink()
    key = path.read_text(encoding="ascii")
    if len(key) != 64 or any(c not in "0123456789abcdef" for c in key):
        raise RuntimeError("Invalid API credential. Check the credentials volume.")
    return key


def check(role: str, key: str) -> None:
    client = build_opener(ProxyHandler({}))
    if role == "check-api":
        with client.open(API + "/readyz", timeout=2) as response:
            if json.load(response).get("status") != "ready":
                raise RuntimeError("API is not ready")
        request = Request(API + "/metadata", headers={"X-API-Key": key})
        with client.open(request, timeout=6) as response:
            if not json.load(response).get("model_version"):
                raise RuntimeError("No verified scoring version")
    else:
        with client.open(PORTAL + "/ready/", timeout=2) as response:
            if not json.load(response).get("instance"):
                raise RuntimeError("Portal is not ready")
        with client.open(API + "/health", timeout=2) as response:
            if json.load(response).get("status") != "ok":
                raise RuntimeError("API is not ready")


def portal() -> None:
    from django.contrib.staticfiles.handlers import StaticFilesHandler
    from django.core.wsgi import get_wsgi_application
    from waitress import create_server

    os.environ.update(
        DJANGO_SETTINGS_MODULE="app.portal.settings",
        DJANGO_DEBUG="0",
        FRAUD_CASCADE_QML_API_URL=API,
        DESK_INSTANCE=secrets.token_hex(16),
    )
    app = StaticFilesHandler(get_wsgi_application())
    from services.workspace import store

    from desk.jobs import shutting_down

    store()  # Open the workspace and recover interrupted jobs before readiness.
    server = create_server(
        app,
        host="0.0.0.0",  # Container listener, Compose publishes on loopback.  # nosec B104
        port=8001,
        # Waitress strips proxy headers. The trusted edge serves HTTPS only.
        url_scheme="https" if os.getenv("DJANGO_TRUST_PROXY_HTTPS") == "1" else "http",
        threads=8,
        max_request_body_size=12_000_000,
    )
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        server.run()
    finally:
        shutting_down.set()
        server.close()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("role", choices=("api", "portal", "check-api", "check-portal"))
    role = parser.parse_args().role
    key = credential(AUTH, create=role == "api")
    if role.startswith("check-"):
        check(role, key)
        return
    os.environ["STUDIO_API_KEY"] = key
    if role == "api":
        import uvicorn

        uvicorn.run(
            "studio_api:app",
            host="127.0.0.1",
            port=8000,
            proxy_headers=False,
            access_log=False,
            ws="none",
        )
    else:
        portal()


if __name__ == "__main__":
    main()
