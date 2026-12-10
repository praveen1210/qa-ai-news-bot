from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from newsbot.fetcher import Item

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def fixtures_dir() -> Path:
    return FIXTURES


def make_item(
    n: int,
    *,
    title: str | None = None,
    summary: str = "",
    category: str = "AI",
    source: str = "Src",
    published: datetime | None = None,
) -> Item:
    return Item(
        title=title or f"Title {n}",
        link=f"https://example.com/post/{n}",
        source=source,
        category=category,
        published=published or datetime(2026, 12, 7, 1, 0, tzinfo=UTC),
        summary=summary or f"Summary {n}",
    )
