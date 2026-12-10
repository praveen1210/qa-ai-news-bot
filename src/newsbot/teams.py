"""Post a card to the Teams Workflows webhook, with retries (FR-10).

The webhook URL is a secret: it is never logged and never included in errors."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from typing import Any

import requests

log = logging.getLogger(__name__)

MAX_RETRIES = 3
POST_TIMEOUT_SECONDS = 30
RETRYABLE_STATUS = {429, 500, 502, 503, 504}


class TeamsPostError(Exception):
    """Posting failed. The message never contains the webhook URL."""


def _retry_after(resp: requests.Response | None, attempt: int, base: float) -> float:
    if resp is not None:
        header = resp.headers.get("Retry-After")
        if header and header.isdigit():
            return min(float(header), 60.0)
    return base * (2**attempt)


def post_card(
    webhook_url: str,
    payload: dict[str, Any],
    *,
    session: requests.Session | None = None,
    retries: int = MAX_RETRIES,
    backoff_seconds: float = 2.0,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    """POST the payload. Retries `retries` times on 429/5xx/network errors,
    stops immediately on other 4xx. Returns the final HTTP status."""
    if not webhook_url or not webhook_url.startswith("https://"):
        raise TeamsPostError("TEAMS_WEBHOOK_URL is missing or is not an https URL")
    http = session or requests.Session()
    last_problem = "unknown error"
    for attempt in range(retries + 1):
        resp: requests.Response | None = None
        try:
            resp = http.post(webhook_url, json=payload, timeout=POST_TIMEOUT_SECONDS)
        except requests.RequestException as exc:
            # str(exc) can contain the URL, so only the exception type is kept.
            last_problem = f"network error ({type(exc).__name__})"
        else:
            if 200 <= resp.status_code < 300:
                log.info("Posted card to Teams (HTTP %d)", resp.status_code)
                return resp.status_code
            last_problem = f"HTTP {resp.status_code}"
            if resp.status_code not in RETRYABLE_STATUS:
                raise TeamsPostError(
                    f"Teams webhook rejected the card ({last_problem}); check TEAMS_WEBHOOK_URL"
                )
        if attempt < retries:
            delay = _retry_after(resp, attempt, backoff_seconds)
            log.warning(
                "Teams post failed (%s); retry %d/%d in %.0fs",
                last_problem,
                attempt + 1,
                retries,
                delay,
            )
            sleep(delay)
    raise TeamsPostError(f"Teams post failed after {retries} retries ({last_problem})")
