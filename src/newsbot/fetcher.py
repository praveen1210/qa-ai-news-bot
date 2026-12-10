"""Fetch RSS/Atom feeds listed in config/feeds.yaml and turn them into Items."""

from __future__ import annotations

import html
import logging
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import feedparser
import requests
import yaml

from newsbot import CATEGORIES

log = logging.getLogger(__name__)

FEED_TIMEOUT_SECONDS = 10
SUMMARY_MAX_CHARS = 400
USER_AGENT = "Mozilla/5.0 (compatible; qa-ai-news-bot/1.0)"
FEED_ACCEPT = "application/rss+xml, application/atom+xml, application/xml;q=0.9, */*;q=0.8"

_TAG_RE = re.compile(r"<[^>]+>")
_SCRIPT_RE = re.compile(r"<(script|style)\b.*?</\1>", re.IGNORECASE | re.DOTALL)
_WS_RE = re.compile(r"\s+")


@dataclass(frozen=True)
class Feed:
    name: str
    url: str
    category: str


@dataclass
class Item:
    title: str
    link: str
    source: str
    category: str
    published: datetime
    summary: str = ""
    score: float = field(default=0.0, compare=False)


@dataclass
class FetchResult:
    items: list[Item]
    failed_feeds: list[str]


def load_feeds(path: Path) -> list[Feed]:
    """Read the feed list. Feeds with an unknown category fall back to 'AI'."""
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    feeds: list[Feed] = []
    for raw in data.get("feeds", []):
        name = str(raw.get("name", "")).strip()
        url = str(raw.get("url", "")).strip()
        category = str(raw.get("category", "")).strip()
        if not name or not url:
            log.warning("Skipping feed entry without name/url: %r", raw)
            continue
        if category not in CATEGORIES:
            log.warning("Feed %s has unknown category %r; using 'AI'", name, category)
            category = "AI"
        feeds.append(Feed(name=name, url=url, category=category))
    return feeds


def clean_text(raw: str | None, max_chars: int = SUMMARY_MAX_CHARS) -> str:
    """Strip HTML, unescape entities, collapse whitespace and truncate."""
    if not raw:
        return ""
    text = _SCRIPT_RE.sub(" ", raw)
    text = _TAG_RE.sub(" ", text)
    text = html.unescape(text)
    text = _WS_RE.sub(" ", text).strip()
    if len(text) > max_chars:
        text = text[: max_chars - 1].rstrip() + "…"
    return text


def _entry_datetime(entry: Any) -> datetime | None:
    for key in ("published_parsed", "updated_parsed", "created_parsed"):
        value = entry.get(key)
        if value:
            try:
                # Build directly: fromtimestamp() fails on Windows for very old
                # placeholder dates such as year 0001.
                return datetime(*value[:6], tzinfo=UTC)
            except (TypeError, ValueError):
                return None
    return None


def parse_feed(content: bytes | str, feed: Feed) -> list[Item]:
    """Parse raw feed bytes into Items. Raises ValueError if nothing parseable."""
    parsed = feedparser.parse(content)
    if parsed.bozo and not parsed.entries:
        raise ValueError(f"unparseable feed: {parsed.get('bozo_exception')!r}")
    items: list[Item] = []
    for entry in parsed.entries:
        link = str(entry.get("link", "")).strip()
        title = clean_text(entry.get("title"), max_chars=200)
        published = _entry_datetime(entry)
        if not link or not title or published is None:
            continue
        if not link.startswith(("http://", "https://")):
            continue
        summary_src = entry.get("summary")
        if not summary_src and entry.get("content"):
            summary_src = entry["content"][0].get("value")
        items.append(
            Item(
                title=title,
                link=link,
                source=feed.name,
                category=feed.category,
                published=published,
                summary=clean_text(summary_src),
            )
        )
    return items


def fetch_feed(feed: Feed, session: requests.Session | None = None) -> list[Item]:
    http = session or requests.Session()
    resp = http.get(
        feed.url,
        timeout=FEED_TIMEOUT_SECONDS,
        headers={"User-Agent": USER_AGENT, "Accept": FEED_ACCEPT},
    )
    resp.raise_for_status()
    return parse_feed(resp.content, feed)


def fetch_all(feeds: list[Feed], session: requests.Session | None = None) -> FetchResult:
    """Fetch every feed; a failing feed is logged and skipped (FR-03)."""
    http = session or requests.Session()
    items: list[Item] = []
    failed: list[str] = []
    for feed in feeds:
        try:
            got = fetch_feed(feed, http)
        except Exception as exc:  # noqa: BLE001 - one bad feed must not stop the run
            log.warning("Feed failed: %s (%s)", feed.name, type(exc).__name__)
            failed.append(feed.name)
            continue
        log.info("Fetched %d entries from %s", len(got), feed.name)
        items.extend(got)
    return FetchResult(items=items, failed_feeds=failed)
