# PRD - QA and AI News Bot for Microsoft Teams

Dec 7, 2026 · @Praveenkumar Raj

## Overview

A free, automated bot posts a daily digest of the most useful software-testing and AI news to a Microsoft Teams channel every weekday at 9:00 AM IST.

**Problem.** Keeping up with tool releases (Playwright, Selenium, Cypress, Rest Assured), testing practice and fast-moving AI news means checking many sites by hand. Useful updates are missed and time is wasted.

**Goal.** One short, curated Teams post per weekday with 6–8 items, each with a one-line summary, why it matters to a QA engineer, and a link.

**Success metrics**

- Digest posts on at least 95% of weekdays over the first month.
- Zero duplicate items across consecutive days.
- Run cost stays at ₹0 (GitHub Actions free minutes + GitHub Models free tier).
- Each run finishes in under 3 minutes.

## Scope

**Users.** The owner (an automation test engineer) and teammates in one Teams channel.

**In scope (v1)**

- Scheduled run on weekdays via GitHub Actions cron, plus manual run (`workflow_dispatch`).
- Fetch news from a configurable list of RSS/Atom feeds.
- Filter to the last 24 hours (72 hours on Monday to cover the weekend).
- Deduplicate against items already posted.
- Rank, select and summarise items with an LLM via GitHub Models.
- Post one Adaptive Card to Teams through a Workflows webhook.
- Dry-run mode that prints the card instead of posting.

**Out of scope (v1)**

- Interactive bot replies, slash commands or two-way chat in Teams.
- Scraping sites that have no RSS feed.
- Multiple channels or per-user personalisation.
- A web UI or database server.

## How it works

1. **Trigger.** GitHub Actions cron fires at 03:30 UTC (9:00 AM IST), Monday to Friday. It can also be run by hand from the Actions tab.
2. **Fetch.** The script reads every feed in `config/feeds.yaml` and collects entries with title, link, source, published date and summary.
3. **Filter.** It keeps entries from the look-back window (24 h; 72 h on Monday) and drops URLs already listed in `data/seen.json`.
4. **Pre-rank.** It scores entries by keyword matches from `config/topics.yaml` and keeps the top 30 candidates, so the LLM prompt stays small.
5. **Curate.** It sends the candidates to GitHub Models (default `openai/gpt-4o-mini`). The model returns JSON: the best 6–8 items, each with category, one-line summary and "why it matters for QA".
6. **Validate.** It checks the JSON against a schema and confirms every URL came from the candidate list. On failure it falls back to the top items by score, without AI summaries.
7. **Format.** It builds one Adaptive Card grouped by category: Testing tools, Testing practice, AI.
8. **Post.** It sends the card to the Teams Workflows webhook stored in the `TEAMS_WEBHOOK_URL` secret, with up to 3 retries.
9. **Remember.** It adds the posted URLs to `data/seen.json`, prunes entries older than 30 days, and commits the file back to the repo.

## Functional requirements

| ID | Requirement | Priority |
| --- | --- | --- |
| FR-01 | Run on a weekday cron schedule and on manual trigger (`workflow_dispatch`). | Must |
| FR-02 | Read the feed list from `config/feeds.yaml` (name, url, category). Adding a feed needs no code change. | Must |
| FR-03 | Skip a broken or slow feed (10 s timeout) and log it; the run continues. | Must |
| FR-04 | Use a 24 h look-back, 72 h on Mondays; configurable. | Must |
| FR-05 | Never post a URL that was posted in the last 30 days (normalised URL, tracking params removed). | Must |
| FR-06 | Pre-rank by keywords and include/exclude lists from `config/topics.yaml`. | Must |
| FR-07 | Use GitHub Models with the workflow's `GITHUB_TOKEN` to pick and summarise items. No paid API key. | Must |
| FR-08 | The LLM must return strict JSON; only URLs from the candidate list are accepted. | Must |
| FR-09 | If the LLM call fails, post a fallback digest without summaries. | Must |
| FR-10 | Post a single Adaptive Card (v1.4) to the Teams Workflows webhook; retry 3 times with backoff on 429/5xx. | Must |
| FR-11 | If there are no new items, post a short "No major updates today" card, or skip (configurable). | Should |
| FR-12 | `DRY_RUN=true` prints the card JSON and skips posting and the `seen.json` commit. | Must |
| FR-13 | Write a run summary (counts fetched, filtered, posted, failed feeds) to the Actions job summary. | Should |
| FR-14 | Max items per digest configurable (default 7). | Should |

## Tech stack and repo structure

| Layer | Choice |
| --- | --- |
| Scheduler / runner | GitHub Actions (`ubuntu-latest`) |
| Language | Python 3.12 |
| Feed parsing | `feedparser` |
| HTTP | `requests` (with retries) |
| Config | `pyyaml` |
| LLM | GitHub Models via the `openai` SDK, base URL `https://models.github.ai/inference` |
| Validation | `pydantic` |
| Tests | `pytest`, `responses` (HTTP mocking) |
| Lint | `ruff` |

Repository: `praveen1210/qa-ai-news-bot` (personal account, not the company org).

```text
qa-ai-news-bot/
├── .github/workflows/
│   ├── daily-digest.yml      # cron + manual trigger
│   └── ci.yml                # ruff + pytest on push/PR
├── config/
│   ├── feeds.yaml            # name, url, category
│   └── topics.yaml           # keywords, include/exclude
├── data/
│   └── seen.json             # posted URL hashes + dates
├── src/newsbot/
│   ├── main.py               # orchestration + CLI flags
│   ├── fetcher.py            # feeds -> items
│   ├── filters.py            # window, dedupe, pre-rank
│   ├── curator.py            # GitHub Models call + fallback
│   ├── card.py               # Adaptive Card builder
│   ├── teams.py              # webhook poster
│   └── store.py              # seen.json read/write/prune
├── tests/                    # unit tests + fixtures
├── requirements.txt
├── CLAUDE.md                 # project rules for Claude Code
└── README.md
```

## Configuration and secrets

| Name | Type | Default | Purpose |
| --- | --- | --- | --- |
| `TEAMS_WEBHOOK_URL` | Repository secret | — | Teams Workflows webhook URL. Never logged or committed. |
| `GITHUB_TOKEN` | Built-in | — | Calls GitHub Models; needs `permissions: models: read`. |
| `MODEL_NAME` | Repository variable | `openai/gpt-4o-mini` | LLM used for curation. |
| `MAX_ITEMS` | Repository variable | `7` | Items per digest. |
| `LOOKBACK_HOURS` | Repository variable | `24` (72 on Monday) | Freshness window. |
| `POST_WHEN_EMPTY` | Repository variable | `true` | Post a "no updates" card or skip. |
| `DRY_RUN` | Workflow input | `false` | Print the card instead of posting. |

Workflow permissions: `contents: write` (commit `seen.json`) and `models: read`. Nothing else.

Starter feeds for `config/feeds.yaml` (check each URL works during the build; drop any that fail):

| Category | Source | Feed URL |
| --- | --- | --- |
| Testing tools | Playwright releases | `https://github.com/microsoft/playwright/releases.atom` |
| Testing tools | Selenium blog | `https://www.selenium.dev/blog/index.xml` |
| Testing tools | Cypress releases | `https://github.com/cypress-io/cypress/releases.atom` |
| Testing tools | Rest Assured releases | `https://github.com/rest-assured/rest-assured/releases.atom` |
| Testing practice | Google Testing Blog | `https://testing.googleblog.com/feeds/posts/default` |
| AI | OpenAI news | `https://openai.com/news/rss.xml` |
| AI | Google AI blog | `https://blog.google/technology/ai/rss/` |
| AI | Hugging Face blog | `https://huggingface.co/blog/feed.xml` |
| AI / dev tools | GitHub Changelog | `https://github.blog/changelog/feed/` |

Starter keywords for `config/topics.yaml`: playwright, selenium, cypress, rest assured, api testing, test automation, flaky, cucumber, bdd, jenkins, azure devops, ci/cd, llm, agent, copilot, claude, gemini, gpt, ai testing. Exclude: hiring, webinar, sponsored.

## Teams message format

Each run posts one Adaptive Card: a header with the date, then items grouped under Testing tools, Testing practice and AI. Each item shows a bold linked title, the source, a one-line summary and a "Why it matters" line. A footer shows how many items were scanned.

The webhook body wraps the card like this (Workflows webhooks expect this envelope):

```json
{
  "type": "message",
  "attachments": [{
    "contentType": "application/vnd.microsoft.card.adaptive",
    "content": {
      "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
      "type": "AdaptiveCard",
      "version": "1.4",
      "msteams": { "width": "Full" },
      "body": [
        { "type": "TextBlock", "text": "QA & AI Daily — Mon 7 Dec 2026", "size": "Large", "weight": "Bolder" },
        { "type": "TextBlock", "text": "Testing tools", "weight": "Bolder", "spacing": "Medium" },
        { "type": "TextBlock", "text": "**[Playwright v1.xx released](https://...)** · GitHub", "wrap": true },
        { "type": "TextBlock", "text": "Summary: ...", "wrap": true },
        { "type": "TextBlock", "text": "Why it matters: ...", "wrap": true, "isSubtle": true }
      ]
    }
  }]
}
```

Rules: keep the card under 25 KB, escape Markdown special characters in titles, and never include raw HTML from feeds. Messages appear under the Workflows (Flow bot) name; the bot name and icon can't be changed.

## Non-functional requirements

- **Cost:** ₹0. Stays within GitHub Actions free minutes and the GitHub Models free rate limits (one LLM call per run).
- **Run time:** under 3 minutes end to end.
- **Reliability:** one failed feed or a failed LLM call never stops the digest; only a failed Teams post fails the job (red run = an email from GitHub).
- **Security:** the webhook URL lives only in GitHub Secrets; it is masked in logs and never printed in dry-run output. Feed text is treated as untrusted: no HTML, no instructions from feed content are followed by the LLM prompt.
- **Timing:** GitHub cron can start 5–30 minutes late at busy times. That is acceptable.
- **Keep-alive:** GitHub disables scheduled workflows after 60 days with no repo activity. The daily `seen.json` commit keeps the repo active.
- **Maintainability:** typed Python, small modules, unit tests for every module, `ruff` clean, README with setup steps.

## Prerequisites and setup

**Accounts and tools**

- [ ] Personal GitHub account `praveen1210` (not the company org).
- [ ] Microsoft Teams with permission to use the Workflows app in the target channel.
- [ ] Git (or GitHub Desktop) on the laptop.
- [ ] Python 3.12 for local runs (optional but recommended).
- [ ] Claude Code installed, or VS Code with Copilot for later edits.

**Setup steps**

1. Create the repo `qa-ai-news-bot` on GitHub (public or private).
2. In Teams: open the test channel → ⋯ → **Workflows** → "Send webhook alerts to a channel" → pick team and channel → copy the URL.
3. Test the webhook from PowerShell before writing any code:

```powershell
$body = '{"type":"message","attachments":[{"contentType":"application/vnd.microsoft.card.adaptive","content":{"type":"AdaptiveCard","version":"1.4","body":[{"type":"TextBlock","text":"Hello from QA news bot"}]}}]}'
Invoke-RestMethod -Method Post -Uri "<PASTE_WEBHOOK_URL>" -ContentType "application/json" -Body $body
```

4. In GitHub: **Settings → Secrets and variables → Actions** → add secret `TEAMS_WEBHOOK_URL`.
5. Optional: add repository variables `MODEL_NAME`, `MAX_ITEMS`, `LOOKBACK_HOURS`, `POST_WHEN_EMPTY`.
6. In **Settings → Actions → General**, set workflow permissions to "Read and write" so the bot can commit `seen.json`.
7. Clone the repo, open it in Claude Code, and follow the build plan below.

## Testing and acceptance criteria

**Unit tests (pytest, no network)**

- `fetcher`: parses RSS and Atom fixtures; a timeout or bad XML on one feed is logged and skipped.
- `filters`: window logic including the Monday 72 h case; URL normalisation (`utm_*` removed, trailing slash); dedupe against `seen.json`; keyword ranking and exclude list.
- `curator`: valid JSON accepted; invalid JSON, unknown URLs or an HTTP error trigger the fallback.
- `card`: output matches the Adaptive Card envelope, stays under 25 KB, escapes special characters.
- `teams`: retries on 429 and 5xx, stops on 4xx, never logs the webhook URL.
- `store`: prunes entries older than 30 days; creates the file if missing.

**Acceptance criteria**

- [ ] Manual run with `DRY_RUN=true` prints a valid card and posts nothing.
- [ ] Manual run posts one card to the test channel with 6–8 items and working links.
- [ ] A second run on the same day posts no repeated items.
- [ ] Breaking one feed URL still produces a digest, and the job summary lists the failed feed.
- [ ] Forcing the LLM call to fail still posts a fallback digest.
- [ ] An invalid webhook URL fails the job with a clear error, without printing the URL.
- [ ] The scheduled run posts on 5 consecutive weekdays.
- [ ] CI (`ruff` + `pytest`) passes on every push.

## Build plan with Claude Code

Save this PRD as `docs/PRD.md` in the repo, then give Claude Code one phase at a time. Review and run the tests after each phase before moving on.

1. **Phase 0 — Scaffold.** "Read `docs/PRD.md`. Create the repo structure, `requirements.txt`, `CLAUDE.md` with project rules (Python 3.12, typed, small modules, pytest for every module, never log secrets), `ruff` config and `ci.yml`. Don't write feature code yet."
2. **Phase 1 — Fetch and filter.** "Implement `fetcher.py`, `filters.py` and `store.py` per FR-02 to FR-06, with pytest fixtures for RSS and Atom. Run the tests."
3. **Phase 2 — Curate.** "Implement `curator.py` using the `openai` SDK against GitHub Models (`https://models.github.ai/inference`, token from `GITHUB_TOKEN`). Strict JSON output, validated with pydantic, plus the fallback in FR-09. Mock the HTTP calls in tests."
4. **Phase 3 — Card and post.** "Implement `card.py` and `teams.py` per the Teams message format section and FR-10, FR-11. Add tests for size, escaping and retries."
5. **Phase 4 — Orchestrate.** "Implement `main.py` with a `--dry-run` flag and the job summary (FR-12, FR-13). Run it locally in dry-run mode against the real feeds and show me the card JSON."
6. **Phase 5 — Workflow.** "Write `daily-digest.yml`: cron `30 3 * * 1-5`, `workflow_dispatch` with a `dry_run` input, permissions `contents: write` and `models: read`, Python setup, run, then commit `data/seen.json` if it changed."
7. **Phase 6 — Go live.** Push, run the workflow by hand in dry-run, then for real, and check the card in the test channel. Then point the webhook at the real channel.
8. **Phase 7 — Docs.** "Write the README: what it does, setup steps, how to add feeds and keywords, troubleshooting."

## Risks and open questions

| Risk | Impact | Mitigation |
| --- | --- | --- |
| Company Teams blocks Workflows webhooks or external posts | Bot can't post | Test the webhook first (setup step 3); if blocked, ask IT or post to a personal team |
| GitHub Models free limits or model names change | Curation fails | Fallback digest (FR-09); model name is a variable |
| A feed URL moves or dies | Fewer items | Skip and report failed feeds in the job summary |
| Cron runs late or is paused after inactivity | Late or missing post | Daily `seen.json` commit keeps the repo active; late start is accepted |
| LLM invents a link or summary | Wrong info shared | Only candidate URLs accepted; summary prompt limited to feed text |
| Webhook URL leaks | Spam in channel | Secret only; rotate by recreating the workflow in Teams |

**Open questions**

- Final posting time: 9:00 AM IST assumed.
- Final topic list: add or remove keywords and feeds in the config files.
- Items per digest: 7 assumed.
- On days with nothing new: post a short note, or skip?
