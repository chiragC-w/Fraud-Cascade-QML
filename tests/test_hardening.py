"""Probe, reload and abuse-control contracts with disposable runs and SQLite."""

import json
import runpy
import sqlite3
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

import studio_api
from src.serve import backend
from src.serve.registry import FrozenModel
from test_backend import FakeRegistry, csv_bytes
from desk import datasets, jobs
from desk.store import Store
from src.service_errors import RateLimited

KEY = "a" * 40
ADMIN = "r" * 40
ROW = {"Time": 0, "Amount": 2, "V": [0] * 28}


@pytest.fixture
def service(tmp_path, monkeypatch):
    monkeypatch.setenv("FRAUD_CASCADE_QML_API_KEYS", json.dumps({"a": KEY, "b": "b" * 40}))
    monkeypatch.setenv("FRAUD_CASCADE_QML_ADMIN_KEY", ADMIN)
    monkeypatch.setenv("FRAUD_CASCADE_QML_STORAGE", str(tmp_path / "service-data"))
    monkeypatch.setenv("FRAUD_CASCADE_QML_MODEL_RUNS", '{"default":"fixture"}')
    monkeypatch.setenv("FRAUD_CASCADE_QML_RATE_LIMIT", "3/minute")
    monkeypatch.delenv("FRAUD_CASCADE_QML_RUN_ROOT", raising=False)
    monkeypatch.setattr(backend, "SOURCE_ROOT", tmp_path)
    monkeypatch.setattr(backend, "ModelRegistry", FakeRegistry)
    run = tmp_path / "runs/fixture"
    run.mkdir(parents=True)
    (run / "complete.json").write_text("{}")
    return backend.create_app()


def test_monitoring(service, monkeypatch):
    monkeypatch.delenv("FRAUD_CASCADE_QML_METRICS_KEY", raising=False)
    monkeypatch.setenv("GIT_SHA", "abc123")
    monkeypatch.setenv("BUILD_DATE", "2026-01-01T00:00:00Z")
    with TestClient(service) as client:
        assert client.get("/version").status_code == 401
        client.headers["X-API-Key"] = KEY
        assert client.get("/version").json() == {
            "git_sha": "abc123",
            "build_date": "2026-01-01T00:00:00Z",
            "model_version": "fixture-model-version",
        }
        assert client.get("/metrics").status_code == 401
        assert client.post("/score", json=ROW).status_code == 200
        client.get("/jobs/private-id")
        client.get("/unmatched-private")
        service.state.metrics.scored("quantum", "quantum_busy_fallback")
        client.headers["X-API-Key"] = ADMIN
        response = client.get("/metrics")
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/plain")
        body = response.text
        assert "private" not in body and KEY not in body
        assert 'fraud_cascade_qml_http_requests_total{route="/jobs/{job_id}",status="404"} 1.0' in body
        assert 'fraud_cascade_qml_http_request_duration_seconds_count{route="/score",status="200"} 1.0' in body
        assert 'fraud_cascade_qml_scoring_total{mode="classical",route="classical"} 1.0' in body
        assert 'fraud_cascade_qml_jobs{status="queued"} 0.0' in body
        assert "fraud_cascade_qml_quantum_fallbacks_total 1.0" in body
        assert "fraud_cascade_qml_model_loaded 1.0" in body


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
        monkeypatch.setenv("FRAUD_CASCADE_QML_MODEL_RUNS", '{"default":"missing"}')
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
            json.loads(r.message) for r in caplog.records if r.name == "fraud_cascade_qml.service"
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
    monkeypatch.setenv("FRAUD_CASCADE_QML_MODEL_RUNS", mapping)
    with pytest.raises(RuntimeError, match="FRAUD_CASCADE_QML_MODEL_RUNS"), TestClient(service):
        pass


def test_studio_controls(monkeypatch, tmp_path):
    monkeypatch.setenv("FRAUD_CASCADE_QML_METRICS_KEY", ADMIN)
    monkeypatch.setattr(studio_api, "workspace_db", lambda: tmp_path / "desk.sqlite3")
    monkeypatch.setenv("STUDIO_API_KEY", KEY)
    monkeypatch.setenv("DESK_DEMO", "1")
    monkeypatch.setenv("FRAUD_CASCADE_QML_RATE_LIMIT", "2/minute")
    monkeypatch.delenv("FRAUD_CASCADE_QML_ADMIN_KEY", raising=False)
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
        assert client.get("/version").json()["model_version"] == "synthetic-simulator-v1"
        assert client.get("/metrics").status_code == 401
        response = client.get("/metrics", headers={"X-API-Key": ADMIN})
        assert "fraud_cascade_qml_model_loaded 0.0" in response.text
        assert 'fraud_cascade_qml_scoring_total{mode="quantum"' in response.text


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
    monkeypatch.delenv("FRAUD_CASCADE_QML_RUN_ROOT", raising=False)
    monkeypatch.setenv("FRAUD_CASCADE_QML_MODEL_RUNS", '{"secondary":"../elsewhere"}')
    monkeypatch.setenv("STUDIO_API_KEY", KEY)
    with pytest.raises(RuntimeError, match="secondary"), TestClient(studio_api.app):
        pass


def test_structured_access_events(service, caplog):
    import logging
    from datetime import datetime

    caplog.set_level(logging.INFO, logger="fraud_cascade_qml.service")
    with TestClient(service) as client:
        ok = client.get("/healthz", headers={"X-Request-ID": "check-1"})
        invalid = client.get(
            "/transactions/private-id?token=hidden-query",
            headers={"X-API-Key": KEY, "X-Request-ID": KEY},
        )
        missing = client.get("/hidden-segment")
        denied = client.get("/jobs", headers={"X-Request-ID": ADMIN})
    entries = [r.getMessage() for r in caplog.records if r.name == "fraud_cascade_qml.service"]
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
        assert event["logger"] == "fraud_cascade_qml.service" and event["message"]


def test_explain_consumes_shared_studio_quota(monkeypatch, tmp_path):
    monkeypatch.setattr(studio_api, "workspace_db", lambda: tmp_path / "desk.sqlite3")
    monkeypatch.setenv("STUDIO_API_KEY", KEY)
    monkeypatch.setenv("DESK_DEMO", "1")
    monkeypatch.setenv("FRAUD_CASCADE_QML_RATE_LIMIT", "2/minute")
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


def test_failed_auth_writes_are_bounded(service, monkeypatch):
    monkeypatch.setenv("FRAUD_CASCADE_QML_AUTH_AUDIT_LIMIT", "2")
    with TestClient(service) as client:
        for i in range(20):
            assert client.get("/audit", headers={"X-API-Key": str(i)}).status_code == 401
        with service.state.store.connect() as db:
            assert db.execute(
                "SELECT count(*) FROM audit_log WHERE action='auth_rejected'"
            ).fetchone()[0] == 2
        assert client.get("/audit", headers={"X-API-Key": KEY}).status_code == 200


@pytest.mark.parametrize("path", [
    "/audit", "/datasets/x", "/jobs/x/scores", "/transactions/x/explanation",
])
def test_limited_reads(service, path):
    with TestClient(service) as client:
        for _ in range(3):
            assert client.get("/audit", headers={"X-API-Key": KEY}).status_code == 200
        response = client.get(path, headers={"X-API-Key": KEY})
        assert response.status_code == 429 and int(response.headers["retry-after"]) > 0
        assert client.get("/audit", headers={"X-API-Key": "b" * 40}).status_code == 200
        for probe in ("/health", "/healthz", "/readyz"):
            assert client.get(probe, headers={"X-API-Key": KEY}).status_code == 200


def test_audit_retention(service, monkeypatch, tmp_path):
    monkeypatch.setenv("FRAUD_CASCADE_QML_AUDIT_RETENTION_DAYS", "1")
    store = backend.Store(tmp_path / "service-data/backend.sqlite3")
    store.event("a", "old")
    with store.connect() as db:
        db.execute("UPDATE audit_log SET created=0")
    store.event("a", "recent")
    with TestClient(service):
        with store.connect() as db:
            assert [r[0] for r in db.execute("SELECT action FROM audit_log")] == ["recent"]
        store.prune_audit(float("inf"))
        store.event("a", "next")
        with store.connect() as db:
            assert db.execute("SELECT id FROM audit_log").fetchone()[0] == 3


def test_dataset_lifecycle(service):
    with TestClient(service) as client:
        service.state.worker.close()
        client.headers["X-API-Key"] = KEY
        response = client.post(
            "/datasets?data_type=synthetic",
            content=csv_bytes([[0] * 31]),
            headers={"Content-Type": "text/csv"},
        )
        assert response.status_code == 201
        assert not list((service.state.storage / "uploads").glob("*.csv"))
        dataset = response.json()["dataset_id"]
        path = "/datasets/" + dataset
        store = service.state.store
        job = store.enqueue("a", dataset, "default", "fixture-model-version", key="one")
        assert client.delete(path).status_code == 409
        claimed = store.claim()
        assert client.delete(path).status_code == 409
        backend.Worker(store, service.state.models).process(claimed)
        row = client.get(f"/jobs/{job}/scores").json()["scores"][0]["transaction_id"]
        assert client.post(
            f"/transactions/{row}/reviews", json={"verdict": "fraud"}
        ).status_code == 201
        assert client.delete(path, headers={"X-API-Key": "b" * 40}).status_code == 404
        assert client.delete(path).json() == {"deleted": True}
        with store.connect() as db:
            for table in ("scores", "reviews", "transactions", "batch_keys", "jobs", "datasets"):
                assert not db.execute(f"SELECT 1 FROM {table}").fetchone()  # nosec B608
            assert db.execute(
                "SELECT entity FROM audit_log WHERE owner='a' AND action='dataset_deleted'"
            ).fetchone()[0] == dataset


@pytest.mark.parametrize("variable", ["WEB_CONCURRENCY", "UVICORN_WORKERS"])
def test_single_worker_guard(service, monkeypatch, variable):
    monkeypatch.setenv(variable, "2")
    monkeypatch.delenv("FRAUD_CASCADE_QML_ALLOW_MULTI_WORKER", raising=False)
    with pytest.raises(RuntimeError, match=variable), TestClient(service):
        pass
    monkeypatch.setenv("FRAUD_CASCADE_QML_ALLOW_MULTI_WORKER", "YES")
    with TestClient(service):
        pass


def test_proxy_client_identity(monkeypatch):
    from src.serve.runtime import Quota

    scope = {
        "client": ("127.0.0.1", 8000),
        "headers": [(b"x-forwarded-for", b"invalid, ::1, 192.0.2.1, 192.0.2.2")],
    }
    monkeypatch.setenv("FRAUD_CASCADE_QML_TRUSTED_PROXIES", "")
    assert Quota().client(scope) == "127.0.0.1"
    monkeypatch.setenv("FRAUD_CASCADE_QML_TRUSTED_PROXIES", "::1, 127.0.0.1")
    quota = Quota()
    assert quota.client(scope) == "192.0.2.2"
    assert quota.client(dict(scope, client=("192.0.2.3", 80))) == "192.0.2.3"
    spoofed = dict(scope, headers=[(b"x-forwarded-for", b"1.2.3.4, 192.0.2.2")])
    assert quota.client(spoofed) == "192.0.2.2"
    malformed = dict(scope, headers=[(b"x-forwarded-for", b"192.0.2.2, garbage")])
    assert quota.client(malformed) == "127.0.0.1"
    scope["headers"] = [(b"x-forwarded-for", b"192.0.2.1," * 200)]
    assert quota.client(scope) == "127.0.0.1"


def test_portal_requires_explicit_secret(monkeypatch):
    monkeypatch.setattr("src.local_config.load_env", lambda: None)
    monkeypatch.setenv("FRAUD_CASCADE_QML_REQUIRE_SECRETS", "yes")
    monkeypatch.delenv("DJANGO_SECRET_KEY", raising=False)
    with pytest.raises(RuntimeError, match="DJANGO_SECRET_KEY"):
        runpy.run_module("frontend.settings")


def test_remote_portal_warning(monkeypatch, caplog):
    monkeypatch.setattr("src.local_config.load_env", lambda: None)
    monkeypatch.setenv("DJANGO_SECRET_KEY", KEY)
    monkeypatch.setenv("DESK_DEMO", "1")
    monkeypatch.delenv("FRAUD_CASCADE_QML_ALLOW_REMOTE_PORTAL", raising=False)
    monkeypatch.setenv("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.2,::1,[::1]")
    runpy.run_module("frontend.settings")
    assert "authenticating reverse proxy" not in caplog.text
    monkeypatch.setenv("DJANGO_ALLOWED_HOSTS", "localhost,127.example.org")
    runpy.run_module("frontend.settings")
    assert "authenticating reverse proxy" in caplog.text
    assert KEY not in caplog.text
    caplog.clear()
    monkeypatch.setenv("FRAUD_CASCADE_QML_ALLOW_REMOTE_PORTAL", "true")
    runpy.run_module("frontend.settings")
    assert "authenticating reverse proxy" not in caplog.text


def test_failure_tracking_expires_and_evicts(monkeypatch):
    from src.serve.runtime import Quota

    monkeypatch.setenv("FRAUD_CASCADE_QML_RATE_LIMIT", "60/minute")
    monkeypatch.setenv("FRAUD_CASCADE_QML_AUTH_AUDIT_LIMIT", "1")
    monkeypatch.setenv("FRAUD_CASCADE_QML_TRUSTED_PROXIES", "")
    quota = Quota()
    clock = Mock(return_value=100)
    monkeypatch.setattr("src.serve.runtime.time.monotonic", clock)
    scope = {"client": ("first", 1)}
    assert quota.audit_failure(scope)
    assert not quota.audit_failure(scope)
    clock.return_value = 160
    assert quota.audit_failure(scope)
    for i in range(1024):
        quota.audit_failure({"client": (str(i), 1)})
    assert len(quota.failures) == 1024
    assert "first" not in quota.failures
