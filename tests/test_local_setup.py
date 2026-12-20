"""Bootstrap tests use temporary directories and no training or private data."""

import json
import socket
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest

from launcher import setup
from launcher.backend import bind_loopback
from src.local_config import ensure_credentials, ensure_env, load_env, selected_run


def test_dotenv_shell_priority_and_json(tmp_path):
    (tmp_path / ".env").write_text(
        "FRAUD_CASCADE_QML_API_URL=http://localhost:9001\n"
        "export FRAUD_CASCADE_QML_UI_PRINCIPAL='staff' # local\n"
        """FRAUD_CASCADE_QML_MODEL_RUNS='{"default":"custom"}'\n"""
        "DJANGO_SECRET_KEY=abc#123\nPATH=ignored\n",
        encoding="utf-8-sig",
    )
    env = {"FRAUD_CASCADE_QML_API_URL": "http://localhost:8123"}
    load_env(tmp_path, env)
    assert env["FRAUD_CASCADE_QML_API_URL"] == "http://localhost:8123"
    assert env["FRAUD_CASCADE_QML_UI_PRINCIPAL"] == "staff"
    assert json.loads(env["FRAUD_CASCADE_QML_MODEL_RUNS"]) == {"default": "custom"}
    assert env["DJANGO_SECRET_KEY"] == "abc#123"
    assert "PATH" not in env


def test_bad_config_never_prints_secret(tmp_path):
    (tmp_path / ".env").write_text("STUDIO_API_KEY='sensitive")
    with pytest.raises(ValueError) as error:
        load_env(tmp_path, {})
    assert "sensitive" not in str(error.value)


def test_demo_defaults_are_local_and_keys_are_stable(tmp_path):
    env = {}
    load_env(tmp_path, env)
    assert env["FRAUD_CASCADE_QML_API_URL"] == "http://127.0.0.1:8000"
    assert json.loads(env["FRAUD_CASCADE_QML_MODEL_RUNS"]) == {"default": "demo"}
    assert selected_run(tmp_path, env) is None
    ensure_credentials(tmp_path)
    load_env(tmp_path, env)
    ensure_credentials(tmp_path)
    other = {}
    load_env(tmp_path, other)
    assert env == other
    assert len(env["DJANGO_SECRET_KEY"]) >= 32
    assert env["DJANGO_SECRET_KEY"] != env["STUDIO_API_KEY"]
    assert len(env["STUDIO_API_KEY"]) >= 32
    assert env["STUDIO_API_KEY"] != json.loads(env["FRAUD_CASCADE_QML_API_KEYS"])["analyst"]
    (tmp_path / ".env").write_text("STUDIO_API_KEY=" + ("z" * 64))
    env = {}
    load_env(tmp_path, env)
    assert env["STUDIO_API_KEY"] == "z" * 64


def test_completed_demo_selected_and_explicit_run_wins(tmp_path):
    for name in ["demo", "real/stratified"]:
        run = tmp_path / "runs" / name
        run.mkdir(parents=True)
        (run / "complete.json").write_text("{}")
    assert selected_run(tmp_path, {}) == tmp_path / "runs/demo"
    assert selected_run(tmp_path, {"FRAUD_CASCADE_QML_RUN_ROOT": "runs/real/stratified"}) == run
    assert selected_run(tmp_path, {"DESK_DEMO": "1"}) is None


@pytest.mark.parametrize(
    "mapping", ["invalid", "[]", '{"default":"../escape"}', '{"default":"unknown"}']
)
def test_invalid_run_configuration_fails_closed(tmp_path, mapping):
    with pytest.raises(ValueError):
        selected_run(tmp_path, {"FRAUD_CASCADE_QML_MODEL_RUNS": mapping})


@pytest.mark.parametrize("minor", [11, 12, 13, 14])
def test_python_validation(minor, capsys):
    setup.validate_python((3, minor, 0))
    assert ("Warning" in capsys.readouterr().err) == (minor != 13)
    with pytest.raises(RuntimeError, match="3.11"):
        setup.validate_python((3, 10))


def test_setup_env_is_private_and_preserves_overrides(tmp_path, monkeypatch):
    monkeypatch.delenv("FRAUD_CASCADE_QML_API_KEYS", raising=False)
    template = (Path(__file__).resolve().parents[1] / ".env.example").read_text()
    (tmp_path / ".env.example").write_text(template)
    ensure_env(tmp_path)
    local = tmp_path / ".env"
    assert local.read_text() == template
    ensure_credentials(tmp_path)
    env = {}
    load_env(tmp_path, env)
    assert env["FRAUD_CASCADE_QML_UI_PRINCIPAL"] == "analyst"
    assert set(json.loads(env["FRAUD_CASCADE_QML_API_KEYS"])) == {"analyst"}
    assert env["STUDIO_API_KEY"] not in local.read_text()
    assert env["FRAUD_CASCADE_QML_API_URL"] == "http://127.0.0.1:8000"
    assert json.loads(env["FRAUD_CASCADE_QML_MODEL_RUNS"]) == {"default": "demo"}
    local.write_text("FRAUD_CASCADE_QML_UI_PRINCIPAL=previous")
    ensure_env(tmp_path)
    assert local.read_text() == "FRAUD_CASCADE_QML_UI_PRINCIPAL=previous"
    explicit = {"FRAUD_CASCADE_QML_UI_PRINCIPAL": "shell", "STUDIO_API_KEY": "secret"}
    load_env(tmp_path, explicit)
    assert explicit["FRAUD_CASCADE_QML_UI_PRINCIPAL"] == "shell"
    assert explicit["STUDIO_API_KEY"] == "secret"


def test_existing_key_owner_survives_env_creation(tmp_path):
    (tmp_path / ".env.example").write_text("FRAUD_CASCADE_QML_UI_PRINCIPAL=analyst")
    ensure_credentials(tmp_path, principal="local")
    ensure_env(tmp_path)
    env = {}
    load_env(tmp_path, env)
    assert env["FRAUD_CASCADE_QML_UI_PRINCIPAL"] == "local"
    assert env["FRAUD_CASCADE_QML_UI_PRINCIPAL"] in json.loads(env["FRAUD_CASCADE_QML_API_KEYS"])


@patch("launcher.setup.call")
def test_incomplete_demo_is_never_overwritten(call, tmp_path):
    path = tmp_path / "runs/demo"
    path.mkdir(parents=True)
    marker = path / "keep"
    marker.write_text("unchanged")
    with pytest.raises(RuntimeError, match="incomplete"):
        setup.ensure_demo(tmp_path)
    call.assert_not_called()
    assert marker.read_text() == "unchanged"


@patch("launcher.setup.call")
def test_setup_creates_once_and_rechecks_evidence(call, tmp_path):
    def create(command):
        assert command[-4:] == ["--run-id", "demo", "--synthetic", "--smoke"]
        path = tmp_path / "runs/demo"
        path.mkdir(parents=True)
        (path / "complete.json").write_text('{"profile":"synthetic-smoke"}')

    call.side_effect = create
    with patch("launcher.setup.inspect_run", return_value="SYNTHETIC") as verify:
        setup.ensure_demo(tmp_path)
        setup.ensure_demo(tmp_path)
        assert verify.call_count == 2
    call.assert_called_once()


def test_port_collision_uses_different_loopback_port():
    with socket.socket() as busy, socket.socket() as service:
        busy.bind(("127.0.0.1", 0))
        busy.listen()
        bind_loopback(service, busy.getsockname()[1])
        assert service.getsockname()[0] == "127.0.0.1"
        assert service.getsockname()[1] != busy.getsockname()[1]


def test_app_launch_opens_managed_portal(monkeypatch, tmp_path):
    import sys

    from app import launch

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["app.launch"])
    with (
        patch.object(launch.subprocess, "call", return_value=0) as start,
        pytest.raises(SystemExit) as result,
    ):
        launch.main()
    assert result.value.code == 0
    entry = Path(launch.__file__).resolve().parents[1] / "run_desktop.py"
    start.assert_called_once_with([sys.executable, str(entry), "start"])


def test_hash_lock_profiles_and_audit():
    from launcher.dependencies import LOCK, audit_pins, portal_lock

    text = LOCK.read_text(encoding="utf8")
    all_pins = set(audit_pins(text))
    desktop = set(audit_pins(portal_lock(text)))
    assert desktop < all_pins
    assert any(pin.startswith("django==") for pin in desktop)
    assert any(pin.startswith("pywebview==") for pin in desktop)
    assert not any(pin.startswith("torch==") for pin in desktop)
    assert sum(pin.startswith("torch==") for pin in all_pins) == 1
    assert sum(pin.startswith("numpy==") for pin in all_pins) >= 2
    with pytest.raises(ValueError):
        audit_pins("numpy==1.0")
    with pytest.raises(ValueError):
        audit_pins("numpy==1.0 --hash=sha256:bad")


def test_every_platform_pin_is_audited_even_after_failure(monkeypatch):
    from launcher import dependencies

    seen = []

    def run(command, check):
        seen.extend(Path(command[-1]).read_text().splitlines())
        return subprocess.CompletedProcess(command, int(len(seen) == 1))

    monkeypatch.setattr(dependencies.subprocess, "run", run)
    digest = "a" * 64
    text = f"demo==1 --hash=sha256:{digest}\ndemo==2 --hash=sha256:{digest}"
    assert dependencies.audit(text) == 1
    assert seen == ["demo==1", "demo==2"]


def test_legacy_credentials_gain_only_a_stable_signing_key(tmp_path):
    path = tmp_path / "service-data/desktop/.credentials.env"
    path.parent.mkdir(parents=True)
    legacy = (
        "STUDIO_API_KEY="
        + "s" * 32
        + "\nFRAUD_CASCADE_QML_API_KEYS="
        + json.dumps({"original": "a" * 32})
    ).encode()
    path.write_bytes(legacy)
    ensure_credentials(tmp_path)
    upgraded = path.read_bytes()
    assert upgraded.startswith(legacy + b"\nDJANGO_SECRET_KEY=")
    first = {}
    load_env(tmp_path, first)
    assert first["FRAUD_CASCADE_QML_UI_PRINCIPAL"] == "original"
    assert len(first["DJANGO_SECRET_KEY"]) >= 32
    ensure_credentials(tmp_path)
    again = {}
    load_env(tmp_path, again)
    assert path.read_bytes() == upgraded
    assert first == again
    override = {"DJANGO_SECRET_KEY": "z" * 48}
    load_env(tmp_path, override)
    assert override["DJANGO_SECRET_KEY"] == "z" * 48


@pytest.mark.parametrize(
    "bad",
    [
        b"",
        b"# only a comment",
        b"invalid",
        b"\xff\xfe",
        b"STUDIO_API_KEY=secret",
        b"FRAUD_CASCADE_QML_API_KEYS=not-json",
        b"FRAUD_CASCADE_QML_API_KEYS={}",
        b'FRAUD_CASCADE_QML_API_KEYS={"a":42}',
        b'FRAUD_CASCADE_QML_API_KEYS={"a":"secret"}',
        b"DJANGO_SECRET_KEY=secret",
        b"DJANGO_SECRET_KEY=",
        b"DJANGO_SECRET_KEY='unterminated",
        b"duplicate",
        b"malformed",
    ],
)
def test_bad_private_file_is_rejected_without_leaking_or_replacing_it(tmp_path, bad):
    path = tmp_path / "service-data/desktop/.credentials.env"
    path.parent.mkdir(parents=True)
    if b"=" in bad or bad in {b"duplicate", b"malformed"}:
        values = {
            b"STUDIO_API_KEY": b"s" * 32,
            b"FRAUD_CASCADE_QML_API_KEYS": json.dumps({"a": "k" * 32}).encode(),
            b"DJANGO_SECRET_KEY": b"d" * 32,
        }
        name, sep, value = bad.partition(b"=")
        if sep:
            values[name] = value
        lines = [k + b"=" + v for k, v in values.items()]
        if bad == b"duplicate":
            lines.append(lines[0])
        if bad == b"malformed":
            lines.append(b"unexpected text")
        bad = b"\n".join(lines)
    path.write_bytes(bad)
    for read in (lambda: ensure_credentials(tmp_path), lambda: load_env(tmp_path, {})):
        with pytest.raises(
            ValueError, match=r"credentials[.]env.*rerun setup"
        ) as error:
            read()
        assert "secret" not in str(error.value)
        assert "s" * 32 not in str(error.value)
        assert path.read_bytes() == bad
