import json
import os
import subprocess
import sys
from pathlib import Path


def test_local_profile_is_hardened_and_uses_external_immediate_sqlite(tmp_path):
    project_root = Path(__file__).resolve().parents[1]
    data_dir = tmp_path / "local-data"
    env = os.environ.copy()
    env.update(
        {
            "DJANGO_SETTINGS_MODULE": "config.settings_local",
            "DJANGO_SECRET_KEY": "test-local-secret-abcdefghijklmnopqrstuvwxyz-0123456789",
            "LOGISTICS_DATA_DIR": str(data_dir),
            "DB_ENGINE": "sqlite",
        }
    )
    script = """
import json
import django
django.setup()
from django.conf import settings
from django.db import connection
print(json.dumps({
    "debug": settings.DEBUG,
    "host": settings.ALLOWED_HOSTS,
    "database": str(settings.DATABASES["default"]["NAME"]),
    "transaction_mode": settings.DATABASES["default"]["OPTIONS"]["transaction_mode"],
    "select_for_update": connection.features.has_select_for_update,
}))
"""
    completed = subprocess.run(
        [sys.executable, "-c", script],
        cwd=project_root,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    payload = json.loads(completed.stdout.strip())
    assert payload["debug"] is False
    assert payload["host"] == ["127.0.0.1", "localhost"]
    assert Path(payload["database"]) == data_dir / "operations.sqlite3"
    assert payload["transaction_mode"] == "IMMEDIATE"
    assert payload["select_for_update"] is False
