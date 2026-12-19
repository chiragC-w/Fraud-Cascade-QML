"""Record only completed Django suite runs outside the experiment tree."""

import json
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from django.conf import settings
from django.test import override_settings
from django.test.runner import DiscoverRunner


class StudioRunner(DiscoverRunner):
    def run_tests(self, test_labels, **kwargs):
        with (
            TemporaryDirectory() as tmp,
            override_settings(DB_PATH=Path(tmp) / "studio.sqlite3", INSTANCE=""),
        ):
            failures = super().run_tests(test_labels or [str(settings.BASE)], **kwargs)
        if not test_labels and self.suite_result_count:
            settings.STATUS_FILE.parent.mkdir(parents=True, exist_ok=True)
            settings.STATUS_FILE.write_text(
                json.dumps(
                    {
                        "status": "Failed" if failures else "Passed",
                        "tests": self.suite_result_count,
                        "timestamp": datetime.now(timezone.utc).strftime(
                            "%Y-%m-%d %H:%M UTC"
                        ),
                    }
                ),
                encoding="utf-8",
            )
        return failures

    def run_suite(self, suite, **kwargs):
        result = super().run_suite(suite, **kwargs)
        self.suite_result_count = result.testsRun
        return result
