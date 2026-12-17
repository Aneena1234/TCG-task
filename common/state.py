"""Persistent idempotency ledger: never post the same story twice."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

from common.logging import get_logger

log = get_logger("state")


class StateStore:
    def __init__(self, path: str | Path, *, dry_run: bool = False):
        self.path = Path(path)
        self.dry_run = dry_run
        self.data: dict[str, Any] = {"version": 1, "posted": {}}
        if self.path.exists():
            try:
                loaded = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict) and isinstance(loaded.get("posted"), dict):
                    self.data = loaded
            except (json.JSONDecodeError, OSError) as exc:
                log.warning("Could not read state file %s: %s; starting fresh", self.path, exc)

    @property
    def posted_ids(self) -> set[str]:
        return set(self.data["posted"])

    def is_posted(self, article_id: str) -> bool:
        return article_id in self.data["posted"]

    def mark_posted(self, article_id: str, metadata: dict[str, Any] | None = None) -> None:
        if self.dry_run:
            log.info("[dry-run] would mark %s as posted", article_id)
            return
        self.data["posted"][article_id] = {
            **(metadata or {}),
            "posted_at": (metadata or {}).get("posted_at"),
        }
        self.save()

    def save(self) -> None:
        if self.dry_run:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=self.path.parent, delete=False, suffix=".tmp"
        ) as handle:
            json.dump(self.data, handle, indent=2, sort_keys=True)
            handle.write("\n")
            temp_path = Path(handle.name)
        temp_path.replace(self.path)
        log.debug("State saved to %s (%d posted)", self.path, len(self.data["posted"]))
