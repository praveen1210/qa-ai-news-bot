from __future__ import annotations

from pathlib import Path

import requests
import responses

from newsbot.fetcher import Feed, clean_text, fetch_all, load_feeds, parse_feed

RSS = Feed("Selenium blog", "https://feeds.test/rss", "Testing tools")
ATOM = Feed("Playwright releases", "https://feeds.test/atom", "Testing tools")


def test_parse_rss(fixtures_dir: Path) -> None:
    items = parse_feed((fixtures_dir / "sample_rss.xml").read_bytes(), RSS)
    assert len(items) == 3  # undated entry dropped; year-0001 entry parsed, not crashing
    assert items[2].published.year == 1
    first = items[0]
    assert first.title == "Selenium 4.30 & Grid improvements"
    assert first.source == "Selenium blog"
    assert first.category == "Testing tools"
    assert first.published.tzinfo is not None
    assert "<" not in first.summary and "alert" not in first.summary
    assert "BiDi" in first.summary


def test_parse_atom(fixtures_dir: Path) -> None:
    items = parse_feed((fixtures_dir / "sample_atom.xml").read_bytes(), ATOM)
    assert [i.title for i in items] == ["v1.60.0", "v1.59.1"]
    assert items[0].link == "https://github.com/microsoft/playwright/releases/tag/v1.60.0"
    assert "flaky test detection" in items[0].summary
    assert "<h2>" not in items[0].summary


def test_clean_text_truncates() -> None:
    assert clean_text("<p>a &amp; b</p>") == "a & b"
    assert len(clean_text("x" * 1000, max_chars=50)) == 50
    assert clean_text(None) == ""


@responses.activate
def test_fetch_all_skips_failing_feeds(fixtures_dir: Path) -> None:
    responses.add(responses.GET, RSS.url, body=(fixtures_dir / "sample_rss.xml").read_bytes())
    responses.add(responses.GET, ATOM.url, body=requests.exceptions.ReadTimeout())
    bad = Feed("Broken", "https://feeds.test/bad", "AI")
    responses.add(responses.GET, bad.url, body=b"this is not xml at all <<<")
    gone = Feed("Gone", "https://feeds.test/404", "AI")
    responses.add(responses.GET, gone.url, status=404)

    result = fetch_all([RSS, ATOM, bad, gone])

    assert len(result.items) == 3
    assert result.failed_feeds == ["Playwright releases", "Broken", "Gone"]


def test_load_feeds(tmp_path: Path) -> None:
    cfg = tmp_path / "feeds.yaml"
    cfg.write_text(
        "feeds:\n"
        "  - {name: A, url: 'https://a.test/feed', category: Testing tools}\n"
        "  - {name: B, url: 'https://b.test/feed', category: Weird}\n"
        "  - {name: '', url: 'https://c.test/feed', category: AI}\n",
        encoding="utf-8",
    )
    feeds = load_feeds(cfg)
    assert [f.name for f in feeds] == ["A", "B"]
    assert feeds[1].category == "AI"


def test_repo_feeds_config_is_valid() -> None:
    root = Path(__file__).resolve().parents[1]
    feeds = load_feeds(root / "config" / "feeds.yaml")
    assert len(feeds) >= 5
