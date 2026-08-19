"""Append privacy-conscious domain events for the unified local launcher."""

from __future__ import annotations

import json
import os
import platform
import threading
import uuid
from datetime import UTC, datetime
from pathlib import Path

from config.version import VERSION

_WRITE_LOCK = threading.Lock()


def append_history(
    *,
    action: str,
    status: str,
    summary: str,
    entity_id: str = "",
    request_id: str = "",
    module: str = "operations",
) -> bool:
    history_root = os.environ.get("LOGISTICS_HISTORY_DIR", "").strip()
    if not history_root:
        local_root = os.environ.get("LOCALAPPDATA", "").strip()
        if not local_root:
            return False
        history_root = str(Path(local_root) / "PMSInventoryOperationsHub" / "history")

    event = {
        "schema_version": 1,
        "event_id": str(uuid.uuid4()),
        "timestamp": datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "run_id": str(uuid.uuid4()),
        "module": module,
        "action": action,
        "status": status,
        "summary": summary,
        "host": platform.node(),
        "app_version": VERSION,
    }
    if entity_id:
        event["entity_id"] = entity_id
    if request_id:
        event["request_id"] = request_id

    try:
        root = Path(history_root).expanduser().resolve()
        root.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n"
        history_file = root / "operations.jsonl"
        with _WRITE_LOCK:
            if history_file.exists() and history_file.stat().st_size >= 10 * 1024 * 1024:
                oldest = root / "operations.5.jsonl"
                if oldest.exists():
                    oldest.unlink()
                for index in range(4, 0, -1):
                    source = root / f"operations.{index}.jsonl"
                    if source.exists():
                        source.replace(root / f"operations.{index + 1}.jsonl")
                history_file.replace(root / "operations.1.jsonl")
            with history_file.open("a", encoding="utf-8") as target:
                target.write(payload)
        return True
    except OSError:
        return False
