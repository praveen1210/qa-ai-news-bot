"""Orchestration: fetch -> filter -> pre-rank -> curate -> card -> post -> remember.

Usage:  python -m newsbot.main [--dry-run] [--config-dir config] [--seen data/seen.json]
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from newsbot import card, curator, fetcher, filters, teams
from newsbot.store import SeenStore

log = logging.getLogger("newsbot")

IST = timezone(timedelta(hours=5, minutes=30), "IST")
ROOT = Path(__file__).resolve().parents[2]


@dataclass
class Settings:
    dry_run: bool = False
    model: str = curator.DEFAULT_MODEL
    max_items: int = 7
    lookback_hours: int = 24
    monday_lookback_hours: int = 72
    post_when_empty: bool = True
    webhook_url: str = ""
    github_token: str = ""
    config_dir: Path = ROOT / "config"
    seen_path: Path = ROOT / "data" / "seen.json"
    card_out: Path | None = None


@dataclass
class RunStats:
    feeds: int = 0
    failed_feeds: list[str] = field(default_factory=list)
    fetched: int = 0
    in_window: int = 0
    new: int = 0
    candidates: int = 0
    posted: int = 0
    used_ai: bool = False
    llm_error: str | None = None
    lookback_hours: int = 0
    outcome: str = ""
    seconds: float = 0.0


def _env_bool(name: str, default: bool) -> bool:
    value = os.environ.get(name, "").strip().lower()
    if not value:
        return default
    return value in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    value = os.environ.get(name, "").strip()
    try:
        return int(value) if value else default
    except ValueError:
        log.warning("Ignoring invalid %s=%r", name, value)
        return default


def load_settings(argv: list[str] | None = None) -> Settings:
    parser = argparse.ArgumentParser(description="Post the QA & AI daily digest to Teams.")
    parser.add_argument("--dry-run", action="store_true", help="print the card, post nothing")
    parser.add_argument("--config-dir", type=Path, default=ROOT / "config")
    parser.add_argument("--seen", type=Path, default=ROOT / "data" / "seen.json")
    parser.add_argument("--card-out", type=Path, help="also write the card JSON to this file")
    args = parser.parse_args(argv)
    return Settings(
        dry_run=args.dry_run or _env_bool("DRY_RUN", False),
        model=os.environ.get("MODEL_NAME", "").strip() or curator.DEFAULT_MODEL,
        max_items=max(1, _env_int("MAX_ITEMS", 7)),
        lookback_hours=_env_int("LOOKBACK_HOURS", 24),
        monday_lookback_hours=_env_int("MONDAY_LOOKBACK_HOURS", 72),
        post_when_empty=_env_bool("POST_WHEN_EMPTY", True),
        webhook_url=os.environ.get("TEAMS_WEBHOOK_URL", "https://default264b9899fe1b430b95092154878d57.74.environment.api.powerplatform.com:443/powerautomate/automations/direct/cu/00/workflows/c4df80b1eabb4ed99c7a6d1c974ef049/triggers/manual/paths/invoke?api-version=1&sp=%2Ftriggers%2Fmanual%2Frun&sv=1.0&sig=iamyhIdJWvm12GcyVfCKxKahCN1hJuhQFclmwRdHLGg").strip(),
        github_token=os.environ.get("GITHUB_TOKEN", "").strip(),
        config_dir=args.config_dir,
        seen_path=args.seen,
        card_out=args.card_out,
    )


def write_job_summary(stats: RunStats, settings: Settings) -> None:
    """FR-13: counts + failed feeds to the GitHub Actions job summary (or the log)."""
    lines = [
        "## QA & AI News Bot run",
        "",
        "| Metric | Value |",
        "| --- | --- |",
        f"| Outcome | {stats.outcome} |",
        f"| Mode | {'dry run' if settings.dry_run else 'live'} |",
        f"| Feeds read | {stats.feeds - len(stats.failed_feeds)} / {stats.feeds} |",
        f"| Entries fetched | {stats.fetched} |",
        f"| In {stats.lookback_hours} h window | {stats.in_window} |",
        f"| New (not posted before) | {stats.new} |",
        f"| Candidates sent to LLM | {stats.candidates} |",
        f"| Items posted | {stats.posted} |",
        f"| Curation | {('AI (' + settings.model + ')') if stats.used_ai else 'fallback'} |",
        f"| Run time | {stats.seconds:.1f} s |",
    ]
    if stats.failed_feeds:
        lines += ["", "**Failed feeds:** " + ", ".join(stats.failed_feeds)]
    if stats.llm_error:
        lines += ["", f"**LLM fallback reason:** `{stats.llm_error}`"]
    text = "\n".join(lines) + "\n"
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as fh:
            fh.write(text)
    else:
        log.info("Run summary:\n%s", text)


def run(settings: Settings, now: datetime | None = None) -> int:
    started = time.monotonic()
    now = now or datetime.now(UTC)
    now_local = now.astimezone(IST)
    stats = RunStats()

    # 1. Fetch
    feeds = fetcher.load_feeds(settings.config_dir / "feeds.yaml")
    topics = filters.load_topics(settings.config_dir / "topics.yaml")
    stats.feeds = len(feeds)
    result = fetcher.fetch_all(feeds)
    stats.failed_feeds = result.failed_feeds
    stats.fetched = len(result.items)

    # 2. Filter: window + dedupe
    stats.lookback_hours = filters.lookback_hours(
        now_local, settings.lookback_hours, settings.monday_lookback_hours
    )
    fresh = filters.within_window(result.items, now, stats.lookback_hours)
    stats.in_window = len(fresh)
    store = SeenStore.load(settings.seen_path)
    new_items = filters.dedupe(fresh, store.hashes())
    stats.new = len(new_items)

    # 3. Pre-rank, 4. Curate
    candidates = filters.pre_rank(new_items, topics)
    stats.candidates = len(candidates)
    chat = curator.make_github_models_chat(settings.github_token) if settings.github_token else None
    curation = curator.curate(candidates, settings.max_items, settings.model, chat)
    stats.used_ai = curation.used_ai
    stats.llm_error = curation.error if candidates else None

    # 5. Format
    payload: dict[str, Any] | None
    if curation.items:
        payload = card.build_card(
            curation.items, now_local, stats.fetched, curation.used_ai, stats.failed_feeds
        )
        # build_card may drop items to fit 25 KB; only remember what is on the card.
        posted_links = _links_on_card(payload, curation.items)
    elif settings.post_when_empty:
        payload = card.build_empty_card(now_local, stats.fetched)
        posted_links = []
    else:
        payload = None
        posted_links = []

    if payload is not None and settings.card_out:
        settings.card_out.write_text(json.dumps(payload, indent=2, ensure_ascii=False), "utf-8")

    # 6. Post, 7. Remember
    exit_code = 0
    if payload is None:
        stats.outcome = "skipped (no new items, POST_WHEN_EMPTY=false)"
        if not settings.dry_run:
            store.prune(now)
            store.save(now)  # keep-alive commit
    elif settings.dry_run:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        stats.posted = len(posted_links)
        stats.outcome = f"dry run: card printed ({card.card_size(payload)} bytes), nothing posted"
    else:
        try:
            teams.post_card(settings.webhook_url, payload)
        except teams.TeamsPostError as exc:
            log.error("%s", exc)
            stats.outcome = f"FAILED: {exc}"
            exit_code = 1
        else:
            stats.posted = len(posted_links)
            stats.outcome = "posted" if posted_links else "posted 'no updates' card"
            store.add(posted_links, now)
            removed = store.prune(now)
            store.save(now)
            log.info("seen.json updated: +%d, pruned %d", len(posted_links), removed)

    stats.seconds = time.monotonic() - started
    write_job_summary(stats, settings)
    return exit_code


def _links_on_card(payload: dict[str, Any], items: list[curator.DigestItem]) -> list[str]:
    text = json.dumps(payload, ensure_ascii=False)
    return [i.link for i in items if card.safe_link(i.link) in text]


def _use_os_trust_store() -> None:
    """Optional: on a corporate laptop with TLS inspection, `pip install truststore`
    makes HTTPS use the OS certificate store. Not needed on GitHub Actions."""
    try:
        import truststore
    except ImportError:
        return
    truststore.inject_into_ssl()


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stderr,
    )
    _use_os_trust_store()
    # Never echo the webhook through third-party debug logs.
    for noisy in ("urllib3", "httpx", "openai"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    return run(load_settings(argv))


if __name__ == "__main__":
    raise SystemExit(main())
