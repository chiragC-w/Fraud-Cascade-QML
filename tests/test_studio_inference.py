"""Studio inference counts and persistent cache contracts, using synthetic rows."""

import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock

import numpy as np
import pytest
from fastapi.testclient import TestClient

import studio_api
from desk import datasets
from desk.engines import Simulator
from desk.store import Store
from src.serve import registry
from src.serve.schemas import Transaction

KEY = "a" * 48
HEADERS = {"X-API-Key": KEY}
ROW = {"Time": 60, "Amount": 42, "V": [0.1] * 28}


@pytest.fixture
def workspace(monkeypatch, tmp_path):
    monkeypatch.setenv("STUDIO_API_KEY", KEY)
    monkeypatch.setenv("FRAUD_CASCADE_QML_ADMIN_KEY", KEY)
    monkeypatch.setenv("FRAUD_CASCADE_QML_RATE_LIMIT", "60/minute")
    monkeypatch.setenv("DESK_DEMO", "1")
    store = Store(tmp_path / "workspace.sqlite3", "fixture")
    monkeypatch.setattr(studio_api, "workspace_db", lambda: store.path)
    return store


def test_frozen_quantum_score_uses_original_float32_once(workspace, monkeypatch):
    model = object.__new__(registry.FrozenModel)
    model.version = "fixture"
    model.settings = Simulator.settings
    model.cfg = {
        "data": {"time_period_seconds": 86400},
        "hybrid": {"drift_max_mean_shift": 10, "timeout_seconds": 2},
    }
    prepare = Mock()
    prepare.transform.return_value = np.zeros((1, 30))
    model.stage = {"prepare": prepare}
    model.quantum_slot = threading.BoundedSemaphore(1)
    model.quantum_probability = Mock(return_value=np.array([0.9]))
    combiner = Mock()
    combiner.predict_proba.return_value = np.array([[0.24, 0.76]])
    model.cal = {"stage": None, "quantum_combiner": combiner}
    stage = np.array([0.43216543], dtype=np.float32)
    infer = Mock(return_value=stage)
    monkeypatch.setattr(registry, "_score", infer)
    monkeypatch.setattr(registry, "probability", lambda cal, x: x)
    model.score = Mock(wraps=model.score)
    models = Mock()
    models.get.return_value = model
    monkeypatch.setattr(studio_api, "build_registry", lambda: models)
    with ThreadPoolExecutor(1) as model.executor, TestClient(studio_api.app) as client:
        response = client.post("/score", json=ROW, headers=HEADERS)
    assert response.status_code == 200
    result = response.json()
    assert set(result) == {
        "score",
        "stage_used",
        "model_version",
        "decision",
        "latency_ms",
        "stage1",
        "low",
        "high",
        "threshold",
    }
    assert result["stage_used"] == "quantum"
    assert result["stage1"] == float(stage[0])
    assert result["score"] == float(np.float32(0.76))
    model.score.assert_called_once()
    infer.assert_called_once()
    model.quantum_probability.assert_called_once()


def test_simulator_quantum_score_uses_one_call(workspace, monkeypatch):
    row = datasets.samples()[1]
    model = Simulator()
    stage, _ = model.score(Transaction(**row), mode="classical")
    assert "stage1" not in stage
    model.score = Mock(wraps=model.score)
    monkeypatch.setattr(studio_api, "Simulator", lambda: model)
    with TestClient(studio_api.app) as client:
        result = client.post("/score", json=row, headers=HEADERS).json()
    assert result["stage_used"] == "quantum"
    assert result["stage1"] == stage["score"]
    model.score.assert_called_once()


def test_explain_cached_across_restart_and_versioned_reload(workspace, monkeypatch):
    model = Simulator()
    model.score = Mock(wraps=model.score)
    newer = Simulator()
    newer.version = "simulator-next"
    newer.score = Mock(wraps=newer.score)
    registries = []
    for item in (model, model, newer):
        models = Mock()
        models.get.return_value = item
        registries.append(models)
    monkeypatch.setattr(studio_api, "build_registry", Mock(side_effect=registries))

    with TestClient(studio_api.app, headers=HEADERS) as client:
        first = client.post("/explain", json=ROW)
        assert first.status_code == 200
        assert set(first.json()) == {
            "model_version",
            "method",
            "stage1",
            "effects",
            "top_features",
        }
        assert model.score.call_count == 31
        assert client.post("/explain", json=ROW).content == first.content
        assert model.score.call_count == 31

    with workspace.db() as db:
        version, digest = db.execute(
            "SELECT model_version,transaction_hash FROM explanation_cache"
        ).fetchone()
        assert version == model.version and len(digest) == 64

    with TestClient(studio_api.app, headers=HEADERS) as client:
        changed_id = {**ROW, "transaction_id": "same-input", "Time": 60.0}
        with monkeypatch.context() as patch:
            slots = Mock()
            slots.acquire.return_value = False
            patch.setattr(studio_api, "_explanation_slots", slots)
            assert client.post("/explain", json=changed_id).content == first.content
            slots.acquire.assert_not_called()
        assert model.score.call_count == 31
        assert client.post("/explain", json={**ROW, "Amount": 43}).status_code == 200
        assert model.score.call_count == 62
        assert client.post("/reload").status_code == 200
        changed = client.post("/explain", json=ROW)
        assert changed.json()["model_version"] == newer.version
        assert client.post("/explain", json=ROW).content == changed.content
        assert newer.score.call_count == 31
    with workspace.db() as db:
        assert db.execute("SELECT count(*) FROM explanation_cache").fetchone()[0] == 3


def test_explain_recovers_from_bad_cache_and_storage_errors(workspace, monkeypatch):
    with TestClient(studio_api.app, headers=HEADERS) as client:
        first = client.post("/explain", json=ROW)
        with workspace.db(True) as db:
            db.execute("UPDATE explanation_cache SET effects='[]'")
        assert client.post("/explain", json=ROW).content == first.content
        cache = studio_api.app.state.explanation_cache
        error = sqlite3.OperationalError("locked")
        monkeypatch.setattr(cache, "get", Mock(side_effect=error))
        monkeypatch.setattr(cache, "put", Mock(side_effect=error))
        assert client.post("/explain", json=ROW).content == first.content
        cache.put.assert_called_once()
