"""Isolate Django's process-global settings for each entry point and mode."""

import os
import secrets
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.parametrize("module", ["settings", "app.portal.settings"])
@pytest.mark.parametrize("production", [False, True])
def test_portal_security(module, production):
    env = dict(
        os.environ,
        DJANGO_SETTINGS_MODULE=module,
        DJANGO_SECRET_KEY=secrets.token_hex(48),
        DJANGO_ALLOWED_HOSTS="localhost",
        DJANGO_DEBUG="0",
        DJANGO_TRUST_PROXY_HTTPS=str(int(production)),
        DJANGO_CSRF_TRUSTED_ORIGINS="https://one.example, https://two.example,",
    )
    subprocess.run(
        [sys.executable, "-c", CHECK],
        cwd=Path(__file__).resolve().parents[1],
        env=env,
        check=True,
    )


CHECK = """
import os
import sys
import django
from django.conf import settings
from django.core.management import call_command
from django.test import Client

if os.environ["DJANGO_SETTINGS_MODULE"] == "settings":
    sys.path.insert(0, "frontend")
django.setup()
production = os.environ["DJANGO_TRUST_PROXY_HTTPS"] == "1"
assert settings.SECURE_SSL_REDIRECT is production
assert settings.SESSION_COOKIE_SECURE is production
assert settings.CSRF_COOKIE_SECURE is production
policy = "default-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
client = Client(HTTP_HOST="localhost")
response = client.get("/ready/")
assert response["Content-Security-Policy"] == policy
if production:
    call_command("check", deploy=True, fail_level="WARNING")
    assert settings.CSRF_TRUSTED_ORIGINS == ["https://one.example", "https://two.example"]
    assert response.status_code == 301
    assert response["Location"] == "https://localhost/ready/"
    response = client.get("/ready/", HTTP_X_FORWARDED_PROTO="https")
    assert response["Strict-Transport-Security"] == "max-age=31536000; includeSubDomains; preload"
else:
    assert settings.CSRF_TRUSTED_ORIGINS == []
    assert settings.SECURE_HSTS_SECONDS == 0
    assert settings.SECURE_PROXY_SSL_HEADER is None
    assert "Strict-Transport-Security" not in response
assert response.status_code == 200
assert response["Content-Security-Policy"] == policy
assert response["X-Frame-Options"] == "DENY"
assert response["X-Content-Type-Options"] == "nosniff"
"""
