import json
import subprocess
import sys

import pytest

from src import run


@pytest.mark.parametrize("run_id", ["../old", "a/b", "a\\b", "", ".", "C:old"])
def test_run_id_rejects_escape(run_id):
    with pytest.raises(ValueError):
        run.run_path(run_id)


def test_existing_run_is_never_touched(tmp_path, monkeypatch):
    monkeypatch.setattr(run, "SOURCE", tmp_path)
    (tmp_path / "configs").mkdir()
    from src.common import CONFIG
    (tmp_path / "configs/experiment.yaml").write_bytes(CONFIG.read_bytes())
    existing = tmp_path / "runs/old"
    existing.mkdir(parents=True)
    sentinel = existing / "sentinel"
    sentinel.write_text("preserve")
    with pytest.raises(FileExistsError):
        run.create_run("old")
    assert sentinel.read_text() == "preserve"
    assert list(existing.iterdir()) == [sentinel]


def test_run_root_selected_before_import(tmp_path):
    import os
    result = subprocess.run([sys.executable, "-c",
                             "from src.common import ROOT,CONFIG; print(ROOT); print(CONFIG)"],
                            env={**os.environ, "FRAUD_CASCADE_QML_RUN_ROOT": str(tmp_path)},
                            capture_output=True, text=True, check=True)
    assert str(tmp_path) in result.stdout
    assert str(tmp_path / "configs/experiment.yaml") in result.stdout


def test_evaluation_cannot_be_reopened_with_force(tmp_path, monkeypatch):
    from src.evaluate import final
    from src.common import sha256
    reports = tmp_path / "reports"
    reports.mkdir()
    manifest = reports / "model_manifest.json"
    manifest.write_text(json.dumps({"artifacts": {}, "version": 2}))
    (reports / "freeze_marker.json").write_text(json.dumps({"manifest_sha256": sha256(manifest), "version": 2}))
    (reports / "evaluation_started.json").write_text('{}')
    monkeypatch.setattr(final, "ROOT", tmp_path)
    with pytest.raises(RuntimeError, match="already started"):
        final._verify_freeze(True)


def test_concurrent_evaluator_cannot_overwrite_start_marker(tmp_path, monkeypatch):
    from src.evaluate import final
    reports = tmp_path / "reports"
    reports.mkdir()
    marker = reports / "evaluation_started.json"
    marker.write_text('{"owner":"first evaluator"}')
    monkeypatch.setattr(final, "ROOT", tmp_path)
    monkeypatch.setattr(final, "_verify_freeze", lambda force: (
        {"paths": {"reports": "reports"}}, {}, {"manifest_sha256": "test", "version": 1}))
    with pytest.raises(FileExistsError):
        final.run()
    assert json.loads(marker.read_text()) == {"owner": "first evaluator"}
