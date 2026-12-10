"""Read, update and prune data/seen.json (posted URL hashes + dates)."""

from __future__ import annotations

import json
import logging
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from pathlib import Path

from newsbot.filters import url_hash

log = logging.getLogger(__name__)

RETENTION_DAYS = 30


class SeenStore:
    """Map of url-hash -> {url, posted_at}. Missing file means empty store."""

    def __init__(self, path: Path, items: dict[str, dict[str, str]] | None = None) -> None:
        self.path = path
        self.items: dict[str, dict[str, str]] = items or {}

    @classmethod
    def load(cls, path: Path) -> SeenStore:
        if not path.exists():
            return cls(path)
        try:
            data = json.loads(path.read_text(encoding="utf-8") or "{}")
        except json.JSONDecodeError:
            log.warning("seen.json is corrupt; starting with an empty store")
            return cls(path)
        items = data.get("items", {}) if isinstance(data, dict) else {}
        return cls(path, items if isinstance(items, dict) else {})

    def hashes(self) -> set[str]:
        return set(self.items)

    def contains(self, url: str) -> bool:
        return url_hash(url) in self.items

    def add(self, urls: Iterable[str], now: datetime | None = None) -> None:
        stamp = (now or datetime.now(UTC)).isoformat()
        for url in urls:
            self.items[url_hash(url)] = {"url": url, "posted_at": stamp}

    def prune(self, now: datetime | None = None, days: int = RETENTION_DAYS) -> int:
        """Drop entries older than `days`. Returns the number removed."""
        cutoff = (now or datetime.now(UTC)) - timedelta(days=days)
        keep: dict[str, dict[str, str]] = {}
        for key, entry in self.items.items():
            try:
                posted = datetime.fromisoformat(entry["posted_at"])
            except (KeyError, TypeError, ValueError):
                continue
            if posted.tzinfo is None:
                posted = posted.replace(tzinfo=UTC)
            if posted >= cutoff:
                keep[key] = entry
        removed = len(self.items) - len(keep)
        self.items = keep
        return removed

    def save(self, now: datetime | None = None) -> None:
        """Write the file. `last_run` changes every run, so the daily commit keeps
        the repo active and GitHub never pauses the schedule."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": 1,
            "last_run": (now or datetime.now(UTC)).isoformat(),
            "items": dict(sorted(self.items.items())),
        }
        self.path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
