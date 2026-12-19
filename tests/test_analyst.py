"""Queue and ablation contract checks with synthetic inputs only."""

from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import pytest

from desk import datasets, engines, jobs
from desk.store import Store
from src.serve.schemas import Transaction


def test_ablation_signs_preserve_input_and_report_band_crossings():
    model = engines.Simulator()
    row = Transaction(Time=0, Amount=0, V=[1.0, -1.0] + [0.0] * 26)
    baseline = model.score(row, mode="classical")[0]["score"]
    effects = engines.explain(model, row, baseline, baseline, 1)
    assert len(effects) == 30
    by_name = {e["feature"]: e for e in effects}
    assert set(by_name) == set(datasets.FEATURES)
    assert by_name["V1"]["delta"] > 0 > by_name["V2"]["delta"]
    assert by_name["V1"]["changes_band"]
    assert not by_name["V2"]["changes_band"]
    assert by_name["Time"]["delta"] == by_name["Amount"]["delta"] == 0
    assert row.V[:2] == [1, -1]


def test_explanation_budget():
    with (
        patch("desk.engines.time.monotonic", side_effect=[1, 6]),
        pytest.raises(TimeoutError),
    ):
        engines.explain(
            engines.Simulator(), Transaction(**datasets.samples()[0]), 0, 0, 1
        )


def test_parallel_duplicate_jobs_and_mutations(tmp_path):
    store = Store(tmp_path / "queue.db", "synthetic")
    rows = datasets.samples()[:3]
    with (
        ThreadPoolExecutor(max_workers=4) as pool,
        patch.object(jobs.pool, "submit") as submit,
    ):
        results = list(
            pool.map(lambda _: jobs.enqueue(store, "sample", rows), range(4))
        )
        assert len({key for key, _ in results}) == 1
        assert sum(new for _, new in results) == 1
        submit.assert_called_once()
        ids = [
            store.create(row, {"tier": "Low"}, "sample", "manual_fallback")
            for row in rows
        ]

        def review(i):
            selected = ids if i % 2 else ids[::-1] + ids
            return store.review(
                selected, "confirmed_fraud", "analyst", "checked", "token"
            )

        assert sum(pool.map(review, range(4))) == 1
    with pytest.raises(ValueError, match="already used"):
        store.review(ids, "dismissed", "analyst", "checked", "token")
    for cid in ids:
        case = store.case(cid)
        assert case["status"] == "confirmed_fraud"
        assert len(case["history"]) == 2
    assert store.review(ids, "dismissed", "analyst", "corrected", "new-token")
    assert len(store.queue({"status": "dismissed"})) == 3


def test_handoff_replay_is_atomic(tmp_path):
    store = Store(tmp_path / "db", "synthetic")
    cid = store.create({}, {"tier": "Low"}, "staff", "manual_fallback")
    args = (
        cid,
        {"score": 0.5, "decision": "review", "stage_used": "quantum"},
        [],
        "staff",
        "same",
    )
    assert store.handoff(*args)
    assert not store.handoff(*args)
    assert len(store.case(cid)["history"]) == 2
    with pytest.raises(ValueError, match="already used"):
        store.review([cid], "dismissed", "a", "incorrect", "same")


def test_job_writes_cannot_cross_workspaces(tmp_path):
    owner = Store(tmp_path / "shared.db", "one")
    other = Store(tmp_path / "shared.db", "two")
    key = "same-job-id"
    assert owner.submit(key, "Batch", 10, "fixture")
    owner.begin_job(key, 0)
    owner.progress(key, 3, "failed", {"error": "preserve"})
    before = owner.jobs(key)
    other.progress(key, 10, "complete", {"bad": True})
    assert owner.jobs(key) == before
    assert not other.submit(key, "Batch", 20, "other")
    assert not other.jobs(key)
    assert owner.jobs(key) == before
    assert owner.submit(key, "Batch", 10, "fixture")
    assert owner.jobs(key)[0]["state"] == "queued"
    assert not owner.submit(key, "Batch", 10, "fixture")
