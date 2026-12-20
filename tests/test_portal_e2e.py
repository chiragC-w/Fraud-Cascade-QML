"""Exercise the managed portal and Studio simulator without a running stack."""

import csv
import io
import os
import re
import secrets
import subprocess
import sys
import time
from functools import partial
from pathlib import Path
from unittest.mock import patch


def test_portal_upload_through_export(tmp_path):
    from launcher.integrity import snapshot

    reports = tmp_path / "reports"
    reports.mkdir()
    (reports / "results.json").write_text('{"data_type":"synthetic"}')
    frozen = tmp_path / "runs/demo"
    frozen.mkdir(parents=True)
    (frozen / "complete.json").write_text('{"fixture":true}')
    before = snapshot(tmp_path, ("runs", "reports", "data"))

    # Django settings, the session cache and the batch executor are process globals.
    subprocess.run(
        [sys.executable, "-I", "-B", str(Path(__file__).resolve()), "--isolated"],
        cwd=tmp_path,
        check=True,
        timeout=30,
        env={
            k: v
            for k, v in os.environ.items()
            if not k.startswith(("FRAUD_CASCADE_QML_", "DJANGO_", "DESK_", "STUDIO_"))
        },
    )
    assert (tmp_path / "service-data/desktop/practice.sqlite3").is_file()
    assert snapshot(tmp_path, ("runs", "reports", "data")) == before


def field(html, name):
    match = re.search(f'name="{name}" value="([^"]+)"', html)
    assert match, name
    return match[1]


def page(client, url):
    response = client.get(url)
    assert response.status_code == 200, url
    return response.content.decode()


def submit(client, url, html, **fields):
    return client.post(
        url, dict(fields, csrfmiddlewaretoken=field(html, "csrfmiddlewaretoken"))
    )


def exercise():
    from django.core.files.uploadedfile import SimpleUploadedFile
    from django.test import Client
    from services import workspace

    from desk.datasets import FEATURES, samples
    from desk.engines import Simulator
    from src.serve.schemas import Transaction

    browser = Client(enforce_csrf_checks=True)
    rows = samples()[:3]
    csv_file = io.StringIO()
    writer = csv.writer(csv_file)
    writer.writerow(FEATURES)
    for row in rows:
        writer.writerow([row["Time"], *row["V"], row["Amount"]])
    upload = "/upload/"
    response = submit(
        browser,
        upload,
        page(browser, upload),
        action="preview",
        file=SimpleUploadedFile(
            "fixture.csv", csv_file.getvalue().encode(), "text/csv"
        ),
    )
    assert response.status_code == 302 and response.url == upload
    preview = page(browser, upload)
    assert "fixture.csv" in preview and "3 valid rows" in preview
    token = field(preview, "token")
    assert browser.session["preview"] == token
    store = workspace.store()
    assert store.workspace == Simulator.version

    other = Client(enforce_csrf_checks=True)
    for client, submitted in [(other, token), (browser, token + "0")]:
        rejected = submit(
            client, upload, page(client, upload), action="score", token=submitted
        )
        assert rejected.status_code == 200
        assert b"Preview changed or expired" in rejected.content
        assert not store.jobs()

    started = submit(browser, upload, preview, action="score", token=token)
    assert started.status_code == 302
    match = re.fullmatch(r"/batch/\?job=([a-f0-9]{64})", started.url)
    assert match
    job = match[1]
    assert f'data-job="{job}"' in page(browser, started.url)
    assert browser.session["portal_job"] == [store.workspace, job]
    assert "portal_job" not in other.session
    deadline = time.monotonic() + 10
    done = 0
    while True:
        response = browser.get(f"/progress/{job}/")
        assert response.status_code == 200
        progress = response.json()
        assert done <= progress["done"] <= progress["total"] == len(rows)
        done = progress["done"]
        if progress["state"] == "complete":
            assert done == len(rows)
            break
        assert progress["state"] in ("queued", "running"), progress
        assert time.monotonic() < deadline, progress
        time.sleep(0.02)

    queue = f"/queue/?job={job}"
    html = page(browser, queue)
    ids = re.findall(r'name="ids" value="(\d+)"', html)
    assert len(ids) == len(set(ids)) == len(rows)
    selected = ids[:2]
    review = submit(
        browser,
        queue,
        html,
        key=field(html, "key"),
        ids=selected,
        action="escalated",
        actor="smoke",
        note="Check synthetic alerts",
    )
    assert review.status_code == 200 and b"Review saved." in review.content
    for cid in selected:
        event = store.case(int(cid))["history"][0]
        assert (event["action"], event["actor"], event["note"]) == (
            "escalated",
            "smoke",
            "Check synthetic alerts",
        )

    download = f"/queue/export/?job={job}"
    assert f'href="{download}"' in page(browser, "/export/")
    assert browser.session["portal_job"] == [store.workspace, job]
    response = browser.get(download)
    assert response.status_code == 200
    assert response["Content-Type"].startswith("text/csv")
    assert response["Content-Disposition"] == 'attachment; filename="cases.csv"'
    exported = list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig"))))
    assert [case["id"] for case in exported] == ids
    assert sorted(int(case["pos"]) for case in exported) == [1, 2, 3]
    for case in exported:
        assert case["workspace"] == case["model_version"] == Simulator.version
        assert case["job"] == job and case["mode"] == "simulator"
        assert case["status"] == ("escalated" if case["id"] in selected else "open")
        original = rows[int(case["pos"]) - 1]
        expected, _ = Simulator().score(Transaction(**original))
        assert float(case["score"]) == expected["score"]
        assert case["route"] == expected["stage_used"]


if __name__ == "__main__":
    root = Path.cwd()
    if sys.argv[1:] != ["--isolated"] or (root / "service-data").exists():
        raise SystemExit("Run with pytest tests/test_portal_e2e.py in a fresh fixture.")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import django
    from fastapi.testclient import TestClient
    from src import local_config

    os.environ.update(
        DESK_DEMO="1",
        DESK_PRACTICE="1",
        DESK_INSTANCE="portal-test",
        DJANGO_SETTINGS_MODULE="app.portal.settings",
        DJANGO_ALLOWED_HOSTS="testserver",
        DJANGO_SECRET_KEY=secrets.token_urlsafe(48),
        STUDIO_API_KEY=secrets.token_urlsafe(32),
    )
    # Redirect both services before their import-time configuration runs.
    local_config.load_env = partial(local_config.load_env, root)
    local_config.workspace_db = partial(local_config.workspace_db, root)
    local_config.selected_run = partial(local_config.selected_run, root)
    import studio_api
    from app.portal import settings

    settings.ROOT = root
    settings.REPORTS = root / "reports"
    settings.STATUS_FILE = root / "django-tests.json"
    settings.ULB_PATH = root / "data/raw/creditcard.csv"
    django.setup()
    with TestClient(studio_api.app) as api:
        # Only replace the network hop. The real worker calls the authenticated API.
        def dispatch(method, url, *, trust_env, timeout, **kwargs):
            return api.request(method, url, **kwargs)

        with patch("httpx.request", dispatch):
            exercise()
