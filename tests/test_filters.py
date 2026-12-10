from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from conftest import make_item
from newsbot.filters import (
    Topics,
    dedupe,
    load_topics,
    lookback_hours,
    normalize_url,
    pre_rank,
    url_hash,
    within_window,
)

NOW = datetime(2026, 12, 8, 4, 0, tzinfo=UTC)  # Tuesday


def test_lookback_monday_and_weekday() -> None:
    monday = datetime(2026, 12, 7, 9, 0)
    tuesday = datetime(2026, 12, 8, 9, 0)
    assert lookback_hours(monday) == 72
    assert lookback_hours(tuesday) == 24
    assert lookback_hours(tuesday, base_hours=48) == 48
    assert lookback_hours(monday, base_hours=96) == 96


def test_within_window() -> None:
    fresh = make_item(1, published=NOW - timedelta(hours=2))
    old = make_item(2, published=NOW - timedelta(hours=30))
    weekend = make_item(3, published=NOW - timedelta(hours=60))
    assert within_window([fresh, old, weekend], NOW, 24) == [fresh]
    assert within_window([fresh, old, weekend], NOW, 72) == [fresh, old, weekend]


def test_normalize_url() -> None:
    a = "http://www.Example.com/post/1/?utm_source=x&utm_medium=y&b=2&a=1#frag"
    assert normalize_url(a) == "https://example.com/post/1?a=1&b=2"
    assert normalize_url("https://example.com/post/1/") == normalize_url(
        "https://example.com/post/1"
    )
    assert url_hash(a) == url_hash("https://example.com/post/1?b=2&a=1")


def test_dedupe_against_seen_and_batch() -> None:
    a, b = make_item(1), make_item(2)
    dup = make_item(2)
    dup.link = b.link + "?utm_campaign=z"
    seen = {url_hash(a.link)}
    assert dedupe([a, b, dup], seen) == [b]


def test_pre_rank_scores_and_excludes() -> None:
    topics = Topics(keywords=["playwright", "llm"], include=["release"], exclude=["webinar"])
    hit = make_item(1, title="Playwright release v1.60", summary="new llm features")
    meh = make_item(2, title="Something else", summary="nothing")
    excluded = make_item(3, title="Playwright webinar", summary="join")
    ranked = pre_rank([meh, hit, excluded], topics)
    assert ranked == [hit, meh]
    assert hit.score > meh.score == 0


def test_pre_rank_caps_candidates_and_per_source() -> None:
    topics = Topics(max_candidates=5, max_per_source=2)
    items = [make_item(i, source="Busy") for i in range(10)] + [make_item(99, source="Other")]
    ranked = pre_rank(items, topics)
    assert len(ranked) == 3
    assert sum(1 for i in ranked if i.source == "Busy") == 2


def test_load_topics(tmp_path: Path) -> None:
    cfg = tmp_path / "topics.yaml"
    cfg.write_text("keywords: [Playwright, ' LLM ']\nexclude: [Hiring]\n", encoding="utf-8")
    t = load_topics(cfg)
    assert t.keywords == ["playwright", "llm"]
    assert t.exclude == ["hiring"]
    assert t.max_candidates == 30
