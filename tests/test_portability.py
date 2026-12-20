"""Portable launcher safety and container invariants."""

import asyncio
import json
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import Mock

import pytest
import yaml

from launcher import health, smoke
from launcher.integrity import read_baseline, snapshot, tree_digest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("broken", [False, True])
def test_frozen_model_is_loaded_before_readiness(monkeypatch, broken, tmp_path):
    import studio_api
    from src.serve import registry

    monkeypatch.setattr(studio_api, "workspace_db", lambda: tmp_path / "desk.sqlite3")
    model_registry = Mock()
    if broken:
        model_registry.get.side_effect = ValueError("Invalid manifest")
    monkeypatch.setenv("STUDIO_API_KEY", "x" * 32)
    monkeypatch.setenv("FRAUD_CASCADE_QML_MODEL_RUNS", "{}")
    monkeypatch.setattr(studio_api, "selected_run", lambda: ROOT / "runs/demo")
    monkeypatch.setattr(registry, "ModelRegistry", Mock(return_value=model_registry))

    async def start():
        async with studio_api.lifespan(Mock()):
            assert not broken
            model_registry.get.assert_called_once_with("default")

    if broken:
        with pytest.raises(ValueError, match="Invalid manifest"):
            asyncio.run(start())
    else:
        asyncio.run(start())
    model_registry.close.assert_called_once_with()


def test_container_health_requires_both_services(tmp_path, monkeypatch):
    file = tmp_path / "state.json"
    monkeypatch.setattr(health, "STATE", file)
    assert not health.healthy()
    file.write_text(
        json.dumps(
            {
                "url": "http://127.0.0.1:8001",
                "api": "http://127.0.0.1:8000",
                "instance": "expected",
            }
        )
    )
    probe = Mock(side_effect=[True, False, True, True])
    monkeypatch.setattr(health, "probe", probe)
    assert not health.healthy()
    probe.assert_called_with("http://127.0.0.1:8000/health", "expected")
    assert health.healthy()


def test_smoke_refuses_nonpractice_or_real_data(monkeypatch):
    with pytest.raises(RuntimeError, match="loopback"):
        smoke.exercise("https://example.org", False)
    for page in (
        b"Demo / Synthetic Data",
        b"Practice workspace Real ULB Data",
        b"Practice workspace Real ULB Data Demo / Synthetic Data",
    ):
        browser = Mock()
        response = Mock()
        response.read.side_effect = [b'{"instance":"local"}', page]
        browser.open.return_value = nullcontext(response)
        monkeypatch.setattr(smoke, "build_opener", Mock(return_value=browser))
        with pytest.raises(RuntimeError, match="Refusing"):
            smoke.exercise("http://127.0.0.1:8001", False)
        assert all(call.args[1] is None for call in browser.open.call_args_list)


@pytest.mark.parametrize("encoding", ["ascii", "utf-8-sig", "utf-16"])
def test_shell_redirected_baseline(tmp_path, encoding):
    path = tmp_path / "frozen.sha256"
    path.write_bytes(("a" * 64 + "\r\n").encode(encoding))
    assert read_baseline(path) == "a" * 64


def test_snapshot_detects_additions_and_changes(tmp_path):
    marker = tmp_path / "complete.json"
    marker.write_text("{}")
    first = tree_digest(tmp_path)
    marker.write_text("changed")
    second = tree_digest(tmp_path)
    assert second != first
    (tmp_path / "extra").touch()
    assert tree_digest(tmp_path) != second


def test_snapshot_covers_nested_runs_but_ignores_practice_records(tmp_path):
    folders = ("runs", "reports", "data")
    report = tmp_path / "runs" / "experiment" / "split" / "results.json"
    report.parent.mkdir(parents=True)
    report.write_text("{}")
    before = snapshot(tmp_path, folders)
    (tmp_path / "service-data").mkdir()
    (tmp_path / "service-data" / "practice.sqlite3").touch()
    assert snapshot(tmp_path, folders) == before
    report.unlink()
    assert snapshot(tmp_path, folders) != before


def test_compose_exposes_only_the_practice_portal():
    services = yaml.safe_load((ROOT / "docker-compose.yml").read_text())["services"]
    api, portal = services["api"], services["portal"]
    for service in (api, portal):
        assert service["build"]["target"] == "simulator"
        assert service["user"] == "10001:10001"
        assert service["read_only"] and service["cap_drop"] == ["ALL"]
        assert "runs:/app/runs:ro" in service["volumes"]
        assert "STUDIO_API_KEY" not in service.get("environment", {})
        assert service["healthcheck"]["test"][-1] == "check-" + service["command"][0]
    assert api["ports"] == ["127.0.0.1:${FRAUD_CASCADE_QML_PORT:-8001}:8001"]
    assert "ports" not in portal and portal["network_mode"] == "service:api"
    assert portal["depends_on"]["api"]["condition"] == "service_healthy"
    assert portal["environment"]["DESK_PRACTICE"] == "1"
    assert "workspace:/app/service-data/desktop" in portal["volumes"]
    assert "explanation-cache:/app/service-data/desktop" in api["volumes"]
    assert "workspace:/app/service-data/desktop" not in api["volumes"]
    assert "credentials:/app/auth:ro" in portal["volumes"]
    assert b"\r" not in (ROOT / "setup.sh").read_bytes()


def test_frozen_override_only_mounts_existing_read_only_run():
    config = yaml.safe_load((ROOT / "docker-compose.frozen.yml").read_text())
    for service in config["services"].values():
        (mount,) = service["volumes"]
        assert mount["read_only"] and not mount["bind"]["create_host_path"]
        assert mount["target"] == "/app/" + service["environment"]["FRAUD_CASCADE_QML_RUN_ROOT"]


def test_stack_credential_is_created_only_by_api_and_reused(tmp_path):
    from launcher.stack import credential

    with pytest.raises(FileNotFoundError):
        credential(tmp_path, create=False)
    key = credential(tmp_path, create=True)
    assert len(key) == 64
    assert (
        credential(tmp_path, create=False) == credential(tmp_path, create=True) == key
    )
    (tmp_path / "studio.key").write_text("broken")
    with pytest.raises(RuntimeError, match="Invalid API credential"):
        credential(tmp_path, create=True)
