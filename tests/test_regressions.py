import json

import joblib
import numpy as np
import pytest
from pydantic import ValidationError
from sklearn.metrics import f1_score

from src import common
from src.common import config
from src.evaluate.final import _bootstrap
from src.hybrid.cascade import safe_cascade_score, thresholds, expected_cost
from src.reduce.transform import make_reducer
from src.serve.api import Transaction


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), -float("inf")])
@pytest.mark.parametrize("field", ["Time", "Amount", "V"])
def test_reject_nonfinite_inputs(field, bad):
    values = dict(Time=0, Amount=1, V=[0.0]*28)
    values[field] = [bad] + [0.0]*27 if field == "V" else bad
    with pytest.raises(ValidationError):
        Transaction(**values)


@pytest.mark.parametrize("bad", [[np.nan], [np.inf], [-0.1], [1.1], [], [[0.5]]])
def test_invalid_quantum_output_falls_back(bad):
    events = []
    result, route = safe_cascade_score(np.array([0.5]), lambda _: bad, None, 0.1, 0.9, timeout=1, logger=events.append)
    assert result.tolist() == [0.5] and route == "quantum_fallback" and events


def test_no_band_does_not_call_quantum():
    def forbidden(_):
        raise AssertionError("Quantum should not be called")
    result, route = safe_cascade_score(np.array([0.01, 0.99]), forbidden, None, 0.1, 0.9, timeout=1)
    assert route == "no_band" and result.tolist() == [0.01, 0.99]


def test_drift_fallback_does_not_call_quantum():
    events = []
    result, route = safe_cascade_score(np.array([0.5]), lambda _: pytest.fail("called quantum"), None,
                                       0.1, 0.9, timeout=1, drift_ok=False, logger=events.append)
    assert result[0] == 0.5 and route == "drift_fallback" and events


def test_threshold_search_matches_brute_force_with_ties():
    y = np.array([0, 1, 0, 1, 0, 1])
    s = np.array([0, 0.2, 0.2, 0.8, 1, 1])
    amounts = np.array([1, 3, 5, 9, 10, 40])
    chosen = thresholds(y, s, amounts)
    candidates = np.unique(np.r_[0, s, 1, np.nextafter(1., 2.)])
    assert f1_score(y, s >= chosen["max_f1"]) == max(f1_score(y, s >= t) for t in candidates)
    fee = config()["cost"]["review_fee"]
    assert chosen["validation_min_cost"] == min(expected_cost(y, s >= t, amounts, fee) for t in candidates)


def test_mi_reducer_serialization(tmp_path):
    X = np.random.default_rng(42).normal(size=(40, 10))
    reducer = make_reducer("mutual_info", 4, 0.1, 42).fit(X, np.array([0, 1]*20))
    joblib.dump(reducer, tmp_path / "reducer.joblib")
    assert np.allclose(reducer.transform(X), joblib.load(tmp_path / "reducer.joblib").transform(X))


@pytest.mark.parametrize("marker", ["freeze_marker.json", "results.json", "evaluation_started.json"])
def test_preparation_and_training_guard(tmp_path, monkeypatch, marker):
    monkeypatch.setattr(common, "ROOT", tmp_path)
    (tmp_path / "reports").mkdir()
    (tmp_path / "reports" / marker).write_text("{}")
    with pytest.raises(RuntimeError, match="Frozen experiment"):
        common.require_unfrozen()


def test_bootstrap_reports_observed_difference():
    y = np.array([0, 1, 0, 1])
    good = np.array([0.1, 0.9, 0.2, 0.8])
    bad = 1-good
    scores = {"cascade_quantum": good, "classical_only": bad, "cascade_rbf": bad,
              "quantum_only": good, "like_for_like/rbf_svm": good}
    c = config()
    c["evaluation"]["bootstrap_resamples"] = 20
    stats = _bootstrap(y, scores, c)
    assert stats["quantum_only_minus_like_for_like/rbf_svm"]["difference"] == 0
    assert stats["cascade_quantum_minus_classical_only"]["difference"] == pytest.approx(1 - 0.5*(1/3 + 2/4))


def test_api_fallback_uses_stage_threshold(monkeypatch):
    from src.serve import api
    class Prep:
        def transform(self, X):
            return np.zeros_like(X)
    settings = {"quantum_cascade": {"low": 0.1, "high": 0.9, "thresholds": {"min_expected_cost": 0.9}},
                "stage1_thresholds": {"min_expected_cost": 0.4}, "deployment_threshold_strategy": "min_expected_cost"}
    monkeypatch.setattr(api, "load_frozen", lambda: (config(), settings, {"prepare": Prep()},
                        {"stage": None, "quantum_combiner": None}, {}))
    monkeypatch.setattr(api, "_score", lambda model, X: np.array([0.5]))
    monkeypatch.setattr(api, "probability", lambda cal, raw: raw)
    monkeypatch.setattr(api, "raw_scores", lambda model, X: (_ for _ in ()).throw(RuntimeError("failure")))
    # Metadata is only a display label; use temporary JSON to keep CI data-free.
    class FakePath:
        def __truediv__(self, part):
            return self
        def read_text(self):
            return '{"data_type":"SYNTHETIC - not ULB data"}'
    monkeypatch.setattr(api, "ROOT", FakePath())
    response = api.score(Transaction(Time=0, Amount=1, V=[0.0]*28))
    assert response["alert"] is True and response["route"] == "quantum_fallback"
