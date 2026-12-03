"""Append-only audit journal adapted from MathAdventurer/video-security-agent.

Copyright (c) 2026 Xudong Wang. Licensed under the MIT License; see
THIRD_PARTY_NOTICES.md. Changes: integrated as a project-local journal and
made tolerant of a trailing partial line after an interrupted write.
"""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class EventStore:
    """Append and read structured audit events in JSONL format."""

    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._seq = self._last_seq()

    def _last_seq(self) -> int:
        if not self.path.exists():
            return 0
        latest = 0
        for line in self.path.read_text(encoding="utf-8").splitlines():
            try:
                latest = int(json.loads(line).get("seq", latest))
            except (json.JSONDecodeError, TypeError, ValueError):
                continue
        return latest

    def append(self, event_type: str, data: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            self._seq += 1
            event = {
                "seq": self._seq,
                "time": datetime.now(timezone.utc).isoformat(),
                "type": event_type,
                "data": data,
            }
            with self.path.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(event, ensure_ascii=False, default=str) + "\n")
            return event

    def read_all(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        events = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return events
