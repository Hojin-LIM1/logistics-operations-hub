"""Loopback-only WSGI entry point with admin static-file support."""

import os

from django.contrib.staticfiles.handlers import StaticFilesHandler
from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings_local")

application = StaticFilesHandler(get_wsgi_application())
