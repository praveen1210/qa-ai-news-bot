from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import responses

from conftest import make_item
from newsbot import fetcher, main
from newsbot.fetcher import FetchResult

NOW = datetime(2026, 12, 8, 3, 30, tzinfo=UTC)  # Tuesday 09:00 IST
WEBHOOK = "https://hooks.example.test/workflows/SECRET/triggers?sig=SECRET"


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> main.Settings:
    cfg = tmp_path / "config"
    cfg.mkdir()
    (cfg / "feeds.yaml").write_text(
        "feeds:\n  - {name: A, url: 'https://a.test/feed', category: AI}\n"
        "  - {name: Broken, url: 'https://b.test/feed', category: AI}\n",
        encoding="utf-8",
    )
    (cfg / "topics.yaml").write_text("keywords: [playwright]\n", encoding="utf-8")
    items = [make_item(i, published=NOW - timedelta(hours=i + 1)) for i in range(10)]
    items.append(make_item(50, published=NOW - timedelta(days=5)))  # too old
    monkeypatch.setattr(
        fetcher, "fetch_all", lambda feeds, session=None: FetchResult(items, ["Broken"])
    )
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    return main.Settings(
        max_items=7,
        webhook_url=WEBHOOK,
        github_token="",  # no token -> fallback curation, no network
        config_dir=cfg,
        seen_path=tmp_path / "data" / "seen.json",
    )


def test_dry_run_prints_card_and_posts_nothing(
    settings: main.Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    settings.dry_run = True
    with responses.RequestsMock() as rsps:  # any HTTP call would fail the test
        assert main.run(settings, NOW) == 0
        assert len(rsps.calls) == 0
    out = capsys.readouterr().out
    card = json.loads(out)
    assert card["attachments"][0]["content"]["version"] == "1.4"
    assert "SECRET" not in out
    assert not settings.seen_path.exists()
    summary = Path(main.os.environ["GITHUB_STEP_SUMMARY"]).read_text(encoding="utf-8")
    assert "Broken" in summary and "dry run" in summary


@responses.activate
def test_live_run_posts_and_second_run_has_no_repeats(settings: main.Settings) -> None:
    responses.add(responses.POST, WEBHOOK, status=202)
    responses.add(responses.POST, WEBHOOK, status=202)

    assert main.run(settings, NOW) == 0
    first = json.loads(responses.calls[0].request.body)
    seen = json.loads(settings.seen_path.read_text(encoding="utf-8"))
    assert len(seen["items"]) == 7

    assert main.run(settings, NOW + timedelta(minutes=5)) == 0
    second = json.dumps(json.loads(responses.calls[1].request.body))
    for n in range(7):  # the 7 most-recent items were posted the first time
        assert f"https://example.com/post/{n})" in json.dumps(first)
        assert f"https://example.com/post/{n})" not in second


@responses.activate
def test_teams_failure_fails_run_without_leaking_url(
    settings: main.Settings, caplog: pytest.LogCaptureFixture
) -> None:
    responses.add(responses.POST, WEBHOOK, status=404)
    assert main.run(settings, NOW) == 1
    assert "SECRET" not in caplog.text
    assert not settings.seen_path.exists()


def test_skip_when_empty(settings: main.Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fetcher, "fetch_all", lambda feeds, session=None: FetchResult([], []))
    settings.post_when_empty = False
    with responses.RequestsMock() as rsps:
        assert main.run(settings, NOW) == 0
        assert len(rsps.calls) == 0


def test_load_settings_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MAX_ITEMS", "5")
    monkeypatch.setenv("DRY_RUN", "true")
    monkeypatch.setenv("POST_WHEN_EMPTY", "false")
    monkeypatch.setenv("MODEL_NAME", "")
    monkeypatch.setenv("LOOKBACK_HOURS", "oops")
    s = main.load_settings([])
    assert s.max_items == 5 and s.dry_run and not s.post_when_empty
    assert s.model == "openai/gpt-4o-mini"
    assert s.lookback_hours == 24
