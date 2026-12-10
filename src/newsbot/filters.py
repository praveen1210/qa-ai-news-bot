"""Freshness window, URL normalisation/dedupe and keyword pre-ranking."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import yaml

if TYPE_CHECKING:
    from newsbot.fetcher import Item

TRACKING_PARAMS = {"fbclid", "gclid", "mc_cid", "mc_eid", "ref", "ref_src", "igshid", "si"}
MONDAY = 0


@dataclass
class Topics:
    keywords: list[str] = field(default_factory=list)
    include: list[str] = field(default_factory=list)
    exclude: list[str] = field(default_factory=list)
    keyword_weight: float = 1.0
    include_weight: float = 3.0
    max_candidates: int = 30
    max_per_source: int = 8


def load_topics(path: Path) -> Topics:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}

    def words(key: str) -> list[str]:
        return [str(w).lower().strip() for w in data.get(key, []) or [] if str(w).strip()]

    return Topics(
        keywords=words("keywords"),
        include=words("include"),
        exclude=words("exclude"),
        keyword_weight=float(data.get("keyword_weight", 1)),
        include_weight=float(data.get("include_weight", 3)),
        max_candidates=int(data.get("max_candidates", 30)),
        max_per_source=int(data.get("max_per_source", 8)),
    )


# ---------------------------------------------------------------- window

def lookback_hours(now_local: datetime, base_hours: int = 24, monday_hours: int = 72) -> int:
    """24 h normally; on Monday cover the weekend (FR-04)."""
    if now_local.weekday() == MONDAY:
        return max(base_hours, monday_hours)
    return base_hours


def within_window(items: list[Item], now: datetime, hours: int) -> list[Item]:
    cutoff = now - timedelta(hours=hours)
    return [i for i in items if cutoff <= i.published <= now + timedelta(hours=1)]


# ---------------------------------------------------------------- dedupe

def normalize_url(url: str) -> str:
    """Lower-case scheme/host, drop fragment, utm_* and other tracking params,
    sort the query and remove a trailing slash (FR-05)."""
    parts = urlsplit(url.strip())
    scheme = (parts.scheme or "https").lower()
    if scheme == "http":
        scheme = "https"
    host = parts.netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    query = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if not k.lower().startswith("utm_") and k.lower() not in TRACKING_PARAMS
    ]
    path = parts.path.rstrip("/") or ""
    return urlunsplit((scheme, host, path, urlencode(sorted(query)), ""))


def url_hash(url: str) -> str:
    return hashlib.sha256(normalize_url(url).encode("utf-8")).hexdigest()[:16]


def dedupe(items: list[Item], seen_hashes: set[str]) -> list[Item]:
    """Drop items already posted, and duplicates within this batch."""
    out: list[Item] = []
    batch: set[str] = set()
    for item in items:
        h = url_hash(item.link)
        if h in seen_hashes or h in batch:
            continue
        batch.add(h)
        out.append(item)
    return out


# ---------------------------------------------------------------- ranking

def score_item(item: Item, topics: Topics) -> float | None:
    """Keyword score, or None if an exclude word matches."""
    text = f"{item.title} {item.summary}".lower()
    if any(word in text for word in topics.exclude):
        return None
    score = sum(topics.keyword_weight for kw in topics.keywords if kw in text)
    score += sum(topics.include_weight for kw in topics.include if kw in text)
    # Title matches count double: they are the strongest signal.
    title = item.title.lower()
    score += sum(topics.keyword_weight for kw in topics.keywords if kw in title)
    return score


def pre_rank(items: list[Item], topics: Topics) -> list[Item]:
    """Score, drop excluded, sort by score then recency, keep top N (FR-06)."""
    ranked: list[Item] = []
    for item in items:
        s = score_item(item, topics)
        if s is None:
            continue
        item.score = s
        ranked.append(item)
    ranked.sort(key=lambda i: (i.score, i.published), reverse=True)
    # Cap items per source so one busy feed can't crowd out the rest.
    per_source: dict[str, int] = {}
    capped: list[Item] = []
    for item in ranked:
        n = per_source.get(item.source, 0)
        if n >= topics.max_per_source:
            continue
        per_source[item.source] = n + 1
        capped.append(item)
    return capped[: topics.max_candidates]
