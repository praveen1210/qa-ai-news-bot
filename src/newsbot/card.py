"""Build the Adaptive Card (v1.4) envelope for the Teams Workflows webhook."""

from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any
from urllib.parse import quote

from newsbot import CATEGORIES
from newsbot.curator import DigestItem

MAX_CARD_BYTES = 25 * 1024
_MD_SPECIAL = re.compile(r"([\\`*_\[\]<>])")
_TAG_RE = re.compile(r"<[^>]+>")


def escape_md(text: str) -> str:
    """Remove any HTML and backslash-escape Markdown special characters."""
    text = _TAG_RE.sub("", text)
    text = " ".join(text.split())
    return _MD_SPECIAL.sub(r"\\\1", text)


def safe_link(url: str) -> str:
    """Percent-encode characters that would break a Markdown link target."""
    return quote(url.strip(), safe=":/?&=%#@+,;~-._!$'*")  # parentheses and spaces encoded


def _text(text: str, **extra: Any) -> dict[str, Any]:
    block: dict[str, Any] = {"type": "TextBlock", "text": text, "wrap": True}
    block.update(extra)
    return block


def _item_blocks(item: DigestItem) -> list[dict[str, Any]]:
    blocks = [
        _text(
            f"**[{escape_md(item.title)}]({safe_link(item.link)})** · {escape_md(item.source)}",
            spacing="Medium",
        )
    ]
    if item.summary:
        blocks.append(_text(f"Summary: {escape_md(item.summary)}", spacing="Small"))
    if item.why:
        why = f"Why it matters: {escape_md(item.why)}"
        blocks.append(_text(why, spacing="None", isSubtle=True))
    return blocks


def _envelope(body: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "type": "message",
        "attachments": [
            {
                "contentType": "application/vnd.microsoft.card.adaptive",
                "content": {
                    "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
                    "type": "AdaptiveCard",
                    "version": "1.4",
                    "msteams": {"width": "Full"},
                    "body": body,
                },
            }
        ],
    }


def card_size(payload: dict[str, Any]) -> int:
    return len(json.dumps(payload, ensure_ascii=False).encode("utf-8"))


def header_text(date_local: datetime) -> str:
    return f"QA & AI Daily — {date_local.strftime('%a')} {date_local.day} {date_local:%b %Y}"


def build_card(
    items: list[DigestItem],
    date_local: datetime,
    scanned: int,
    used_ai: bool,
    failed_feeds: list[str] | None = None,
) -> dict[str, Any]:
    """One card: date header, items grouped by category, footer with counts.

    Items are dropped from the end until the card fits in 25 KB."""
    items = list(items)
    while True:
        body: list[dict[str, Any]] = [
            _text(header_text(date_local), size="Large", weight="Bolder", wrap=False)
        ]
        for category in CATEGORIES:
            group = [i for i in items if i.category == category]
            if not group:
                continue
            body.append(_text(category, weight="Bolder", spacing="Large", color="Accent"))
            for item in group:
                body.extend(_item_blocks(item))
        footer = f"Scanned {scanned} items · {len(items)} picked"
        footer += " · AI-curated" if used_ai else " · AI summaries unavailable today"
        if failed_feeds:
            footer += f" · {len(failed_feeds)} feed(s) unavailable"
        body.append(_text(footer, size="Small", isSubtle=True, spacing="Large", separator=True))
        payload = _envelope(body)
        if card_size(payload) <= MAX_CARD_BYTES or not items:
            return payload
        items.pop()


def build_empty_card(date_local: datetime, scanned: int) -> dict[str, Any]:
    """FR-11: short 'no updates' card."""
    return _envelope(
        [
            _text(header_text(date_local), size="Large", weight="Bolder", wrap=False),
            _text("No major updates today. ☕"),
            _text(f"Scanned {scanned} items", size="Small", isSubtle=True, spacing="Large"),
        ]
    )
