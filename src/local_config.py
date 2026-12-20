"""Shared, dependency-free configuration for local app entry points only."""

import json
import os
import re
import secrets
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KEYS = {
    "FRAUD_CASCADE_QML_REQUIRE_SECRETS",
    "FRAUD_CASCADE_QML_ALLOW_REMOTE_PORTAL",
    "FRAUD_CASCADE_QML_ALLOW_MULTI_WORKER",
    "FRAUD_CASCADE_QML_TRUSTED_PROXIES",
    "FRAUD_CASCADE_QML_AUTH_AUDIT_LIMIT",
    "FRAUD_CASCADE_QML_AUDIT_RETENTION_DAYS",
    "FRAUD_CASCADE_QML_ADMIN_KEY",
    "FRAUD_CASCADE_QML_RATE_LIMIT",
    "FRAUD_CASCADE_QML_API_URL",
    "FRAUD_CASCADE_QML_API_KEYS",
    "FRAUD_CASCADE_QML_UI_PRINCIPAL",
    "FRAUD_CASCADE_QML_MODEL_RUNS",
    "FRAUD_CASCADE_QML_RUN_ROOT",
    "FRAUD_CASCADE_QML_STORAGE",
    "STUDIO_API_KEY",
    "DJANGO_DEBUG",
    "DJANGO_SECRET_KEY",
    "DJANGO_ALLOWED_HOSTS",
    "DESK_AMOUNT_LIMIT",
    "DESK_FEATURE_LIMIT",
    "DESK_PRACTICE",
    "DESK_DEMO",
}


CREDENTIALS = Path("service-data/desktop/.credentials.env")


def enabled(name, env=None):
    env = os.environ if env is None else env
    return env.get(name, "").strip().lower() in {"1", "true", "yes"}


def require_single_worker():
    if enabled("FRAUD_CASCADE_QML_ALLOW_MULTI_WORKER"):
        return
    for name in ("WEB_CONCURRENCY", "UVICORN_WORKERS"):
        try:
            workers = int(os.getenv(name, "1"))
        except ValueError:
            continue
        if workers > 1:
            raise RuntimeError(
                f"Set {name}=1. The in-memory rate limiter, single scoring worker "
                "and preview cache require one process."
            )


def workspace_db(root=ROOT):
    name = (
        "practice.sqlite3" if os.getenv("DESK_PRACTICE") == "1" else "workspace.sqlite3"
    )
    return root / "service-data/desktop" / name


def _parse_env(path, text, env, *, private=False):
    for number, line in enumerate(text.splitlines(), 1):
        line = line.strip().removeprefix("export ").strip()
        if not line or line.startswith("#"):
            continue
        name, sep, value = line.partition("=")
        name = name.strip()
        if private and (name not in KEYS or name in env):
            raise ValueError("Invalid or duplicate credential field")
        if name not in KEYS or name in env:
            continue
        value = value.strip()
        if value.startswith(("'", '"')):
            match = re.fullmatch(r"""(['"])(.*)\1(?:\s+#.*)?""", value)
            if not match:
                raise ValueError(f"Invalid quotes in {path.name} line {number}.")
            value = match[2]
        else:
            value = re.split(r"\s+#", value, maxsplit=1)[0].rstrip()
        if not sep:
            raise ValueError(f"Expected KEY=value in {path.name} line {number}.")
        if private and not value:
            raise ValueError("Empty credential field")
        if value:
            env[name] = value


def _credentials(path):
    """Validate the private file independently of any higher-priority overrides."""
    values = {}
    try:
        raw = path.read_bytes()
        _parse_env(path, raw.decode("utf-8-sig"), values, private=True)
        owners = json.loads(values["FRAUD_CASCADE_QML_API_KEYS"])
        if (
            not isinstance(owners, dict)
            or not owners
            or not all(k.strip() for k in owners)
        ):
            raise ValueError
        keys = [values["STUDIO_API_KEY"], *owners.values()]
        if "DJANGO_SECRET_KEY" in values:
            keys.append(values["DJANGO_SECRET_KEY"])
        if "FRAUD_CASCADE_QML_ADMIN_KEY" in values:
            keys.append(values["FRAUD_CASCADE_QML_ADMIN_KEY"])
        if not all(
            isinstance(k, str) and len(k.strip()) >= 32 and k.isprintable()
            for k in keys
        ):
            raise ValueError
        if len(set(owners.values())) != len(owners):
            raise ValueError
    except (KeyError, OSError, ValueError, RecursionError):
        raise ValueError(
            f"Invalid or unreadable {CREDENTIALS}. Restore a trusted copy with valid "
            "STUDIO_API_KEY and FRAUD_CASCADE_QML_API_KEYS entries and keys of at least 32 characters. "
            "For fresh local credentials, move the file aside and rerun setup."
        ) from None
    return raw, values


def load_env(root=ROOT, env=None):
    """Shell > .env > generated local credentials. Never evaluate shell expressions."""
    env = os.environ if env is None else env
    public = root / ".env"
    if public.is_file():
        _parse_env(public, public.read_text(encoding="utf-8-sig"), env)
    private = root / CREDENTIALS
    if private.exists():
        _, values = _credentials(private)
        for name, value in values.items():
            if name == "DJANGO_SECRET_KEY" and enabled("FRAUD_CASCADE_QML_REQUIRE_SECRETS", env):
                continue
            env.setdefault(name, value)
    env.setdefault("FRAUD_CASCADE_QML_API_URL", "http://127.0.0.1:8000")
    if "FRAUD_CASCADE_QML_UI_PRINCIPAL" not in env:
        try:
            owners = json.loads(env.get("FRAUD_CASCADE_QML_API_KEYS", "{}"))
        except (ValueError, TypeError):
            owners = None
        if isinstance(owners, dict) and len(owners) == 1:
            env["FRAUD_CASCADE_QML_UI_PRINCIPAL"] = next(iter(owners))
        elif not owners:
            env["FRAUD_CASCADE_QML_UI_PRINCIPAL"] = "analyst"
    if not env.get("FRAUD_CASCADE_QML_RUN_ROOT"):
        env.setdefault("FRAUD_CASCADE_QML_MODEL_RUNS", '{"default":"demo"}')


def ensure_env(root=ROOT):
    """Install only public defaults. Never copy exported keys into the file."""
    path = root / ".env"
    if path.exists():
        return
    template = (root / ".env.example").read_text(encoding="utf-8-sig")
    # Older installations generated a single key owned by "local". Preserve
    # account identity and let the existing single-key resolver choose it.
    if (root / CREDENTIALS).exists() or os.getenv("FRAUD_CASCADE_QML_API_KEYS"):
        template = template.replace(
            "FRAUD_CASCADE_QML_UI_PRINCIPAL=analyst", "# FRAUD_CASCADE_QML_UI_PRINCIPAL=analyst"
        )
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        return
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
        stream.write(template)


def ensure_credentials(root=ROOT, *, principal="analyst"):
    """Create the local key set or add only the missing legacy signing key."""
    path = root / CREDENTIALS
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and "DJANGO_SECRET_KEY" in _credentials(path)[1]:
        return

    # Serialize writers and publish only complete, owner-private files.
    pending = path.with_name(".credentials.env.tmp")
    try:
        fd = os.open(pending, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        raise RuntimeError(
            "Credential setup in progress. Retry after setup finishes or inspect "
            "service-data/desktop/.credentials.env.tmp if setup was interrupted."
        ) from None
    try:
        with os.fdopen(fd, "wb") as stream:
            if path.exists():
                raw, values = _credentials(path)
                if "DJANGO_SECRET_KEY" in values:
                    return
                stream.write(raw)
                if not raw.endswith(b"\n"):
                    stream.write(b"\n")
            else:
                owners = json.dumps({principal: secrets.token_hex(32)})
                stream.write(f"STUDIO_API_KEY={secrets.token_hex(32)}\n".encode())
                stream.write(f"FRAUD_CASCADE_QML_API_KEYS={owners}\n".encode())
            stream.write(f"DJANGO_SECRET_KEY={secrets.token_urlsafe(48)}\n".encode())
        _credentials(pending)
        os.replace(pending, path)
    finally:
        pending.unlink(missing_ok=True)


def selected_run(root=ROOT, env=None):
    """Return a completed run under runs/, or None for the labeled simulator."""
    env = os.environ if env is None else env
    if env.get("DESK_DEMO") == "1":
        return None
    runs = (root / "runs").resolve()
    if env.get("FRAUD_CASCADE_QML_RUN_ROOT"):
        path = (root / env["FRAUD_CASCADE_QML_RUN_ROOT"]).resolve()
    else:
        try:
            choices = json.loads(env.get("FRAUD_CASCADE_QML_MODEL_RUNS") or "{}")
            if not isinstance(choices, dict):
                raise TypeError
            name = choices.get("default", "demo")
            if not isinstance(name, str) or not name:
                raise ValueError
        except (ValueError, TypeError):
            raise ValueError(
                'Use FRAUD_CASCADE_QML_MODEL_RUNS={"default":"demo"} or a completed run ID.'
            ) from None
        path = (runs / name).resolve()
        if name == "demo" and not path.exists():
            return None
    if (
        path == runs
        or not path.is_relative_to(runs)
        or not (path / "complete.json").is_file()
    ):
        raise ValueError(
            "Configured run is incomplete or outside runs/. Check FRAUD_CASCADE_QML_RUN_ROOT and FRAUD_CASCADE_QML_MODEL_RUNS."
        )
    return path
