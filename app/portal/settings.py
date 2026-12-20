"""Compose the managed portal without changing standalone studio settings."""

import sys
from pathlib import Path

# Inherit the production HTTPS branch and CSP middleware for all managed routes.
from frontend.settings import *
from frontend.settings import BASE, TEMPLATES

# Standalone studio modules use imports relative to the manage.py directory.
sys.path.insert(0, str(BASE))
ROOT_URLCONF = "app.portal.urls"
TEMPLATES = [
    {
        **TEMPLATES[0],
        "DIRS": [Path(__file__).parent / "templates", *TEMPLATES[0]["DIRS"]],
        "OPTIONS": {"context_processors": ["app.portal.views.navigation"]},
    }
]
CACHES = {
    "default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"},
    "uploads": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "portal-previews",
        "TIMEOUT": 900,
        "OPTIONS": {"MAX_ENTRIES": 8},
    },
}
