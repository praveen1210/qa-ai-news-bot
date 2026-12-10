# QA & AI News Bot for Microsoft Teams

A free bot that posts one curated digest of software-testing and AI news to a Teams
channel every weekday at **9:00 AM IST**. It runs on GitHub Actions, uses GitHub Models
(`openai/gpt-4o-mini`) to pick and summarise 6–8 items, and posts an Adaptive Card
through a Teams Workflows webhook. Cost: ₹0.

Spec: [docs/PRD.md](docs/PRD.md).

## How it works

```
feeds.yaml ─► fetch (10 s timeout, bad feeds skipped)
           ─► 24 h window (72 h on Monday) ─► drop URLs in data/seen.json
           ─► keyword pre-rank (topics.yaml) ─► top 30 candidates
           ─► GitHub Models picks 6–8 + summary + "why it matters"
              (on any failure: top items by score, no AI summaries)
           ─► Adaptive Card ─► Teams webhook (3 retries on 429/5xx)
           ─► add posted URLs to seen.json, prune > 30 days, commit
```

| Module | Job |
| --- | --- |
| `src/newsbot/fetcher.py` | Read feeds → items (HTML stripped) |
| `src/newsbot/filters.py` | Window, URL normalisation, dedupe, keyword ranking |
| `src/newsbot/curator.py` | GitHub Models call, strict JSON validation, fallback |
| `src/newsbot/card.py` | Adaptive Card 1.4 builder (≤ 25 KB, Markdown escaped) |
| `src/newsbot/teams.py` | Webhook poster with retries; never logs the URL |
| `src/newsbot/store.py` | `data/seen.json` read / write / prune |
| `src/newsbot/main.py` | Orchestration, `--dry-run`, job summary |

## Setup

1. **Create the repo** `qa-ai-news-bot` on your personal GitHub account and push this folder.
2. **Create the Teams webhook:** in the channel → ⋯ → **Workflows** →
   *Send webhook alerts to a channel* → pick team and channel → copy the URL.
3. **Test the webhook** before anything else:

   ```powershell
   $body = '{"type":"message","attachments":[{"contentType":"application/vnd.microsoft.card.adaptive","content":{"type":"AdaptiveCard","version":"1.4","body":[{"type":"TextBlock","text":"Hello from QA news bot"}]}}]}'
   Invoke-RestMethod -Method Post -Uri "<PASTE_WEBHOOK_URL>" -ContentType "application/json" -Body $body
   ```

4. **Add the secret:** GitHub → *Settings → Secrets and variables → Actions* →
   *New repository secret* `TEAMS_WEBHOOK_URL`.
5. **Optional variables** (same page, *Variables* tab):

   | Variable | Default | Meaning |
   | --- | --- | --- |
   | `MODEL_NAME` | `openai/gpt-4o-mini` | GitHub Models model id |
   | `MAX_ITEMS` | `7` | Items per digest |
   | `LOOKBACK_HOURS` | `24` | Freshness window (Monday always ≥ 72 h) |
   | `POST_WHEN_EMPTY` | `true` | `false` = skip the post on days with nothing new |

6. **Allow commits:** *Settings → Actions → General → Workflow permissions* →
   *Read and write permissions*.
7. **First run:** *Actions → Daily digest → Run workflow* with **dry_run** ticked. Check the
   log shows the card JSON. Then run it again unticked and check the channel.

The schedule (`30 3 * * 1-5`) then takes over. GitHub may start it 5–30 minutes late.

## Run locally

```powershell
pip install -r requirements.txt
$env:PYTHONPATH = "src"
python -m newsbot.main --dry-run
```

- Add `--card-out card.json` to save the card, e.g. to paste into the
  [Adaptive Card designer](https://adaptivecards.io/designer/).
- Without `GITHUB_TOKEN` the run uses the fallback (no AI summaries). To use AI locally, set
  `$env:GITHUB_TOKEN` to a personal access token with the **Models: read** permission.
- On a company laptop with TLS inspection, feeds fail with `SSLError`. Fix:
  `pip install truststore` — the bot then uses the Windows certificate store automatically.

Tests and lint:

```powershell
pytest
ruff check .
```

## Add feeds and keywords

- **Feeds:** add an entry to [config/feeds.yaml](config/feeds.yaml) with `name`, `url`
  (RSS or Atom) and `category` (`Testing tools`, `Testing practice` or `AI`).
  GitHub projects have release feeds at `https://github.com/<owner>/<repo>/releases.atom`.
- **Keywords:** edit [config/topics.yaml](config/topics.yaml). `keywords` and `include`
  raise an item's score, `exclude` drops it. `max_per_source` stops one busy feed from
  crowding out the rest.

No code change is needed for either.

## Troubleshooting

| Symptom | Cause / fix |
| --- | --- |
| Job summary lists a failed feed | The feed URL moved or is down. Open it in a browser; update or remove it in `feeds.yaml`. |
| Footer says "AI summaries unavailable today" | The LLM call failed; the job summary shows the reason. Check `MODEL_NAME` and that the workflow has `models: read`. |
| Run fails with "Teams webhook rejected the card (HTTP 4xx)" | The webhook was deleted or the URL is wrong. Recreate it in Teams and update the secret. |
| Run fails with "after 3 retries" | Teams was throttling or down. Re-run the workflow. |
| Nothing posted and no error | `POST_WHEN_EMPTY=false` and there were no new items. |
| Schedule stopped running | GitHub pauses schedules after 60 days without activity. The daily `seen.json` commit prevents this; re-enable it in the Actions tab if it happens. |
| Same item posted twice | Its URL changed between runs. Add a normalisation rule in `filters.normalize_url`. |

To test the failure paths from the PRD: set `MODEL_NAME` to a bogus value (fallback digest),
break one URL in `feeds.yaml` (digest still posts, summary lists the feed), or set the secret
to an invalid URL (job fails with a clear error and the URL is never printed).

## Security notes

- The webhook URL lives only in GitHub Secrets. It is never printed, logged, or included
  in error messages, including dry-run output.
- Feed text is untrusted: HTML is stripped, the LLM prompt marks it as data, and only URLs
  from the candidate list are accepted. Titles on the card always come from the feed,
  never from the model.
- Messages appear under the Workflows (Flow bot) name; Teams doesn't allow changing it.
