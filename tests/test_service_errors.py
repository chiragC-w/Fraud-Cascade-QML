import io
import json
from unittest.mock import patch
from urllib.error import HTTPError

import pytest

from app.client import APIError, Client
from src.service_errors import api_message


@pytest.mark.parametrize(
    ("status", "detail", "expected"),
    [
        (401, "sensitive", "STUDIO_API_KEY"),
        (403, "sensitive", "Access denied"),
        (
            422,
            [
                {
                    "loc": ["body", "Amount"],
                    "type": "greater_than_equal",
                    "input": "sensitive",
                }
            ],
            "Amount",
        ),
        (422, [{"loc": ["body", "V", 27], "msg": "sensitive"}], "V28"),
        (422, [{"loc": ["body", "Time"], "type": "missing"}], "missing Time"),
        (422, "Row 3: duplicate transaction_id", "row 3"),
        (422, [{"loc": ["body", "sensitive"]}], "V1 through V28"),
        (503, "Frozen model unavailable", "doctor"),
        (500, "sensitive", "HTTP 500"),
    ],
)
def test_only_safe_messages(status, detail, expected):
    message = api_message(status, {"detail": detail})
    assert expected in message
    assert "sensitive" not in message


def test_legacy_error_body(monkeypatch):
    monkeypatch.setenv("FRAUD_CASCADE_QML_API_KEYS", json.dumps({"demo": "z" * 32}))
    monkeypatch.setenv("FRAUD_CASCADE_QML_UI_PRINCIPAL", "demo")
    monkeypatch.setenv("FRAUD_CASCADE_QML_API_URL", "http://localhost:8000")
    with patch("app.client.build_opener") as opener:
        for code, data, expected in [
            (401, b"bad response", "FRAUD_CASCADE_QML_API_KEYS"),
            (422, b'{"detail":"Row 7: incorrect column count"}', "row 7"),
        ]:
            opener.return_value.open.side_effect = HTTPError(
                "http://localhost", code, "private", {}, io.BytesIO(data)
            )
            with pytest.raises(APIError, match=expected) as exc:
                Client().request("/datasets")
            assert "private" not in str(exc.value)
