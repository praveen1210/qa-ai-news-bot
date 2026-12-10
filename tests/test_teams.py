from __future__ import annotations

import logging

import pytest
import requests
import responses

from newsbot.teams import TeamsPostError, post_card

URL = "https://prod.example.logic.azure.com/workflows/SECRET123/triggers/manual?sig=TOPSECRET"
PAYLOAD = {"type": "message", "attachments": []}


def no_sleep(_: float) -> None:
    return None


@responses.activate
def test_success_first_try() -> None:
    responses.add(responses.POST, URL, status=202)
    assert post_card(URL, PAYLOAD, sleep=no_sleep) == 202
    assert len(responses.calls) == 1


@responses.activate
@pytest.mark.parametrize("status", [429, 500, 502, 503])
def test_retries_on_429_and_5xx_then_succeeds(status: int) -> None:
    responses.add(responses.POST, URL, status=status)
    responses.add(responses.POST, URL, status=status)
    responses.add(responses.POST, URL, status=202)
    delays: list[float] = []
    assert post_card(URL, PAYLOAD, sleep=delays.append, backoff_seconds=1) == 202
    assert len(responses.calls) == 3
    assert delays == [1, 2]  # exponential backoff


@responses.activate
def test_gives_up_after_three_retries() -> None:
    for _ in range(4):
        responses.add(responses.POST, URL, status=503)
    with pytest.raises(TeamsPostError, match="after 3 retries"):
        post_card(URL, PAYLOAD, sleep=no_sleep)
    assert len(responses.calls) == 4  # 1 try + 3 retries


@responses.activate
def test_retry_after_header_respected() -> None:
    responses.add(responses.POST, URL, status=429, headers={"Retry-After": "7"})
    responses.add(responses.POST, URL, status=200)
    delays: list[float] = []
    post_card(URL, PAYLOAD, sleep=delays.append)
    assert delays == [7]


@responses.activate
@pytest.mark.parametrize("status", [400, 401, 403, 404])
def test_stops_on_4xx(status: int) -> None:
    responses.add(responses.POST, URL, status=status)
    with pytest.raises(TeamsPostError) as exc:
        post_card(URL, PAYLOAD, sleep=no_sleep)
    assert len(responses.calls) == 1
    assert "SECRET" not in str(exc.value)


@responses.activate
def test_network_errors_never_leak_url(caplog: pytest.LogCaptureFixture) -> None:
    for _ in range(4):
        responses.add(responses.POST, URL, body=requests.ConnectionError(f"failed to reach {URL}"))
    caplog.set_level(logging.DEBUG)
    with pytest.raises(TeamsPostError) as exc:
        post_card(URL, PAYLOAD, sleep=no_sleep)
    assert "SECRET" not in str(exc.value)
    assert "SECRET" not in caplog.text


def test_missing_or_invalid_url() -> None:
    with pytest.raises(TeamsPostError, match="missing"):
        post_card("", PAYLOAD)
    with pytest.raises(TeamsPostError) as exc:
        post_card("http://plain.example/SECRET", PAYLOAD)
    assert "SECRET" not in str(exc.value)
