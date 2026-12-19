import csv
import io
import secrets
from unittest.mock import patch

from django.core.cache import caches
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, SimpleTestCase
from services import workspace as ws


class PortalTests(SimpleTestCase):
    def setUp(self):
        status = patch(
            "services.scoring_client.status", return_value=(True, "Verified")
        )
        status.start()
        self.addCleanup(status.stop)
        self.addCleanup(caches["uploads"].clear)

    def test_managed_help_cards(self):
        for path, topic in [("/upload/", "preview"), ("/export/", "csv"), ("/batch/", "jobs")]:
            response = self.client.get(path)
            self.assertContains(response, f'aria-describedby="help-{topic}"', count=1)
            self.assertContains(response, f'id="help-{topic}" role="tooltip"', count=1)

    def test_navigation(self):
        for path in ["/", "/score/", "/upload/", "/batch/", "/queue/", "/export/"]:
            response = self.client.get(path)
            for link in [
                "upload",
                "score",
                "batch",
                "queue",
                "benchmarks",
                "diagnostics",
                "export",
            ]:
                self.assertContains(response, f'href="/{link}/"')
            self.assertContains(response, 'data-feed="/progress/"', count=1)

    def test_preview_is_private_and_replaceable(self):
        self.client.post("/upload/", {"action": "sample"})
        old = self.client.session["preview"]
        self.assertNotContains(Client().get("/upload/"), old)
        self.client.post("/upload/", {"action": "sample"})
        response = self.client.post("/upload/", {"action": "score", "token": old})
        self.assertContains(response, "Preview changed")
        self.assertIsNone(caches["uploads"].get(old))
        caches["uploads"].clear()
        self.assertContains(self.client.get("/upload/"), "Preview expired")

    def test_preview_token_is_compared_in_constant_time(self):
        self.client.post("/upload/", {"action": "sample"})
        token = self.client.session["preview"]
        for fields in ({}, {"token": "non-ascii-\u2603"}, {"token": "invalid"}):
            response = self.client.post("/upload/", {"action": "discard", **fields})
            self.assertContains(response, "Preview changed")
            self.assertEqual(self.client.session["preview"], token)
        with patch.object(
            secrets, "compare_digest", wraps=secrets.compare_digest
        ) as compare:
            response = self.client.post(
                "/upload/", {"action": "discard", "token": token}
            )
            compare.assert_any_call(token, token)
        self.assertEqual(response.status_code, 302)
        self.assertNotIn("preview", self.client.session)

    def test_invalid_upload(self):
        self.client.post("/upload/", {"action": "sample"})
        bad = SimpleUploadedFile("bad.csv", b"Time,Amount\n1,3")
        response = self.client.post("/upload/", {"action": "preview", "file": bad})
        self.assertContains(response, "Missing columns")
        self.assertNotContains(response, "Score batch")
        self.assertNotIn("preview", self.client.session)

    def test_staff_batch_progress_resume_and_export(self):
        self.client.post("/mode/", {"staff": "yes"})
        file = SimpleUploadedFile("test.csv", ws.sample_csv().encode())
        with patch("desk.jobs.pool.submit") as submit:
            self.client.post("/upload/", {"action": "preview", "file": file})
            submit.assert_not_called()
            token = self.client.session["preview"]
            fields = {"action": "score", "token": token}
            monitor = self.client.post("/upload/", fields, follow=True)
            fn, store, job, *args = submit.call_args.args
            self.assertContains(monitor, 'id="live"')
            self.assertContains(monitor, "Manual rules")
            self.assertEqual(
                self.client.get("/progress/" + job + "/").json()["state"], "queued"
            )
            fn(store, job, *args)
            self.assertContains(
                self.client.post("/upload/", fields, follow=True),
                "Duplicate submission",
            )
            submit.assert_called_once()
        status = self.client.get("/progress/" + job + "/").json()
        self.assertEqual(status["state"], "complete")
        self.assertEqual(status["done"], status["total"])
        self.assertContains(self.client.get("/score/"), f"/batch/?job={job}")
        self.assertContains(self.client.get("/export/"), f"/queue/export/?job={job}")
        download = self.client.get("/queue/export/", {"job": job})
        rows = list(csv.DictReader(io.StringIO(download.content.decode())))
        self.assertEqual(len(rows), status["total"])
        self.assertEqual({row["job"] for row in rows}, {job})
        self.client.post("/upload/", {"action": "discard", "token": token})
        self.assertNotIn("preview", self.client.session)
