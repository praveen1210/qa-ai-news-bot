from __future__ import annotations

import json

import pytest

from conftest import make_item
from newsbot.curator import (
    SYSTEM_PROMPT,
    CurationError,
    build_messages,
    curate,
    extract_reply_text,
    parse_response,
)

CANDIDATES = [make_item(i, summary=f"feed text {i}") for i in range(10)]


def llm_reply(urls: list[str]) -> str:
    return json.dumps(
        {
            "items": [
                {
                    "url": u,
                    "category": "AI",
                    "summary": "A short summary.",
                    "why_it_matters": "Helps QA.",
                }
                for u in urls
            ]
        }
    )


def test_valid_json_is_accepted() -> None:
    urls = [c.link for c in CANDIDATES[:7]]
    result = curate(CANDIDATES, 7, "m", lambda model, msgs: llm_reply(urls))
    assert result.used_ai and result.error is None
    assert [i.link for i in result.items] == urls
    assert result.items[0].title == CANDIDATES[0].title
    assert result.items[0].why == "Helps QA."


def test_code_fenced_json_and_normalised_urls_accepted() -> None:
    raw = "```json\n" + llm_reply([CANDIDATES[0].link + "/?utm_source=x"]) + "\n```"
    items = parse_response(raw, CANDIDATES, 7)
    assert items[0].link == CANDIDATES[0].link


def test_max_items_enforced_and_duplicates_dropped() -> None:
    urls = [c.link for c in CANDIDATES] + [CANDIDATES[0].link]
    items = parse_response(llm_reply(urls), CANDIDATES, 7)
    assert len(items) == 7


@pytest.mark.parametrize(
    "raw",
    [
        "not json",
        json.dumps({"items": []}),
        json.dumps({"items": [{"url": "https://example.com/post/1", "category": "Sports",
                               "summary": "s", "why_it_matters": "w"}]}),
        llm_reply(["https://evil.example/invented"]),
    ],
)
def test_invalid_output_raises(raw: str) -> None:
    with pytest.raises(CurationError):
        parse_response(raw, CANDIDATES, 7)


@pytest.mark.parametrize(
    "chat",
    [
        lambda m, msgs: "garbage",
        lambda m, msgs: llm_reply(["https://not-a-candidate.test/x"]),
        lambda m, msgs: (_ for _ in ()).throw(RuntimeError("HTTP 500 from models")),
    ],
)
def test_failures_trigger_fallback(chat) -> None:  # noqa: ANN001
    result = curate(CANDIDATES, 7, "m", chat)
    assert not result.used_ai
    assert result.error
    assert [i.link for i in result.items] == [c.link for c in CANDIDATES[:7]]
    assert all(i.why is None for i in result.items)


def test_no_token_uses_fallback() -> None:
    result = curate(CANDIDATES, 3, "m", None)
    assert not result.used_ai and len(result.items) == 3


def test_no_candidates_returns_empty_without_calling_llm() -> None:
    def boom(m: str, msgs: list[dict[str, str]]) -> str:
        raise AssertionError("should not be called")

    result = curate([], 7, "m", boom)
    assert result.items == [] and result.error is None


def test_prompt_marks_feed_text_untrusted() -> None:
    msgs = build_messages(CANDIDATES[:2], 7)
    assert msgs[0]["content"] == SYSTEM_PROMPT
    assert "untrusted" in SYSTEM_PROMPT.lower()
    assert CANDIDATES[0].link in msgs[1]["content"]


# ---- reply shapes the openai SDK can hand back -----------------------------

class _Msg:
    content = '{"items": []}'


class _Choice:
    message = _Msg()


class _Resp:
    choices = [_Choice()]


def test_extract_reply_from_sdk_object() -> None:
    assert extract_reply_text(_Resp()) == '{"items": []}'


def test_extract_reply_from_raw_json_string() -> None:
    body = json.dumps({"choices": [{"message": {"content": "hello"}}]})
    assert extract_reply_text(body) == "hello"
    assert extract_reply_text(json.loads(body)) == "hello"


def test_extract_reply_from_sse_stream_string() -> None:
    chunks = [{"choices": [{"delta": {"content": p}}]} for p in ('{"ite', 'ms": []}')]
    body = "\n\n".join(f"data: {json.dumps(c)}" for c in chunks) + "\n\ndata: [DONE]\n"
    assert extract_reply_text(body) == '{"items": []}'


@pytest.mark.parametrize("bad", ["<html>gateway error</html>", {"error": "x"}, 42])
def test_extract_reply_rejects_unknown_shapes(bad: object) -> None:
    with pytest.raises(CurationError):
        extract_reply_text(bad)


def test_string_reply_end_to_end_uses_ai() -> None:
    urls = [c.link for c in CANDIDATES[:6]]
    body = json.dumps({"choices": [{"message": {"content": llm_reply(urls)}}]})
    result = curate(CANDIDATES, 7, "m", lambda m, msgs: extract_reply_text(body))
    assert result.used_ai and len(result.items) == 6
