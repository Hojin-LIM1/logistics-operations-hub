"""Hardened single-PC settings for the Logistics Operations Hub.

This profile is intentionally different from the HTTPS production profile. The
desktop bundle binds only to loopback, serializes SQLite writers, and stores
mutable data outside the application directory.
"""

import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

from config.settings import *  # noqa: F403

DEBUG = False
ALLOWED_HOSTS = ["127.0.0.1", "localhost"]

SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "")
if len(SECRET_KEY) < 50:
    raise ImproperlyConfigured(
        "The local profile requires an installation-specific DJANGO_SECRET_KEY."
    )

data_dir_value = os.getenv("LOGISTICS_DATA_DIR", "")
if not data_dir_value:
    raise ImproperlyConfigured("LOGISTICS_DATA_DIR is required for the local profile.")

DATA_DIR = Path(data_dir_value).expanduser().resolve()
DATA_DIR.mkdir(parents=True, exist_ok=True)

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": DATA_DIR / "operations.sqlite3",
        "OPTIONS": {
            "timeout": 20,
            # The local server runs with one request thread. BEGIN IMMEDIATE also
            # makes the single-writer contract explicit for management commands.
            "transaction_mode": "IMMEDIATE",
        },
    }
}

STATIC_ROOT = DATA_DIR / "staticfiles"
MEDIA_ROOT = DATA_DIR / "media"

SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"
