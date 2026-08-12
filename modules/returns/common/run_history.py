"""Append privacy-conscious domain events for the unified local launcher."""

from __future__ import annotations

import json
import os
import platform
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path


_WRITE_LOCK = threading.Lock()


def append_history(
    *,
    action: str,
    status: str,
    summary: str,
    entity_id: str = "",
) -> bool:
    history_root = os.environ.get("LOGISTICS_HISTORY_DIR", "").strip()
    if not history_root:
        local_root = os.environ.get("LOCALAPPDATA", "").strip()
        if not local_root:
            return False
        history_root = str(Path(local_root) / "LogisticsOperationsHub" / "history")

    event = {
        "schema_version": 1,
        "event_id": str(uuid.uuid4()),
        "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "run_id": str(uuid.uuid4()),
        "module": "returns",
        "action": action,
        "status": status,
        "summary": summary,
        "host": platform.node(),
        "app_version": "0.2.3-refactor",
    }
    if entity_id:
        event["entity_id"] = entity_id

    try:
        root = Path(history_root).expanduser().resolve()
        root.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n"
        with _WRITE_LOCK, (root / "returns.jsonl").open("a", encoding="utf-8") as target:
            target.write(payload)
        return True
    except OSError:
        return False
