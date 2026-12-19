import os
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
ROOT = BASE.parent
sys.path.insert(0, str(ROOT))
from src.local_config import ensure_credentials, load_env, selected_run, workspace_db

load_env()
RUN = selected_run()
REPORTS = (RUN or ROOT) / "reports"
if "DJANGO_SECRET_KEY" not in os.environ:
    # Direct portal launches can bypass setup or use a pre-upgrade key file.
    ensure_credentials(principal=os.environ.get("CODERED_UI_PRINCIPAL") or "analyst")
    load_env()
SECRET_KEY = os.environ["DJANGO_SECRET_KEY"]
DEBUG = os.getenv("DJANGO_DEBUG", "0") == "1"
ALLOWED_HOSTS = [
    host.strip()
    for host in os.getenv("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",")
    if host.strip()
]
# Only enable behind a proxy that overwrites this header on every request.
if os.getenv("DJANGO_TRUST_PROXY_HTTPS") == "1":
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
API_URL = os.getenv("CODERED_API_URL", "http://127.0.0.1:8000")
API_KEY = os.getenv("STUDIO_API_KEY", "")
ROOT_URLCONF = "urls"
INSTALLED_APPS = ["django.contrib.staticfiles"]
STATIC_URL = "/static/"
STATICFILES_DIRS = [BASE / "static"]
STATIC_ROOT = BASE / "collected"
MIDDLEWARE = [
    "src.observability.RequestMiddleware",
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
