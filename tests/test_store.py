from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from newsbot.store import SeenStore

NOW = datetime(2026, 12, 7, 4, 0, tzinfo=UTC)


def test_missing_file_creates_on_save(tmp_path: Path) -> None:
    path = tmp_path / "data" / "seen.json"
    store = SeenStore.load(path)
    assert store.items == {}
    store.add(["https://example.com/a"], NOW)
    store.save(NOW)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["version"] == 1
    assert data["last_run"] == NOW.isoformat()
    assert len(data["items"]) == 1


def test_roundtrip_and_contains(tmp_path: Path) -> None:
    path = tmp_path / "seen.json"
    store = SeenStore.load(path)
    store.add(["https://example.com/a/?utm_source=x"], NOW)
    store.save()
    again = SeenStore.load(path)
    assert again.contains("https://example.com/a")
    assert not again.contains("https://example.com/b")


def test_prune_older_than_30_days(tmp_path: Path) -> None:
    store = SeenStore(tmp_path / "s.json")
    store.add(["https://example.com/old"], NOW - timedelta(days=31))
    store.add(["https://example.com/recent"], NOW - timedelta(days=29))
    store.items["broken"] = {"url": "x", "posted_at": "not-a-date"}
    removed = store.prune(NOW)
    assert removed == 2
    assert store.contains("https://example.com/recent")
    assert not store.contains("https://example.com/old")


def test_corrupt_file_is_treated_as_empty(tmp_path: Path) -> None:
    path = tmp_path / "seen.json"
    path.write_text("{not json", encoding="utf-8")
    assert SeenStore.load(path).items == {}
