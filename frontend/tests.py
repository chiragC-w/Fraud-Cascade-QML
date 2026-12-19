import re
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import httpx
from django.test import SimpleTestCase, override_settings
from services import report_loader as reports
from services import scoring_client as api

PAYLOAD = {"Time": 1, "Amount": 25, **{f"V{i}": i for i in range(1, 29)}}
RESPONSE = {
    "score": 0.1,
    "stage1": 0.1,
    "low": 0.05,
    "high": 0.2,
    "threshold": 0.15,
    "decision": "legitimate",
    "stage_used": "drift_fallback",
    "model_version": "a" * 64,
    "latency_ms": 1,
}


@override_settings(API_URL="http://127.0.0.1:8000", API_KEY="private-key")
class StudioTests(SimpleTestCase):
    @patch("services.scoring_client.status", return_value=(True, "Verified"))
    def test_help_cards(self, status):
        for path, topic in [
            ("/", "stage1"),
            ("/batch/", "duplicate"),
            ("/queue/", "risk"),
            ("/benchmarks/", "recall"),
            ("/diagnostics/", "kernel"),
            ("/dataset/", "scan"),
        ]:
            with self.subTest(path=path):
                response = self.client.get(path)
                html = response.content.decode()
                triggers = re.findall(r'aria-describedby="(help-[^"]+)"', html)
                self.assertIn("help-" + topic, triggers)
                self.assertEqual(len(triggers), len(set(triggers)))
                self.assertContains(response, 'role="img" tabindex="0" aria-label="About ', count=len(triggers))
                for target in triggers:
                    self.assertContains(response, f'id="{target}" role="tooltip"', count=1)


    @patch("httpx.request", side_effect=httpx.ConnectError("secret"))
    def test_offline(self, request):
        self.assertContains(self.client.get("/"), "Offline")
        response = self.client.post("/score/", PAYLOAD)
        self.assertContains(response, "FastAPI offline")
        self.assertNotContains(response, "private-key")
        self.assertNotContains(response, "FRAUD ALERT")

    @patch("services.scoring_client.status", return_value=(True, "Verified"))
    def test_demo_banner_only_for_trained_synthetic(self, status):
        message = (
            "Demo mode \u2014 synthetic data. Upload your own CSV for real scoring."
        )
        for kind, demo, expected in [
            ("SYNTHETIC", False, True),
            ("ULB creditcard.csv", False, False),
            ("SYNTHETIC", True, False),
        ]:
            with (
                self.settings(DEMO=demo),
                patch(
                    "services.report_loader.report", return_value={"data_type": kind}
                ),
            ):
                response = self.client.get("/score/")
                if expected:
                    self.assertContains(response, message)
                else:
                    self.assertNotContains(response, message)

    def test_missing_reports(self):
        with TemporaryDirectory() as tmp, self.settings(REPORTS=Path(tmp)):
            for path in ("/score/", "/diagnostics/", "/benchmarks/"):
                self.assertContains(self.client.get(path), "Check results.json")

    @patch("httpx.request")
    def test_invalid_features(self, request):
        for key, value in (("Amount", -1), ("Time", -2), ("V3", "nan"), ("V28", "")):
            response = self.client.post("/score/", {**PAYLOAD, key: value})
            self.assertIn(key, response.context["form"].errors)
        self.assertTrue(all(call.args[0] == "GET" for call in request.call_args_list))

    @patch("httpx.request")
    def test_fallback_and_payload(self, request):
        request.return_value = httpx.Response(
            200, json=RESPONSE, request=httpx.Request("POST", "http://localhost")
        )
        response = self.client.post("/score/", PAYLOAD)
        self.assertContains(response, "CLASSICAL FALLBACK")
        for topic in ("score", "threshold", "drift_fallback", "effects"):
            self.assertContains(response, f'aria-describedby="help-{topic}"')
        self.assertContains(response, "LEGITIMATE")
        self.assertContains(response, "0.150000000")
        self.assertEqual(request.call_args.kwargs["json"]["V"], list(range(1, 29)))
        self.assertFalse(request.call_args.kwargs["follow_redirects"])
        self.assertGreater(request.call_args.kwargs["timeout"], 0)

    @patch("services.scoring_client.request")
    def test_route_labels(self, request):
        for route, label in (("classical", "EARLY EXIT"), ("quantum", "QUANTUM ROUTE")):
            request.return_value = {
                **RESPONSE,
                "stage_used": route,
                "decision": "review",
                "score": 0.9,
            }
            response = self.client.post("/score/", PAYLOAD)
            self.assertContains(response, label)
            self.assertContains(response, "FRAUD ALERT")

    @patch("services.scoring_client.request")
    def test_verification_requires_match(self, request):
        request.side_effect = [{"status": "ok"}, {"model_version": "abc"}] * 2
        self.assertEqual(api.status("xyz"), (True, "Run mismatch"))
        self.assertEqual(api.status("abc"), (True, "Verified"))

    @patch("httpx.request")
    def test_bad_responses(self, request):
        for status, body in [
            (401, {}),
            (503, {}),
            (200, {}),
            (200, {**RESPONSE, "score": 2}),
        ]:
            request.return_value = httpx.Response(
                status, json=body, request=httpx.Request("POST", "http://localhost")
            )
            with self.assertRaises(api.ServiceError):
                api.score(PAYLOAD)
        request.side_effect = httpx.ReadTimeout("timeout")
        with self.assertRaisesRegex(api.ServiceError, "timed out"):
            api.score(PAYLOAD)

    @patch("services.scoring_client.status", return_value=(True, "Verified"))
    @patch("httpx.request")
    def test_rejected_input_creates_no_manual_case(self, request, status):
        request.return_value = httpx.Response(
            422,
            json={"detail": [{"loc": ["body", "V", 3], "input": "private-key"}]},
            request=httpx.Request("POST", "http://localhost/score"),
        )
        with patch("services.workspace.store") as store:
            response = self.client.post("/score/", PAYLOAD)
            self.assertContains(response, "V4 needs a finite number")
            self.assertContains(response, "Reset to sample values")
            self.assertNotContains(response, "private-key")
            store.assert_not_called()

    @patch("httpx.request")
    def test_auth_diagnostics(self, request):
        request.return_value = httpx.Response(
            401,
            json={"detail": "private-key"},
            request=httpx.Request("GET", "http://localhost/metadata"),
        )
        with self.settings(API_KEY=""):
            with self.assertRaisesRegex(api.ServiceError, "STUDIO_API_KEY is missing"):
                api.request("/metadata")
            request.assert_not_called()
        with self.assertRaisesRegex(api.ServiceError, "same STUDIO_API_KEY") as error:
            api.request("/metadata")
        self.assertNotIn("private-key", str(error.exception))

    def test_ties_and_false_alarm_fee(self):
        rows = reports.curve([0.8, 0.8, 0.3], [0, 1, 1], [10, 15, 30], 5)
        self.assertEqual(rows[0], [0.8, 0.5, 0.5, 1, 35])
        self.assertEqual(rows[-1][-1], 5)

    def test_corrupt_evidence_keeps_traffic(self):
        with TemporaryDirectory() as tmp, self.settings(REPORTS=Path(tmp)):
            (Path(tmp) / "test_score_evidence.npz").write_bytes(b"bad archive")
            charts = reports.benchmarks(
                {
                    "test_rows": 50,
                    "cascade_band": {"quantum_rows": 10},
                    "review_fee": 5,
                    "score_evidence": {"file": "test_score_evidence.npz"},
                }
            )
            self.assertEqual(charts["traffic"], [40, 10])
            self.assertNotIn("curves", charts)
