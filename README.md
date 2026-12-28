# Auto-Reporter for Slack Teams

Turn your team's Slack conversations into status reports you can check, correct and share. Auto-Reporter pulls out blockers, action items, decisions, bugs and feature requests, quotes the message each item came from, and can make and share a report for every channel on a schedule.

## Run it

```bash
cp .env.example .env        # set TOKEN_ENCRYPTION_KEY, your Slack app and SMTP values
docker compose up --build   # app + Postgres on http://localhost:8000
```

Or without Docker (SQLite, plain http):

```bash
pip install -r requirements.txt
SESSION_COOKIE_SECURE=false uvicorn app.main:app --reload
```

Open http://localhost:8000. Visitors see the front page; **Create account** starts the setup:

1. **Connect Slack.** Each organization connects its own workspace through OAuth. Tokens are encrypted at rest; there is no shared bot token.
2. **Choose channels.** Public channels are joined automatically; invite the app to private ones (`/invite @Auto-Reporter`).
3. **Sync** the last 30 days of messages.
4. **Create a report** for the last 24 hours or 7 days, then edit it, tick items off, flag wrong ones, export it or post it to Slack.
5. **Schedule it.** Under **Schedules**, have a channel's report made every day or once a week at a set time in your team's time zone, posted in the channel and/or emailed to the team. Each run syncs first and sends nothing when no one said anything new.

You can also paste a conversation under **New report** without connecting Slack.

### Accounts, teams and data

- New accounts confirm their email before they can use the app. People reset forgotten passwords by email and change them under **Settings**, which signs out their other browsers.
- Owners invite teammates under **Team**, as owners or members. Owners connect Slack, manage the team and change schedules; members create, edit and share reports. An organization always keeps an owner. One person can belong to several organizations and switch between them.
- Every workspace, channel, message, schedule and report belongs to one organization; other customers' records return 404.
- Under **Settings** an owner sets the organization's name and time zone, downloads all of its data as one JSON file (Slack tokens are never included), or deletes the organization and everything in it, which also revokes its Slack token. Anyone can delete their own account; the only owner of a team with other people has to hand over ownership first.
- Passwords are hashed with scrypt. Sessions are HttpOnly, SameSite=Lax, Secure cookies stored only as hashes. Requests that change data need the session's CSRF token. Failed sign-ins are rate limited. Pages are served under a strict Content-Security-Policy.
- `/privacy` and `/terms` are starting drafts that name `OPERATOR_NAME` and `CONTACT_EMAIL`. Have them reviewed before you open the service to customers.

### Going live checklist

- An https address, set as `APP_BASE_URL`, with `SESSION_COOKIE_SECURE=true`.
- A Slack app (see [Slack setup](#slack-setup)) and its client id and secret in `.env`.
- An SMTP provider (`EMAIL_BACKEND=smtp`), so confirmation, reset, invitation and scheduled-report emails are delivered.
- `TOKEN_ENCRYPTION_KEY`, a Postgres `DATABASE_URL`, and backups of that database.
- Run one app process: the scheduler runs inside it. Several processes are safe (a schedule is claimed by exactly one), but one is enough.

### Extraction

`AI_PROVIDER=rules` (default) uses the built-in rule extractor on your real messages; no key or model is needed. Set `anthropic`, `openai` or `ollama` to use a model; if a call fails, the report falls back to rules and says so.

## Why this exists

Status updates are scattered across long threads, so decisions and blockers get lost between standups. This is for small engineering teams that already talk in Slack and want a report they can verify rather than a summary they have to trust. Every item carries a confidence score and a source message, the extractor is scored against labelled threads, and the UI records when an item is wrong.

## Status

Only features with an automated test or a recorded check are marked Working.

| Area | Status | Evidence |
| --- | --- | --- |
| Accounts, email confirmation, password reset, sessions, CSRF, rate limiting | Working | [`tests/test_account.py`](tests/test_account.py), [`tests/test_verification_and_team.py`](tests/test_verification_and_team.py) |
| Teams, invitations, roles; per-organization isolation | Working | [`tests/test_verification_and_team.py`](tests/test_verification_and_team.py), [`tests/test_isolation.py`](tests/test_isolation.py) |
| Slack OAuth, channels, sync (paged, incremental), channel reports, posting, disconnect | Working against a local Slack stand-in | [`tests/test_slack_end_to_end.py`](tests/test_slack_end_to_end.py) runs the real Slack client against [`tests/slack_double.py`](tests/slack_double.py); not yet run against a live workspace |
| Automatic reports (daily/weekly, time zones, Slack and email delivery) | Working | [`tests/test_org_and_schedules.py`](tests/test_org_and_schedules.py), [`tests/test_slack_end_to_end.py`](tests/test_slack_end_to_end.py) |
| Organization settings, data export, account and organization deletion | Working | [`tests/test_org_and_schedules.py`](tests/test_org_and_schedules.py) |
| Reports from pasted text; edit, reorder, done, "Wrong?"; Markdown/Slack/email export | Working | [`tests/test_reports_demo.py`](tests/test_reports_demo.py) |
| Overview dashboard | Working | [`tests/test_dashboard.py`](tests/test_dashboard.py) |
| Rule extractor and labelled evaluation | Working | [`tests/test_rule_extractor.py`](tests/test_rule_extractor.py), [`tests/test_eval.py`](tests/test_eval.py) |
| Database migrations (Alembic), adopting older databases | Working | [`tests/test_migrations.py`](tests/test_migrations.py) |
| Postgres | Working | Full suite runs against Postgres in CI |
| Web UI, desktop and phone | Working | Driven end to end in Chromium (sign-up to Slack report to schedule to deletion) against the app and the Slack stand-in |
| Docker image and compose | Working | Built and run with Postgres |
| AI providers (Anthropic, Ollama, OpenAI) | Partial | Only `rules` runs in CI; Ollama measured below |
| Microsoft Teams | Planned | Not started |

## Evaluation

The project ships 25 hand-written Slack threads with per-message labels for blockers, action items, decisions, bugs, feature requests and action-item owners. Labels were written before the first scored run and have not been edited since. `eval/run_eval.py` scores any extractor against them and fails CI if the rules baseline drops below 0.85 precision, 0.60 recall or 0.80 owner accuracy.

The set deliberately includes the cases that break keyword systems: "not blocked anymore", an attributed quote (`Alice said: "the API is blocked"`), a blockquote, inline code containing `500`, "unblocked", a resolved bug, a negated feature request, and a numeric false positive (`We shipped 500 units`).

### Measured comparison

Both rows use the same 25 threads and the same scoring code.

| Method | Blocker precision | Blocker recall | Action item F1 | Micro precision | Micro recall | Owner accuracy |
| --- | --- | --- | --- | --- | --- | --- |
| Rule extractor (default) | **1.00** | 0.75 | **0.92** | **0.94** | 0.79 | **0.86** |
| `llama3.2:latest` via local Ollama | 0.33 | **1.00** | 0.83 | 0.62 | 0.79 | 0.71 |

Per category:

| Category | Rules P | Rules R | Rules F1 | Model P | Model R | Model F1 |
| --- | --- | --- | --- | --- | --- | --- |
| blocker | 1.00 | 0.75 | 0.86 | 0.33 | 1.00 | 0.50 |
| action item | 1.00 | 0.86 | 0.92 | 1.00 | 0.71 | 0.83 |
| decision | 1.00 | 0.75 | 0.86 | 0.75 | 0.75 | 0.75 |
| bug | 0.67 | 0.67 | 0.67 | 1.00 | 0.67 | 0.80 |
| feature request | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 |
| **micro** | **0.94** | **0.79** | **0.86** | **0.62** | **0.79** | **0.70** |

What the numbers say:

- The rule extractor is precision-first. It produced one false positive in 25 threads (the `500 units` sentence) and missed four implicit items that contain no cue words, such as "so we can't start the migration" and "Postgres it is".
- `llama3.2` found every labelled blocker (blocker recall 1.00) but also labelled quoted, negated, decision and bug threads as blockers (8 false positives, blocker precision 0.33). It missed two action items and two of seven owners.
- Neither result justifies calling report generation "production ready". The point of the harness is that this trade-off is visible and re-measurable rather than asserted. A larger hosted model may well score differently; it has not been measured here.

Reproduce:

```bash
python eval/run_eval.py --json                              # rules baseline
python eval/run_model_eval.py --provider ollama \
    --model llama3.2:latest --json                          # live model, needs Ollama
```

Raw results are committed as [`eval/results.json`](eval/results.json) and [`eval/model_results.json`](eval/model_results.json). The model row is a single run on a 3B local model, not an average over seeds, and the sample is 25 synthetic threads. It is evidence about this code path, not a benchmark of any provider.

## AI providers

`GET /api/v1/ai/status` reports the provider that is actually in use. The UI footer and report banner show the same value, so a stub or fallback report is never presented as model output.

| `AI_PROVIDER` | Key required | Default model | Behaviour |
| --- | --- | --- | --- |
| `rules` (default) | No | none | Deterministic rule extraction; no network calls |
| `anthropic` | `AI_API_KEY` | `claude-3-5-sonnet-20241022` | Live Messages API call |
| `ollama` | No | `llama2` | Local OpenAI-compatible endpoint; reports fail if the server is down |
| `openai` | `AI_API_KEY` | `gpt-4o-mini` | OpenAI or compatible endpoint |

If a cloud provider is selected without `AI_API_KEY`, the app does **not** silently call it and does **not** return empty stub data. It falls back to the rule extractor and reports `provider: "rules"` with the reason. Pasted-text and channel reports also fall back to rules if a live call fails, and includes a warning in the response.

## Provenance and confidence

Provenance travels with the report. The rule-based banner says no model was used, and every Markdown, Slack and email export repeats that line instead of dropping it at the clipboard boundary. Model-generated exports name the provider and model.

Confidence has a different meaning per mode:

- **Rules:** cue strength from the matched pattern, adjusted for negation and quoting. It is not a probability.
- **Model:** the value the model reported. It is not calibrated.

Each exported item that has a confidence score includes it, and the export footer explains which kind it is.

## Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `DATABASE_URL` | `sqlite:///./autoreporter.db` | SQLAlchemy connection string (SQLite or Postgres) |
| `RUN_MIGRATIONS_ON_START` | `true` | Apply database migrations when the app starts; turn off if you run `alembic upgrade head` yourself |
| `APP_BASE_URL` | `http://localhost:8000` | Public address, used in links in emails |
| `EMAIL_BACKEND` | `console` | `smtp` to send real email; `console` writes emails to the log |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `EMAIL_FROM` | | Your email provider |
| `REQUIRE_EMAIL_VERIFICATION` | `true` | New accounts confirm their email first |
| `ALLOW_SIGNUP` | `true` | `false` closes registration (invitations still work) |
| `SESSION_COOKIE_SECURE` | `true` | Keep on behind https; `false` only for plain-http local runs |
| `SCHEDULER_ENABLED` | `true` | Run automatic reports in the app process |
| `SCHEDULER_INTERVAL_SECONDS` | `60` | How often it checks for due reports |
| `FIRST_SYNC_DAYS` | `30` | How far back the first sync of a channel reads |
| `OPERATOR_NAME`, `CONTACT_EMAIL` | | Who runs the server, shown on the privacy and terms pages |
| `CORS_ORIGINS` | `http://localhost:3000,http://localhost:8000` | Comma-separated allowed origins |
| `DEBUG` | `false` | Debug mode |
| `APP_NAME` | `Auto-Reporter` | Application name |
| `SLACK_API_TIMEOUT` | `30.0` | Slack API timeout, seconds |
| `SLACK_CLIENT_ID` | empty | Slack app client id for OAuth |
| `SLACK_CLIENT_SECRET` | empty | Slack app client secret for OAuth |
| `SLACK_REDIRECT_URI` | empty | Must match the Slack app redirect URL |
| `SLACK_SCOPES` | `channels:read,groups:read,chat:write,users:read` | Requested OAuth scopes |
| `TOKEN_ENCRYPTION_KEY` | empty | Fernet key for stored Slack tokens |
| `OAUTH_STATE_TTL_SECONDS` | `600` | OAuth state lifetime |
| `AI_PROVIDER` | `rules` | `rules` (alias `mock`), `anthropic`, `ollama` or `openai` |
| `AI_API_KEY` | empty | Required for Anthropic/OpenAI |
| `AI_MODEL` | empty | Blank uses the provider default |
| `AI_API_BASE_URL` | empty | Blank uses the provider default |
| `AI_REQUEST_TIMEOUT` | `60` | Model request timeout, seconds |
| `AI_MAX_OUTPUT_TOKENS` | `2048` | Output token cap |
| `AI_RETRY_LIMIT` | `3` | Retry limit setting |

Generate a token encryption key with:

```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

## Slack setup

You need one Slack app for your server. Each customer organization then connects its own workspace to it from the setup screen.

1. Open [api.slack.com/apps](https://api.slack.com/apps), choose **Create New App**, then **From a manifest**, and pick the workspace you'll test with.
2. Paste [`slack-app-manifest.yml`](slack-app-manifest.yml) after replacing `https://reports.example.com` with your server's public https address. Slack requires https for redirect URLs, except `http://localhost`.
3. On **Basic Information**, copy the **Client ID** and **Client Secret** into the server's `.env` as `SLACK_CLIENT_ID` and `SLACK_CLIENT_SECRET`. Never paste them into chat or commit them.
4. Set `SLACK_REDIRECT_URI` to `<your address>/api/v1/auth/slack/callback`, exactly as in the manifest, and generate `TOKEN_ENCRYPTION_KEY` (command in `.env.example`).
5. Restart the server. An owner opens **Setup** and clicks **Connect Slack**, approves on Slack's page, and comes back to choose channels.
6. To let other companies install it, enable **Manage Distribution** on the app. Until then only workspaces you belong to can connect.

The app asks only for what it uses: listing and reading the channels you choose, joining public ones, reading member names, and posting a report when you click **Post to Slack**. Private channels need `/invite @Auto-Reporter` in Slack first. If connecting fails, the setup screen says why (cancelled on Slack, expired, workspace already connected elsewhere, server not configured).

Posting a report uses `POST /api/v1/slack/post` with `report_id` or `text` and a `channel_id` from your organization's selected channels. Without a connected workspace it returns 409 with how to connect one.

## Database migrations

Migrations live in [`migrations/`](migrations) and run when the app starts. A database made by an older version, before migrations existed, is upgraded in place and adopted. To run them yourself, set `RUN_MIGRATIONS_ON_START=false` and run `alembic upgrade head` before starting the new version. After changing a model, add a migration with `alembic revision --autogenerate -m "what changed"`.

## Web UI

The app at `/ui/` is dependency-free HTML, CSS and JavaScript served from the same origin as the API. It has an overview dashboard, reports, new report (from Slack or pasted text), schedules, Slack setup, team and settings, and works on phones with a bottom tab bar. There is no sample data: everything shown comes from your account.

## Data and privacy

- Synced messages, threads, reports, items, corrections and schedules are stored in the configured database.
- Slack tokens are encrypted at rest with Fernet and revoked when Slack is disconnected or the organization is deleted.
- With `AI_PROVIDER=rules` (the default), no message content leaves the server. With a cloud provider, message content is sent to it when a report is made, and the UI shows which provider is active.
- No telemetry is included.

## Testing

```bash
python -m pytest -q                            # unit, API, migration and Slack stand-in tests
TEST_DATABASE_URL=postgresql+psycopg://... python -m pytest -q   # the same on Postgres
python -m ruff check app eval tests migrations
python eval/run_eval.py --json                 # rules evaluation and thresholds
python -m tests.slack_double --port 8899       # a local Slack to point SLACK_API_URL / SLACK_AUTHORIZE_URL at
```

CI runs these on Python 3.11 to 3.13 and on Postgres for every pull request.

## Limitations

- Slack has been exercised through a faithful local stand-in, not a live workspace. Try it with your own Slack app before inviting customers.
- The evaluation covers 25 synthetic threads, one run per method. It is a regression gate, not a benchmark.
- No two-factor sign-in or single sign-on yet.
- Microsoft Teams is not supported.

## License

MIT. See [LICENSE](LICENSE).
