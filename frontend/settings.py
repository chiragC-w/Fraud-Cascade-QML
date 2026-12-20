import os
import sys
from ipaddress import ip_address
from pathlib import Path

BASE = Path(__file__).resolve().parent
ROOT = BASE.parent
sys.path.insert(0, str(ROOT))
from src.local_config import (
    enabled,
    ensure_credentials,
    load_env,
    require_single_worker,
    selected_run,
    workspace_db,
)
from src.observability import portal_log

load_env()
require_single_worker()
if enabled("FRAUD_CASCADE_QML_REQUIRE_SECRETS") and not os.getenv("DJANGO_SECRET_KEY", "").strip():
    raise RuntimeError("Set DJANGO_SECRET_KEY explicitly when FRAUD_CASCADE_QML_REQUIRE_SECRETS is enabled")
RUN = selected_run()
REPORTS = (RUN or ROOT) / "reports"
if "DJANGO_SECRET_KEY" not in os.environ:
    # Direct portal launches can bypass setup or use a pre-upgrade key file.
    ensure_credentials(principal=os.environ.get("FRAUD_CASCADE_QML_UI_PRINCIPAL") or "analyst")
    load_env()
SECRET_KEY = os.environ["DJANGO_SECRET_KEY"]
DEBUG = os.getenv("DJANGO_DEBUG", "0") == "1"
ALLOWED_HOSTS = [
    host.strip()
    for host in os.getenv("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",")
    if host.strip()
]


def loopback(host):
    if host.lower() in {"localhost", "[::1]", "::1"}:
        return True
    try:
        return ip_address(host).is_loopback
    except ValueError:
        return False


if not enabled("FRAUD_CASCADE_QML_ALLOW_REMOTE_PORTAL") and not all(map(loopback, ALLOWED_HOSTS)):
    portal_log.warning(
        "The portal has no login. Remote hosts require an authenticating reverse proxy. "
        "Staff mode only changes session settings."
    )
# Only enable behind a proxy that overwrites this header on every request.
PRODUCTION_HTTPS = os.getenv("DJANGO_TRUST_PROXY_HTTPS") == "1"
if PRODUCTION_HTTPS:
    DEBUG = False
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = True
    SECURE_HSTS_SECONDS = 31536000
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_HSTS_PRELOAD = True
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    CSRF_TRUSTED_ORIGINS = [
        origin.strip()
        for origin in os.getenv("DJANGO_CSRF_TRUSTED_ORIGINS", "").split(",")
        if origin.strip()
    ]
API_URL = os.getenv("FRAUD_CASCADE_QML_API_URL", "http://127.0.0.1:8000")
API_KEY = os.getenv("STUDIO_API_KEY", "")
ROOT_URLCONF = "urls"
INSTALLED_APPS = ["django.contrib.staticfiles"]
STATIC_URL = "/static/"
STATICFILES_DIRS = [BASE / "static"]
STATIC_ROOT = BASE / "collected"
MIDDLEWARE = [
    "src.observability.RequestMiddleware",
    "frontend.security.content_security_policy",
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE / "templates"],
    }
]
TEST_RUNNER = "test_runner.StudioRunner"
STATUS_FILE = ROOT / ".verification" / "django-tests.json"

INSTANCE = os.getenv("DESK_INSTANCE", "")
DEMO = RUN is None
DB_PATH = workspace_db()
ULB_PATH = ROOT / "data/raw/creditcard.csv"
SESSION_ENGINE = "django.contrib.sessions.backends.signed_cookies"
MIDDLEWARE.append("django.contrib.sessions.middleware.SessionMiddleware")
DATA_UPLOAD_MAX_NUMBER_FIELDS = 6000

# Django's default request error handlers can include sensitive raw paths.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"safe": {"class": "src.observability.DjangoErrorHandler"}},
    "loggers": {
        name: {"handlers": ["safe"], "level": "ERROR", "propagate": False}
        for name in ("django", "django.server")
    },
}
