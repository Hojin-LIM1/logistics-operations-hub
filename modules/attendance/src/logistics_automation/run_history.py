"""Privacy-conscious execution history shared with the unified launcher."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable


_WRITE_LOCK = threading.Lock()


def new_run_id() -> str:
    return str(uuid.uuid4())


def input_fingerprints(paths: Iterable[Path]) -> list[dict[str, str]]:
    """Return basenames and hashes only; never persist full user paths or row data."""

    fingerprints: list[dict[str, str]] = []
    for supplied_path in paths:
        path = Path(supplied_path)
        item = {"name": path.name, "sha256": "unavailable"}
        try:
            digest = hashlib.sha256()
            with path.open("rb") as source:
                for chunk in iter(lambda: source.read(1024 * 1024), b""):
                    digest.update(chunk)
            item["sha256"] = digest.hexdigest()
        except OSError:
            pass
        fingerprints.append(item)
    return fingerprints


def append_history(
    *,
    run_id: str,
    action: str,
    status: str,
    summary: str,
    inputs: list[dict[str, str]] | None = None,
) -> bool:
    """Append one JSONL event. History failures never invalidate office output."""

    history_root = os.environ.get("LOGISTICS_HISTORY_DIR", "").strip()
    if not history_root:
        local_root = os.environ.get("LOCALAPPDATA", "").strip()
        if not local_root:
            return False
        history_root = str(Path(local_root) / "LogisticsOperationsHub" / "history")

    event: dict[str, object] = {
        "schema_version": 1,
        "event_id": str(uuid.uuid4()),
        "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "run_id": run_id,
        "module": "attendance",
        "action": action,
        "status": status,
        "summary": summary,
        "host": platform.node(),
        "app_version": "3.0.0a1-refactor",
    }
    if inputs is not None:
        event["inputs"] = inputs

    try:
        root = Path(history_root).expanduser().resolve()
        root.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n"
        with _WRITE_LOCK, (root / "attendance.jsonl").open("a", encoding="utf-8") as target:
            target.write(payload)
        return True
    except OSError:
        return False
