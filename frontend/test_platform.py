import json
import os
import socket
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.template.loader import render_to_string
from django.test import SimpleTestCase
from fastapi.testclient import TestClient
from services import workspace

import run_desktop as desktop
import studio_api
from desk import datasets, jobs, manual
from desk.store import Store
from launcher.window import Lifetime, position


class DesktopTests(SimpleTestCase):
    @patch("run_desktop.urllib.request.build_opener")
    def test_unrelated_service_is_not_accepted(self, opener):
        response = opener.return_value.open.return_value.__enter__.return_value
        response.read.return_value = b'{"instance":"different"}'
        self.assertFalse(desktop.probe("http://127.0.0.1:5678/ready/", "expected"))
        self.assertTrue(desktop.probe("http://127.0.0.1:5678/ready/", "different"))

    @patch("run_desktop.webbrowser.open", return_value=True)
    @patch("run_desktop.subprocess.Popen")
    @patch(
        "run_desktop.active",
        return_value={
            "url": "http://127.0.0.1:4567",
            "run": "demo",
            "instance": "existing",
        },
    )
    def test_existing_instance(self, active, popen, browser):
        with (
            tempfile.TemporaryDirectory() as home,
            patch.object(desktop, "HOME", Path(home)),
        ):
            desktop.command(
                SimpleNamespace(
                    action="start", run=None, no_browser=False, offline=False
                )
            )
            if os.name == "nt":
                self.assertTrue((Path(home) / "existing.focus").is_file())
                browser.assert_not_called()
            else:
                browser.assert_called_once_with(active.return_value["url"])
        with self.assertRaisesRegex(RuntimeError, "restart --offline"):
            desktop.command(
                SimpleNamespace(
                    action="start", run=None, no_browser=False, offline=True
                )
            )
        popen.assert_not_called()

    def test_overlay_close_is_idempotent(self):
        close, focus = Mock(), Mock()
        lifetime = Lifetime(close, lambda: True, focus)
        lifetime.tick()
        lifetime.request_close()
        lifetime.request_close()
        lifetime.tick()
        close.assert_called_once_with()
        focus.assert_called_once_with()

    def test_service_stop_closes_window(self):
        close, focus = Mock(), Mock()
        lifetime = Lifetime(close, lambda: False, focus)
        lifetime.tick()
        lifetime.tick()
        close.assert_called_once_with()
        focus.assert_not_called()

    def test_overlay_coordinates_follow_work_area(self):
        self.assertEqual(
            position(SimpleNamespace(Right=0, Bottom=1040), 44, 20), (-64, 976)
        )
        self.assertEqual(
            position(SimpleNamespace(Right=3840, Bottom=0), 55, 25), (3760, -80)
        )

    def test_closed_port(self):
        with socket.socket() as reserved:
            reserved.bind(("127.0.0.1", 0))
            self.assertFalse(
                desktop.probe(
                    f"http://127.0.0.1:{reserved.getsockname()[1]}/ready/", "wrong"
                )
            )

    def test_django_exception_is_sanitized(self):
        from django.test import Client

        with (
            self.settings(DEBUG=False),
            patch(
                "services.scoring_client.status",
                side_effect=RuntimeError("sensitive-value"),
            ),
            self.assertLogs("fraud_cascade_qml.portal", level="INFO") as logs,
        ):
            response = Client(raise_request_exception=False).get(
                "/score/?credential=sensitive-value", HTTP_X_REQUEST_ID="failure-17"
            )
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response["X-Request-ID"], "failure-17")
        self.assertNotIn("sensitive-value", str(logs.output))
        events = [json.loads(record.getMessage()) for record in logs.records]
        self.assertTrue(
            any(
                e.get("status") == 500 and e["request_id"] == "failure-17"
                for e in events
            )
        )

    def test_worker_trace_resets_between_jobs(self):
        from src.observability import request_id

        seen = []
        with patch(
            "desk.jobs.process", side_effect=lambda: seen.append(request_id.get())
        ):
            jobs.pool.submit(jobs._run, "job-17").result(timeout=5)
            jobs.pool.submit(jobs._run, None).result(timeout=5)
            self.assertIsNone(jobs.pool.submit(request_id.get).result(timeout=5))
        self.assertEqual(seen, ["job-17", None])

    @patch.dict("os.environ", {"DESK_DEMO": "1", "STUDIO_API_KEY": "s" * 32})
    def test_portal_api_correlation(self):
        from src.observability import request_id

        with (
            self.settings(API_URL="http://127.0.0.1:8000", API_KEY="s" * 32, DEMO=True),
            tempfile.TemporaryDirectory() as directory,
            patch("studio_api.workspace_db", return_value=Path(directory) / "desk.db"),
            TestClient(studio_api.app) as client,
            self.assertLogs("fraud_cascade_qml", level="INFO") as logs,
        ):

            def forward(method, url, **kwargs):
                return client.request(
                    method, url, json=kwargs["json"], headers=kwargs["headers"]
                )

            with patch("httpx.request", side_effect=forward):
                response = self.client.get(
                    "/score/?token=hidden-query", HTTP_X_REQUEST_ID="edge-17"
                )
            self.assertEqual(response["X-Request-ID"], "edge-17")
            self.assertIsNone(request_id.get())
            other = self.client.get("/private-segment/", HTTP_X_REQUEST_ID="s" * 32)
            self.assertEqual(other.status_code, 404)
            self.assertNotEqual(other["X-Request-ID"], "s" * 32)
        events = [json.loads(record.getMessage()) for record in logs.records]
        grouped = [e for e in events if e["request_id"] == "edge-17"]
        self.assertEqual(
            {e["logger"] for e in grouped}, {"fraud_cascade_qml.portal", "fraud_cascade_qml.service"}
        )
        self.assertTrue(
            {"/health", "/metadata", "/score/"} <= {e["endpoint"] for e in grouped}
        )
        for secret in ("s" * 32, "hidden-query", "private-segment"):
            self.assertNotIn(secret, str(events))

    @patch.dict("os.environ", {"DESK_DEMO": "1", "STUDIO_API_KEY": "s" * 32})
    def test_simulator_and_explanations(self):
        with (
            tempfile.TemporaryDirectory() as directory,
            patch("studio_api.workspace_db", return_value=Path(directory) / "desk.db"),
            TestClient(studio_api.app) as client,
        ):
            self.assertEqual(client.get("/metadata").status_code, 401)
            client.headers["X-API-Key"] = "s" * 32
            scores = [
                client.post("/score", json=row).json() for row in datasets.samples()[:4]
            ]
            self.assertEqual(scores[1]["stage_used"], "quantum")
            self.assertEqual(scores[2]["decision"], "review")
            self.assertEqual(scores[3]["stage_used"], "drift_fallback")
            result = client.post("/explain", json=datasets.samples()[2]).json()
            self.assertEqual(
                {r["feature"] for r in result["effects"]}, set(datasets.FEATURES)
            )
            self.assertEqual(result["stage1"], scores[2]["stage1"])
            self.assertEqual(result["method"], "stage1_zero_ablation_v1")
            with patch.object(studio_api, "_explanation_slots") as slots:
                slots.acquire.return_value = False
                self.assertEqual(
                    client.post("/explain", json=datasets.samples()[0]).status_code, 429
                )
                slots.release.assert_not_called()
                self.assertEqual(
                    client.post("/score", json=datasets.samples()[0]).status_code, 200
                )


class WorkflowTests(SimpleTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = Store(self.root / "test.db", "sample")

    @patch("services.scoring_client.status", return_value=(True, "Verified"))
    @patch(
        "services.scoring_client.score",
        side_effect=workspace.api.ServiceError("Offline"),
    )
    def test_studio_reload_and_resubmit(self, score, status):
        with self.settings(DB_PATH=self.root / "scores.db"):
            fields = {
                "key": "submission",
                "Time": 30,
                "Amount": 50,
                **{f"V{i}": 0 for i in range(1, 29)},
            }
            response = self.client.post("/score/", fields)
            self.assertEqual(response.status_code, 302)
            for _ in range(2):
                self.assertContains(self.client.get(response.url), "Manual rules")
            self.assertEqual(score.call_count, 1)
            self.assertEqual(self.client.post("/score/", fields).url, response.url)
            self.assertEqual(len(workspace.store().queue({})), 1)
            self.assertNotEqual(
                self.client.post("/score/", {**fields, "Amount": 60}).url, response.url
            )

    @patch("services.scoring_client.status", return_value=(True, "Verified"))
    @patch("services.workspace.submit", return_value=("batch", True))
    def test_bank_link_forces_manual(self, submit, status):
        self.assertContains(self.client.get("/bank/"), "/batch/?manual=yes")
        self.assertContains(self.client.get("/batch/?manual=yes"), "Manual rules only")
        self.client.post("/batch/?manual=yes", {"kind": "samples"})
        self.assertTrue(submit.call_args.args[2])

    def test_clear_removes_pending_staff_check_only(self):
        row = datasets.samples()[0]
        cid = self.store.create(row, manual.check(row), "sample", "manual_fallback")
        self.store.review(
            [cid],
            "clear",
            "employee",
            "verified",
            "k",
            staff=True,
            checks=["amount", "timing", "signals", "customer"],
        )
        self.assertFalse(self.store.queue({}, pending_staff=True))
        self.assertEqual(self.store.queue({"status": "open"})[0]["id"], cid)

    def test_preflight_survives_recent_job_limit(self):
        self.store.submit("first", "ULB preflight", 100, "file")
        for i in range(25):
            self.store.submit(str(i), "Batch", 1, "sample")
        self.assertEqual(self.store.jobs(kind="ULB preflight")[0]["id"], "first")

    def test_preflight(self):
        path = self.root / "creditcard.csv"
        header = ",".join(datasets.FEATURES + ["Class"])
        row = ",".join(["1"] * 31)
        path.write_text(header + "\n" + row + "\n" + row)
        info = datasets.assess(path, lambda n: None, datasets.digest(path))
        self.assertEqual((info["duplicates"], info["classes"]), (1, [0, 2]))
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            datasets.assess(path, lambda n: None)
        for data in ("bad", header + "\n" + row[:-1], header + "\n" + row[:-1] + "2"):
            with self.assertRaises(ValueError):
                datasets.upload(data.encode())
        self.assertNotIn("Class", datasets.upload(path.read_bytes())[0])

    @patch.dict("os.environ", {"DESK_AMOUNT_LIMIT": "nan"})
    def test_bad_config_never_clears(self):
        row = datasets.samples()[0]
        self.assertEqual(manual.check(row)["tier"], "High")

    @patch("services.workspace.automated")
    @patch("services.scoring_client.explain", return_value=[])
    def test_incomplete_staff_entry_needs_original_values(self, explain, score):
        with self.settings(DB_PATH=self.root / "completion.db"):
            store = workspace.store()
            row = {"Amount": 42, "Time": None}
            cid = store.create(row, manual.check(row), "staff", "manual_fallback")
            case = store.case(cid)
            fields = {
                "actor": "r",
                "key": "fresh",
                "original": json.dumps(datasets.samples()[1]),
            }
            with self.assertRaises(ValueError):
                workspace.handoff(case, fields)
            score.assert_not_called()
            fields["original"] = json.dumps(datasets.samples()[0])
            score.return_value = (
                {"score": 0.1, "decision": "legitimate", "stage_used": "classical"},
                "automated",
            )
            workspace.handoff(case, fields)
            self.assertEqual(store.case(cid)["payload"], datasets.samples()[0])
            self.assertEqual(store.case(cid)["history"][0]["action"], "rescored")

    @patch("services.scoring_client.status", return_value=(True, "Verified"))
    @patch("desk.jobs.pool.submit")
    def test_portal_progress_feed_and_review(self, submit, status):
        with self.settings(DB_PATH=self.root / "portal.db"):
            for url in ("/", "/score/", "/batch/", "/queue/"):
                response = self.client.get(url)
                for link in ("/score/", "/batch/", "/queue/"):
                    self.assertContains(response, f'href="{link}"')
                self.assertContains(response, 'data-feed="/progress/"')
            fields = {"kind": "samples", "manual": "yes"}
            target = self.client.post("/batch/", fields).url
            key = target.split("=")[1]
            self.assertEqual(
                self.client.post("/batch/", fields).url, target + "&duplicate=1"
            )
            submit.assert_called_once()
            status.reset_mock()
            feed = self.client.get("/progress/")
            self.assertIn("no-store", feed["Cache-Control"])
            self.assertEqual(feed.json()["jobs"][0]["state"], "queued")
            self.assertEqual(self.client.get("/progress/unknown/").status_code, 404)
            fn, *args = submit.call_args.args
            fn(*args)
            job = self.client.get(f"/progress/{key}/").json()
            self.assertEqual(job["state"], "complete")
            self.assertEqual(job["done"], job["total"])
            self.assertEqual(job["info"], {"routes": {"manual": job["total"]}})
            status.assert_not_called()
            self.assertContains(self.client.get(target), f'data-job="{key}"')
            self.assertContains(
                self.client.get("/queue/?job=" + key), "Back to batch monitor"
            )
            with self.settings(DEMO=not workspace.settings.DEMO):
                self.assertEqual(self.client.get(f"/progress/{key}/").status_code, 404)

    @patch("services.scoring_client.explain", return_value=[])
    @patch("services.scoring_client.score")
    def test_matching_score_contract(self, score, explain):
        with self.settings(DB_PATH=self.root / "shared.db", DEMO=True):
            decision = workspace.api.Decision(
                0.8, 0.5, 0.4, 0.6, 0.7, "review", "quantum", workspace.version(), 1
            )
            score.return_value = decision
            row = datasets.samples()[0]
            single = workspace.score_single(row, "one", staff=False, online=True)
            batch, mode = workspace.automated(row)
            case = workspace.store().case(single["cid"])
            self.assertEqual(case["result"], batch)
            self.assertEqual(case["mode"], mode)
            self.assertEqual(single["result"], decision)
            self.assertEqual(score.call_count, 2)

    @patch("services.scoring_client.status", return_value=(True, "Verified"))
    def test_getting_started_is_scoped_to_scored_cases(self, status):
        with self.settings(DB_PATH=self.root / "guide.db", DEMO=True):
            store = workspace.store()
            store.create({}, {"tier": "Low"}, "staff", "manual_fallback")
            self.assertContains(self.client.get("/"), "2 of 3 complete")
            form = self.client.get("/score/?sample=baseline").context["form"]
            self.assertEqual(form.initial["Amount"], datasets.samples()[0]["Amount"])
            self.assertEqual(len(form.initial), 30)
            store.create(
                {},
                {"decision": "review", "score": 0.8, "stage_used": "quantum"},
                "sample",
                "simulator",
            )
            self.assertContains(self.client.get("/"), "3 of 3 complete")
            with self.settings(DEMO=False):
                self.assertContains(self.client.get("/"), "2 of 3 complete")
            status.return_value = (False, "FastAPI offline")
            self.assertContains(self.client.get("/"), "2 of 3 complete")
            with patch("desk.datasets.samples", return_value=[]):
                self.assertContains(self.client.get("/"), "1 of 3 complete")

    def test_csv_recovery(self):
        raw = self.client.get("/batch/sample.csv").content
        self.assertEqual(datasets.upload(raw), datasets.samples())
        header = ",".join(datasets.FEATURES)
        for csv, message in [
            ("Time,Amount", "Missing columns V1"),
            (header + "\n" + "0," * 29 + "-1", "Row 2, Amount is negative"),
            (header + "\n" + "0,bad," + "0," * 27 + "0", "Row 2, V1"),
            (header + "\n" + "0," * 29 + "inf", "Amount must be finite"),
            (header + "\n1,2", "Row 2 contains 2 fields"),
        ]:
            with self.assertRaisesRegex(ValueError, message):
                datasets.upload(csv.encode())

    def test_retry_excludes_wait_time_and_committed_rows(self):
        with patch("desk.store.time.time", return_value=100) as clock:
            store = self.store
            store.submit("key", "Batch", 4, "sample")
            clock.return_value = 120
            store.begin_job("key", 0)
            store.progress("key", 1, "failed", {"error": "offline"})
            self.assertEqual(store.jobs()[0]["state"], "failed")
            clock.return_value = 600
            self.assertTrue(store.submit("key", "Batch", 4, "sample"))
            self.assertEqual(store.jobs()[0]["elapsed"], 0)
            clock.return_value = 800
            store.begin_job("key", 1)
            self.assertIsNone(store.jobs()[0]["eta"])
            clock.return_value = 803
            store.create({}, {"tier": "Low"}, "sample", "manual_fallback", "key", 2)
            job = store.jobs()[0]
            self.assertEqual(
                (job["state"], job["done"], job["elapsed"], job["eta"]),
                ("running", 2, 3, 6),
            )

    @patch("desk.jobs.pool.submit", side_effect=lambda fn, *args: fn(*args))
    def test_batch_progress_duplicate_and_cache(self, submit):
        key, new = jobs.enqueue(
            self.store, "sample", datasets.samples()[:3], workspace.rules
        )
        self.assertTrue(new)
        self.assertFalse(
            jobs.enqueue(self.store, "sample", datasets.samples()[:3], workspace.rules)[
                1
            ]
        )
        self.assertEqual(submit.call_count, 1)
        job = self.store.jobs(key)[0]
        self.assertEqual((job["done"], job["state"]), (3, "complete"))
        case = self.store.queue({})[0]
        self.assertIsNone(case["score"])
        self.assertEqual(case["route"], "manual")

    @patch("services.scoring_client.status", return_value=(True, "Verified"))
    def test_queue_bounds_export_and_batch_actions(self, status):
        with self.settings(DB_PATH=self.root / "filtered.db", DEMO=True):
            store = workspace.store()
            ids = [
                store.create(
                    {},
                    {"score": x, "decision": "review", "stage_used": "quantum"},
                    "sample",
                    "simulator",
                )
                for x in (0.6, 0.8, 0.1)
            ]
            store.create({}, {"tier": "High"}, "staff", "manual_fallback")
            url = "/queue/?min_score=0.6&max_score=0.8"
            self.assertEqual(
                [c["id"] for c in self.client.get(url).context["cases"]], ids[1::-1]
            )
            self.assertEqual(
                [
                    c["id"]
                    for c in self.client.get(url + "&sort=lowest").context["cases"]
                ],
                ids[:2],
            )
            self.assertEqual(
                len(
                    self.client.get(
                        url.replace("queue/", "queue/export/")
                    ).content.splitlines()
                ),
                3,
            )
            self.assertEqual(
                self.client.get("/queue/export/?min_score=nan").status_code, 400
            )
            self.assertContains(
                self.client.get("/queue/?min_score=1&max_score=0"), "minimum no higher"
            )
            fields = {
                "key": "bulk",
                "actor": "a",
                "note": "accepted",
                "action": "assign",
                "assignee": "duty",
                "ids": ids[:2],
            }
            self.assertContains(self.client.post(url, fields), "Review saved.")
            self.assertContains(self.client.post(url, fields), "Duplicate ignored")
            self.assertEqual(len(store.queue({"assignee": "duty"})), 2)
            self.assertContains(
                self.client.post(url, {**fields, "key": "other", "ids": [str(2**64)]}),
                "Invalid case selection",
            )

    @patch("services.scoring_client.request")
    def test_validated_effects_and_cache(self, request):
        values = [
            {"feature": name, "delta": (i - 10) / 100, "changes_band": False}
            for i, name in enumerate(datasets.FEATURES)
        ]
        result = {
            "model_version": "test",
            "stage1": 0.5,
            "score": 0.5,
            "decision": "review",
            "stage_used": "quantum",
        }
        response = {
            "method": "stage1_zero_ablation_v1",
            "model_version": "test",
            "stage1": 0.5,
            "effects": values,
        }
        for invalid in (
            {"method": "unrecognized"},
            {"model_version": "mismatch"},
            {"stage1": 0.4},
            {"effects": values[:-1] + values[:1]},
            {"effects": values[:-1] + [{**values[-1], "delta": float("nan")}]},
        ):
            request.return_value = {**response, **invalid}
            self.assertEqual(workspace.api.explain({}, result), [])
        with self.settings(DB_PATH=self.root / "effects.db"):
            store = workspace.store()
            cid = store.create({}, result, "sample", "automated")
            request.side_effect = workspace.api.ServiceError("timeout")
            self.assertEqual(workspace.effects_for(store.case(cid)), [])
            request.side_effect = None
            request.return_value = response
            effects = workspace.effects_for(store.case(cid))
            request.reset_mock()
            self.assertEqual(workspace.effects_for(store.case(cid)), effects)
            request.assert_not_called()
            summary = workspace.effect_context(effects)
            self.assertEqual(summary["ranked"][0]["feature"], "Amount")
            self.assertEqual(summary["ranked"][0]["scale"], 1)
            template = "includes/effects.html"
            full = render_to_string(template, {**summary, "route": "quantum"})
            self.assertEqual(full.count("<progress"), 5)
            self.assertIn("Increased", full)
            self.assertIn("final quantum", full)
            self.assertIn("All 30", full)
            compact = render_to_string(template, {**summary, "compact": True})
            self.assertNotIn("All 30", compact)
            self.assertIn("Why this score?", compact)
            self.assertIn("Explanation unavailable", render_to_string(template, {}))

    def test_atomic_review_and_deduplication(self):
        ids = [
            self.store.create({}, {"tier": "Moderate"}, "staff", "manual_fallback")
            for _ in range(2)
        ]
        with self.assertRaises(ValueError):
            self.store.review([*ids, 999], "resolved", "a", "test", "bad")
        self.assertEqual(self.store.case(ids[0])["status"], "open")
        args = (ids, "assign", "a", "test", "key", "b")
        self.assertTrue(self.store.review(*args))
        self.assertFalse(self.store.review(*args))
        self.assertEqual(len(self.store.queue({"assignee": "b"})), 2)
        self.store.review(ids, "confirmed_fraud", "a", "checked", "new")
        self.assertEqual(self.store.metrics()["confirmed_pct"], 100)
        self.assertEqual(len(self.store.case(ids[0])["history"]), 3)

    def test_alert_workload_and_trends(self):
        alert = {"stage_used": "drift_fallback", "score": 0.7, "decision": "review"}
        cid = self.store.create({}, alert, "sample", "automated")
        self.store.create(
            {},
            {"stage_used": "classical", "score": 0.1, "decision": "legitimate"},
            "sample",
            "automated",
        )
        self.store.review([cid], "assign", "a", "please check", "assign", "b")
        self.assertEqual(self.store.metrics()["reviewed_today"], 0)
        self.store.review([cid], "escalated", "b", "check", "escalate")
        self.store.review([cid], "note", "b", "follow up", "comment")
        metrics = self.store.metrics()
        self.assertEqual(metrics["reviewed_today"], 1)
        self.assertGreaterEqual(metrics["avg_review_seconds"], 0)
        self.assertEqual(metrics["rates"][0]["pct"], 50)
        self.assertIn(
            {"assignee": "b", "pending": 1, "escalated": 1}, metrics["workload"]
        )
        self.assertEqual(
            self.store.queue({"route": "fallback", "sort": "status"})[0]["id"], cid
        )
        self.store.review([cid], "dismissed", "b", "checked", "done")
        self.assertEqual(len(self.store.queue({"status": "resolved"})), 1)

    def test_staff_guard_and_handoff(self):
        row = datasets.samples()[2]
        cid = self.store.create(row, manual.check(row), "sample", "manual_fallback")
        for actor, note in (("", "note"), ("staff", "")):
            with self.assertRaises(ValueError):
                self.store.review([cid], "hold", actor, note, "a", staff=True)
        with self.assertRaises(ValueError):
            self.store.review([cid], "clear", "staff", "note", "a", staff=True)
        self.store.review([cid], "hold", "staff", "call back", "b", staff=True)
        self.store.handoff(
            cid,
            {"stage_used": "quantum", "score": 0.7, "decision": "review"},
            [],
            "analyst",
            "c",
        )
        case = self.store.case(cid)
        self.assertEqual(case["status"], "open")
        self.assertIn("call back", case["history"][1]["note"])
        self.assertEqual(case["history"][1]["handled_by"], "bank_employee")

    @patch("services.scoring_client.status", return_value=(False, "Offline"))
    @patch("services.scoring_client.score")
    def test_offline_desk(self, score, status):
        with self.settings(DB_PATH=self.root / "ui.db"):
            self.client.post("/mode/", {"staff": "yes"})
            row = {"Time": 0, "Amount": 2000, **{f"V{i}": 0 for i in range(1, 29)}}
            response = self.client.post("/score/", row)
            score.assert_not_called()
            self.assertContains(response, "Manual rules")
            cid = response.context["cid"]
            staff = self.client.post(
                f"/bank/{cid}/",
                {"action": "supervisor", "key": "x", "actor": "a", "note": "verify"},
            )
            self.assertContains(staff, "bank_employee")
            self.assertContains(self.client.get("/queue/?status=escalated"), f"#{cid}")
            self.assertIn(b"manual_fallback", self.client.get("/queue/export/").content)
            self.client.post("/mode/", {"staff": "no"})
            for path in ["/bank/", "/batch/", "/dataset/", f"/queue/{cid}/"]:
                self.assertEqual(self.client.get(path).status_code, 200)
