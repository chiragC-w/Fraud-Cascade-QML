"""Probe, reload and abuse-control contracts with disposable runs and SQLite."""

import json
import sqlite3
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

import studio_api
from src.serve import backend
from src.serve.registry import FrozenModel
from test_backend import FakeRegistry
from desk import datasets, jobs
from desk.store import Store
from src.service_errors import RateLimited

KEY = "a" * 40
ADMIN = "r" * 40
ROW = {"Time": 0, "Amount": 2, "V": [0] * 28}


@pytest.fixture
def service(tmp_path, monkeypatch):
    monkeypatch.setenv("CODERED_API_KEYS", json.dumps({"a": KEY, "b": "b" * 40}))
    monkeypatch.setenv("CODERED_ADMIN_KEY", ADMIN)
    monkeypatch.setenv("CODERED_STORAGE", str(tmp_path / "service-data"))
    monkeypatch.setenv("CODERED_MODEL_RUNS", '{"default":"fixture"}')
    monkeypatch.setenv("CODERED_RATE_LIMIT", "3/minute")
    monkeypatch.delenv("CODERED_RUN_ROOT", raising=False)
    monkeypatch.setattr(backend, "SOURCE_ROOT", tmp_path)
    monkeypatch.setattr(backend, "ModelRegistry", FakeRegistry)
    run = tmp_path / "runs/fixture"
    run.mkdir(parents=True)
    (run / "complete.json").write_text("{}")
    return backend.create_app()


def test_live_even_if_storage_or_registry_unavailable(service, monkeypatch):
    with TestClient(service) as client:
        assert client.get("/health").json() == {"status": "ok"}
        assert client.get("/readyz").status_code == 200
        with monkeypatch.context() as patch:
            patch.setattr(service.state.store, "check_ready", Mock(side_effect=OSError))
            assert client.get("/readyz").status_code == 503
            assert client.get("/healthz").status_code == 200
        monkeypatch.setattr(service.state.registry, "get", Mock(side_effect=ValueError))
        assert client.get("/readyz").status_code == 503
        assert client.get("/healthz").status_code == 200


def test_readiness_does_not_create_database(tmp_path):
    store = backend.Store(tmp_path / "db.sqlite3")
    store.path.unlink()
    with pytest.raises(sqlite3.OperationalError):
        store.check_ready()
    assert not store.path.exists()


def test_artifact_probe_detects_removed_file(tmp_path):
    model = object.__new__(FrozenModel)
    path = tmp_path / "manifest"
    path.write_text("{}")
    model.files = {path: model.signature(path)}
    model.check_artifacts()
    path.unlink()
    with pytest.raises(FileNotFoundError):
        model.check_artifacts()


@pytest.mark.parametrize("path", ["/score", "/score/batch", "/datasets?data_type=real"])
def test_shared_quota_isolates_keys_and_clients(service, path):
    with TestClient(service) as client:
        for _ in range(3):
            assert (
                client.post("/score", json=ROW, headers={"X-API-Key": KEY}).status_code
                == 200
            )
        response = client.post(
            path, json={}, headers={"X-API-Key": KEY, "X-Request-ID": "id-9"}
        )
        assert response.status_code == 429
        assert 0 < int(response.headers["retry-after"]) <= 60
        assert response.headers["x-request-id"] == "id-9"
        assert (
            client.post("/score", json=ROW, headers={"X-API-Key": "b" * 40}).status_code
            == 200
        )
        for i in range(4):
            response = client.post(path, json={}, headers={"X-API-Key": str(i)})
            assert response.status_code == (429 if i == 3 else 401)
        assert client.get("/readyz").status_code == 200


def test_reload_drains_readers_and_preserves_previous_on_failure(service, monkeypatch):
    with TestClient(service) as client:
        assert client.post("/reload").status_code == 401
        assert client.post("/reload", headers={"X-API-Key": KEY}).status_code == 401
        client.headers["X-API-Key"] = ADMIN
        with service.state.models.borrow() as old:
            old.close = Mock()
            assert client.post("/reload").status_code == 200
            new = service.state.registry
            assert new is not old
            with service.state.worker.registry.borrow() as seen:
                assert seen is new
            old.close.assert_not_called()
        old.close.assert_called_once()
        monkeypatch.setenv("CODERED_MODEL_RUNS", '{"default":"missing"}')
        assert client.post("/reload").status_code == 503
        assert service.state.registry is new
        assert (
            client.post("/score", json=ROW, headers={"X-API-Key": KEY}).status_code
            == 200
        )


def test_errors_are_correlated_and_sanitized(service, caplog, monkeypatch):
    with TestClient(service) as client:
        client.headers.update({"X-API-Key": KEY, "X-Request-ID": "trace.13"})
        monkeypatch.setattr(
            service.state.store, "single", Mock(side_effect=RuntimeError(KEY))
        )
        response = client.post("/score", json=ROW)
        assert response.status_code == 500
        assert response.headers["X-Request-ID"] == "trace.13"
        assert KEY not in response.text + caplog.text
        assert "Traceback" not in response.text
        events = [
            json.loads(r.message) for r in caplog.records if r.name == "codered.service"
        ]
        assert any(
            e.get("error_type") == "RuntimeError"
            and e["request_id"] == "trace.13"
            and e["endpoint"] == "/score"
            for e in events
        )
        invalid = client.post(
            "/score", json={"Amount": KEY}, headers={"X-Request-ID": "bad id"}
        )
        assert invalid.status_code == 422 and KEY not in invalid.text
        assert len(invalid.headers["X-Request-ID"]) == 32


@pytest.mark.parametrize(
    "mapping", ["broken", "[]", '{"x":"../outside"}', '{"x":"missing"}']
)
def test_bad_mapping_blocks_startup(service, monkeypatch, mapping):
    monkeypatch.setenv("CODERED_MODEL_RUNS", mapping)
    with pytest.raises(RuntimeError, match="CODERED_MODEL_RUNS"), TestClient(service):
        pass


def test_studio_controls(monkeypatch, tmp_path):
    monkeypatch.setattr(studio_api, "workspace_db", lambda: tmp_path / "desk.sqlite3")
    monkeypatch.setenv("STUDIO_API_KEY", KEY)
    monkeypatch.setenv("DESK_DEMO", "1")
    monkeypatch.setenv("CODERED_RATE_LIMIT", "2/minute")
    monkeypatch.delenv("CODERED_ADMIN_KEY", raising=False)
    with TestClient(studio_api.app) as client:
        assert (
            client.get("/healthz").status_code
            == client.get("/readyz").status_code
            == 200
        )
        assert client.post("/reload").status_code == 401
        client.headers["X-API-Key"] = KEY
        assert client.post("/reload").status_code == 200
        assert client.post("/score", json=ROW).status_code == 200
        assert client.post("/score", json=ROW).status_code == 429
        assert client.get("/metadata").status_code == 200


def test_batch_obeys_retry_after_without_duplicating_rows(tmp_path, monkeypatch):
    store = Store(tmp_path / "practice.sqlite3", "simulation")
    assert store.submit("test", "Batch", 1, "samples")
    wait = Mock(return_value=False)
    monkeypatch.setattr(jobs.shutting_down, "wait", wait)
    result = {"score": 0.1, "decision": "legitimate", "stage_used": "classical"}
    score = Mock(side_effect=[RateLimited(2), (result, "automated")])
    jobs.process(store, "test", "samples", datasets.samples()[:1], score, None)
    wait.assert_called_once_with(2)
    with store.db() as db:
        assert db.execute("SELECT COUNT(*) FROM cases").fetchone()[0] == 1


def test_studio_validates_all_mappings(monkeypatch):
    monkeypatch.setenv("DESK_DEMO", "0")
    monkeypatch.delenv("CODERED_RUN_ROOT", raising=False)
    monkeypatch.setenv("CODERED_MODEL_RUNS", '{"secondary":"../elsewhere"}')
    monkeypatch.setenv("STUDIO_API_KEY", KEY)
    with pytest.raises(RuntimeError, match="secondary"), TestClient(studio_api.app):
        pass


def test_structured_access_events(service, caplog):
    import logging
    from datetime import datetime

    caplog.set_level(logging.INFO, logger="codered.service")
    with TestClient(service) as client:
        ok = client.get("/healthz", headers={"X-Request-ID": "check-1"})
        invalid = client.get(
            "/transactions/private-id?token=hidden-query",
            headers={"X-API-Key": KEY, "X-Request-ID": KEY},
        )
        missing = client.get("/hidden-segment")
        denied = client.get("/jobs", headers={"X-Request-ID": ADMIN})
    entries = [r.getMessage() for r in caplog.records if r.name == "codered.service"]
    for secret in (KEY, ADMIN, "hidden-query", "private-id", "hidden-segment"):
        assert secret not in "".join(entries)
    assert invalid.headers["X-Request-ID"] != KEY
    assert denied.headers["X-Request-ID"] != ADMIN
    events = [json.loads(line) for line in entries]
    assert [e["request_id"] for e in events] == [
        r.headers["X-Request-ID"] for r in (ok, invalid, missing, denied)
    ]
    assert events[0]["request_id"] == "check-1"
    assert [e["status"] for e in events] == [200, 404, 404, 401]
    assert events[1]["endpoint"] == "/transactions/{transaction_id}"
    assert events[2]["endpoint"] == "unmatched"
    for event in events:
        assert datetime.fromisoformat(event["timestamp"]).tzinfo
        assert event["level"] in ("INFO", "WARNING")
        assert event["method"] == "GET" and event["duration_ms"] >= 0
        assert event["logger"] == "codered.service" and event["message"]


def test_explain_consumes_shared_studio_quota(monkeypatch, tmp_path):
    monkeypatch.setattr(studio_api, "workspace_db", lambda: tmp_path / "desk.sqlite3")
    monkeypatch.setenv("STUDIO_API_KEY", KEY)
    monkeypatch.setenv("DESK_DEMO", "1")
    monkeypatch.setenv("CODERED_RATE_LIMIT", "2/minute")
    with TestClient(studio_api.app) as client:
        client.headers["X-API-Key"] = KEY
        assert client.post("/score", json=ROW).status_code == 200
        assert client.post("/explain", json=ROW).status_code == 200
        blocked = Mock(side_effect=AssertionError("Over-quota inference"))
        monkeypatch.setattr(studio_api.explanations, "attribution", blocked)
        response = client.post(
            "/explain", json=ROW, headers={"X-Request-ID": "limit-test"}
        )
        assert response.status_code == 429
        assert 1 <= int(response.headers["Retry-After"]) <= 60
        assert response.headers["X-Request-ID"] == "limit-test"
        blocked.assert_not_called()
        assert client.get("/healthz").status_code == 200
