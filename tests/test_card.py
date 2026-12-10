from __future__ import annotations

from datetime import datetime

from newsbot.card import (
    MAX_CARD_BYTES,
    build_card,
    build_empty_card,
    card_size,
    escape_md,
    safe_link,
)
from newsbot.curator import DigestItem

DATE = datetime(2026, 12, 7, 9, 0)


def item(n: int, category: str = "AI", **kw: str) -> DigestItem:
    return DigestItem(
        title=kw.get("title", f"Title {n}"),
        link=kw.get("link", f"https://example.com/{n}"),
        source="Src",
        category=category,
        summary=kw.get("summary", "Summary."),
        why=kw.get("why", "Why."),
    )


def texts(payload: dict) -> list[str]:
    return [b["text"] for b in payload["attachments"][0]["content"]["body"]]


def test_envelope_shape() -> None:
    payload = build_card([item(1)], DATE, scanned=40, used_ai=True)
    assert payload["type"] == "message"
    att = payload["attachments"][0]
    assert att["contentType"] == "application/vnd.microsoft.card.adaptive"
    content = att["content"]
    assert content["type"] == "AdaptiveCard"
    assert content["version"] == "1.4"
    assert content["msteams"] == {"width": "Full"}
    assert texts(payload)[0] == "QA & AI Daily — Mon 7 Dec 2026"


def test_grouped_in_category_order() -> None:
    items = [item(1, "AI"), item(2, "Testing tools"), item(3, "Testing practice")]
    t = texts(build_card(items, DATE, 10, True))
    assert t.index("Testing tools") < t.index("Testing practice") < t.index("AI")
    assert "**[Title 2](https://example.com/2)** · Src" in t
    assert "Summary: Summary." in t and "Why it matters: Why." in t
    assert "Scanned 10 items" in t[-1]


def test_fallback_items_have_no_why_line() -> None:
    t = texts(build_card([item(1, why="")], DATE, 5, used_ai=False))
    assert not any(x.startswith("Why it matters") for x in t)
    assert "AI summaries unavailable" in t[-1]


def test_escapes_markdown_and_html() -> None:
    assert escape_md("a*b_c [x](y)") == r"a\*b\_c \[x\](y)"
    assert escape_md("<b>bold</b> text") == "bold text"
    t = texts(build_card([item(1, title="*[evil](https://x)*")], DATE, 1, True))
    assert r"**[\*\[evil\](https://x)\*](https://example.com/1)**" in t[2]


def test_safe_link_encodes_breaking_chars() -> None:
    assert safe_link("https://a.test/x (1)") == "https://a.test/x%20%281%29"
    assert safe_link("https://a.test/p?a=1&b=2") == "https://a.test/p?a=1&b=2"


def test_card_stays_under_25kb() -> None:
    big = [item(i, summary="x" * 300, why="y" * 300) for i in range(60)]
    payload = build_card(big, DATE, 100, True)
    assert card_size(payload) <= MAX_CARD_BYTES


def test_empty_card() -> None:
    t = texts(build_empty_card(DATE, 12))
    assert any("No major updates today" in x for x in t)
