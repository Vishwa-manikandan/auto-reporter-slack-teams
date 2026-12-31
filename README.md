# Auto-Reporter for Slack Teams

![Auto-Reporter — Deploy is on hold → Blocker found in Slack → Review with source link](docs/motion/workflow.svg)

**Python · FastAPI · PostgreSQL · Slack · Ollama**

Turn your team's Slack conversations into status reports you can check, correct and share. Auto-Reporter groups blockers, action items, decisions, bugs and feature requests, quotes the message each item came from, and records corrections as evaluation data.

**[When do rules beat a local model?](ENGINEERING_DECISIONS.md)** · [Explore 25 threads](eval/THREADS.md) · [Try it offline](#try-it-offline) · [CI runs](https://github.com/Vishwa-manikandan/auto-reporter-slack-teams/actions/workflows/ci.yml)

On 25 synthetic Slack threads, the rules matched all expected labels and owners in **20 threads**. A single local Llama 3.2 run matched **14**. Each method caught cases the other missed.

## Try it offline

From a checkout with Python 3.11–3.13, run the same extractor the evaluation uses. These commands need no Slack credentials, model or third-party packages.

```bash
python -m eval.inspect_thread
python -m eval.inspect_thread hard-implicit-blocker
python -m eval.inspect_thread --text "The deploy is not blocked anymore."
python eval/run_eval.py
```

The first command finds a blocker and assigns the follow-up to Sam. The second exposes a missed blocker. The third checks how the rules handle negation. Use `--list` with the inspector to see every case ID.

## Run it

```bash
cp .env.example .env        # set TOKEN_ENCRYPTION_KEY and your Slack app values
docker compose up --build   # API + Postgres on http://localhost:8000
```

Or without Docker (SQLite, plain http):

```bash
pip install -r requirements.txt
SESSION_COOKIE_SECURE=false uvicorn app.main:app --reload
```

Open http://localhost:8000, create an account, and follow the setup steps:

1. **Connect Slack.** Each organization connects its own workspace through OAuth. Tokens are encrypted at rest. There is no shared bot token.
2. **Choose channels.** Public channels are joined automatically; invite the app to private ones.
3. **Sync** recent messages.
4. **Create a report** for the last 24 hours or 7 days, then edit it, tick items off, flag wrong ones, export it or post it to Slack.

You can also paste a conversation under **New report** without connecting Slack.

### Accounts and security

- New accounts confirm their email before they can use the app (`REQUIRE_EMAIL_VERIFICATION`). People can reset a forgotten password by email, change it under **Account**, and are signed out everywhere else when they do.
- Owners invite teammates by email under **Team**, as owners or members. Owners connect Slack and manage the team; members create, edit and share reports. An organization always keeps at least one owner, and removing someone signs them out of it straight away. One person can belong to several organizations and switch between them.
- Emails go through any SMTP provider (`EMAIL_BACKEND=smtp`). With `EMAIL_BACKEND=console` they are printed to the server log, and the Team page shows owners the invitation link to share by hand.
- Sign-up creates an organization; every workspace, channel, message and report belongs to one, and other customers' records return 404.
- Passwords are hashed with scrypt. Sessions are HttpOnly, SameSite=Lax, Secure cookies stored only as hashes. Requests that change data need the session's CSRF token. Failed sign-ins are rate limited.
- `ALLOW_SIGNUP=false` closes registration.

### Extraction

`AI_PROVIDER=rules` (default) uses the built-in rule extractor on your real messages; no key or model is needed. Set `anthropic`, `openai` or `ollama` to use a model; if a call fails, the report falls back to rules and says so.

## Why this exists

Status updates are scattered across long threads, so decisions and blockers get lost between standups. This is for small engineering teams that already talk in Slack and want a report they can verify rather than a summary they have to trust. The difference is that every item carries a confidence score (cue strength for rules, model-reported for AI) and a source message, the extractor is scored against labelled threads, and the UI records when an item is wrong.

## Status

Only features with an automated test or a recorded check are marked Working.

| Area | Status | Evidence |
| --- | --- | --- |
| FastAPI service | Working | [`tests/test_api.py`](tests/test_api.py) |
| Rule extractor (negation, quotes, owners) | Working | [`tests/test_rule_extractor.py`](tests/test_rule_extractor.py) |
| Labelled evaluation harness | Working | [`tests/test_eval.py`](tests/test_eval.py), [`eval/run_eval.py`](eval/run_eval.py) |
| Accounts, sign-in sessions, CSRF, rate limiting | Working | [`tests/test_account.py`](tests/test_account.py) |
| Protected routes require sign-in and enforce organization boundaries | Working | [`tests/test_isolation.py`](tests/test_isolation.py) |
| Connect, choose channels, sync, daily/weekly channel reports | Working (Slack mocked) | [`tests/test_channel_reports.py`](tests/test_channel_reports.py) |
| Reports from pasted text, persistence | Working | [`tests/test_reports_demo.py`](tests/test_reports_demo.py) |
| Postgres | Configured | Postgres job configured in [CI](.github/workflows/ci.yml) |
| Done state, edit, reorder, delete items | Working | [`tests/test_reports_demo.py`](tests/test_reports_demo.py) |
| Corrections ("Wrong?") | Working | [`tests/test_reports_demo.py`](tests/test_reports_demo.py) |
| Markdown / Slack / email export | Working | [`tests/test_reports_demo.py`](tests/test_reports_demo.py) |
| Export provenance and confidence meaning | Working | [`tests/test_reports_demo.py`](tests/test_reports_demo.py) |
| Web UI (sign-up, setup, reports, paste) | Partial | Driven end to end in Chromium against the live API; Slack-connected screens not yet run against a live workspace |
| AI providers (Anthropic, Ollama, OpenAI) | Partial | Provider switch and status endpoint exist; only `rules` runs in CI. Ollama was measured separately below |
| Slack OAuth | Partial | [`tests/test_oauth.py`](tests/test_oauth.py); not verified against a live workspace here |
| Slack channel sync | Partial | [`tests/test_slack_service.py`](tests/test_slack_service.py); not verified against a live workspace |
| Send report to Slack | Partial | Missing-token path tested; not sent to a live channel in this environment |
| CLI reporter (`autoreporter/`) | Partial | Runs locally; not covered by CI |
| Electron desktop app | Partial | Shell exists; report generation uses the CLI rule engine, not the FastAPI path |
| Docker | Partial | Dockerfile and compose file exist; not built in this environment |
| Mobile app | Not implemented | Expo scaffold with hardcoded sample data |
| Slack Bolt plugin | Not implemented | Placeholder handlers only |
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

## Quick start

```bash
git clone https://github.com/Vishwa-manikandan/auto-reporter-slack-teams.git
cd auto-reporter-slack-teams
python -m venv venv
# Windows: venv\Scripts\activate
# macOS/Linux: source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
uvicorn app.main:app --reload
```

- API: http://localhost:8000
- Web UI: http://localhost:8000/ui/
- Health: http://localhost:8000/health
- OpenAPI docs: http://localhost:8000/docs

Database tables are created on startup. Existing SQLite databases get the new `report_items` columns added by a small SQLite-only migration shim; other databases need a manual migration.

## Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `DATABASE_URL` | `sqlite:///./autoreporter.db` | SQLAlchemy connection string |
| `CORS_ORIGINS` | `http://localhost:3000,http://localhost:8000` | Comma-separated allowed origins |
| `DEBUG` | `false` | Debug mode |
| `APP_NAME` | `Auto-Reporter` | Application name |
| `SLACK_BOT_TOKEN` | empty | Bot token for the standalone CLI only (the web app uses each organization's OAuth token) |
| `SLACK_CHANNEL_ID` | empty | Default channel for the standalone CLI only |
| `SLACK_CHANNEL_NAME` | empty | Display name in CLI reports |
| `SLACK_API_TIMEOUT` | `30.0` | Slack API timeout, seconds |
| `SLACK_CLIENT_ID` | empty | Slack app client id for OAuth |
| `SLACK_CLIENT_SECRET` | empty | Slack app client secret for OAuth |
| `SLACK_REDIRECT_URI` | empty | Must match the Slack app redirect URL |
| `SLACK_SCOPES` | `channels:read,groups:read,chat:write,users:read` | Requested OAuth scopes |
| `SLACK_SIGNING_SECRET` | empty | Webhook signature verification (not currently exercised) |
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

## API

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/health` | Service and database health |
| `GET` | `/api/v1/ai/status` | Effective AI provider, model and fallback reason |
| `POST` | `/api/v1/account/signup` | Create an account and organization (public) |
| `POST` | `/api/v1/account/login` | Sign in (public) |
| `POST` | `/api/v1/account/logout` | Sign out |
| `GET` | `/api/v1/account/me` | Current account, organization and CSRF token |
| `GET` | `/api/v1/account/setup` | Setup progress for the guided setup screen |
| `POST` | `/api/v1/account/switch` | Switch to another organization you belong to |
| `POST` | `/api/v1/account/verify` | Confirm an email address with the emailed token (public) |
| `POST` | `/api/v1/account/verify/resend` | Send a new confirmation email |
| `POST` | `/api/v1/account/password/forgot` | Email a reset link; same answer whether or not the account exists (public) |
| `POST` | `/api/v1/account/password/reset` | Set a new password with the emailed token (public) |
| `POST` | `/api/v1/account/password/change` | Change password; signs out other sessions |
| `PATCH` | `/api/v1/account/profile` | Change your name |
| `GET` | `/api/v1/account/invites/{token}` | Preview an invitation (public) |
| `POST` | `/api/v1/account/invites/accept` | Join an organization (public; existing accounts must be signed in) |
| `GET` | `/api/v1/dashboard` | Home screen: open blockers, action items, Slack activity and channels from current reports |
| `GET` | `/api/v1/team` | Members, and pending invitations for owners |
| `POST` | `/api/v1/team/invites` | Invite someone (owners) |
| `DELETE` | `/api/v1/team/invites/{id}` | Cancel an invitation (owners) |
| `PATCH` | `/api/v1/team/members/{id}` | Change a member's role (owners) |
| `DELETE` | `/api/v1/team/members/{id}` | Remove a member (owners) |
| `POST` | `/api/v1/reports/from-text` | Generate and persist a report from pasted messages |
| `POST` | `/api/v1/reports/daily` | Generate a daily report from synced Slack messages |
| `POST` | `/api/v1/reports/weekly` | Generate a weekly report from synced Slack messages |
| `GET` | `/api/v1/reports?q=` | List reports, optionally searching titles and summaries |
| `GET` | `/api/v1/reports/{id}` | Report with items |
| `PATCH` | `/api/v1/reports/{id}/items/{item_id}` | Edit text, owner, done state or position |
| `DELETE` | `/api/v1/reports/{id}/items/{item_id}` | Delete an item |
| `POST` | `/api/v1/reports/{id}/items/{item_id}/correction` | Record "wrong" / "ok" feedback |
| `GET` | `/api/v1/reports/{id}/corrections` | List feedback for a report |
| `GET` | `/api/v1/reports/{id}/export?format=` | `markdown`, `slack` or `email` |
| `POST` | `/api/v1/reports/{id}/regenerate` | Regenerate a channel report |
| `DELETE` | `/api/v1/reports/{id}` | Delete a report |
| `GET` | `/api/v1/auth/slack/install` | Start OAuth (owners) |
| `GET` | `/api/v1/auth/slack/callback` | OAuth callback |
| `POST` | `/api/v1/auth/workspaces/{id}/disconnect` | Disconnect Slack and revoke its token (owners) |
| `GET` | `/api/v1/slack/status` | Slack connection status |
| `GET` | `/api/v1/slack/channels` | Discover channels |
| `POST` | `/api/v1/slack/channels/select` | Select channels |
| `POST` | `/api/v1/slack/post` | Send a report or text to a channel |
| `POST` | `/api/v1/sync/start` | Start a channel sync |
| `GET` | `/api/v1/sync/status` | Sync status |

## Architecture

```mermaid
flowchart LR
    Slack[Slack workspace] --> OAuth[OAuth install and callback]
    OAuth --> DB[(SQLite)]
    Slack --> Sync[Sync service]
    Sync --> DB
    DB --> ReportGen[Report generator]
    ReportGen --> Rules[Rule extractor]
    ReportGen --> AI[AI provider<br/>rules / Anthropic / Ollama / OpenAI]
    Rules --> ReportGen
    AI --> ReportGen
    ReportGen --> DB
    DB --> API[FastAPI]
    API --> UI[Web UI /ui/]
    API --> Desktop[Electron shell]
    API --> CLI[CLI reporter]
    Eval[Labelled eval set] --> Rules
    Eval --> AI
```

- The rule extractor and the AI provider are interchangeable; the report generator records which one produced a report.
- Reports and items are persisted, so done state, edits and ordering survive a refresh.
- Exports are rendered from stored items, not from the model response, so what you share matches what you reviewed; the provenance and confidence note is part of every export.

## Web UI

The UI at `/ui/` is dependency-free HTML, CSS and JavaScript served from the same origin as the API, under a strict Content-Security-Policy. It has:

- sign-in and account creation;
- a guided setup: connect Slack, choose channels, sync, first report;
- reports from a Slack channel or from pasted text, for the last 24 hours or 7 days;
- a report history;
- for each item: a quote of the source message, confidence, edit, reorder, delete, done and "Wrong?";
- Markdown, Slack-text and email exports, and posting to one of your channels.

The web dashboard uses your account data. The separate [offline inspector](#try-it-offline) uses synthetic examples.

## Data and privacy

- Synced messages, threads, reports, items, corrections and OAuth state are stored in the configured database (SQLite by default).
- Slack tokens are encrypted at rest with Fernet when OAuth is used.
- With `AI_PROVIDER=rules` (the default), no message content leaves the machine.
- With a cloud provider, message content is sent to that provider when a report is generated. The UI shows which provider is active.
- No telemetry is included.

## Testing

```bash
python -m pytest -q
python -m ruff check app eval tests # lint baseline
python eval/run_eval.py --json      # rules evaluation and thresholds
```

CI is configured to run all three on pushes and pull requests. No badge is shown yet; a badge should only appear after the workflow has actually gone green on GitHub.

## Limitations and roadmap

- [Account tests](tests/test_account.py) cover sign-in limits and sessions. [Isolation tests](tests/test_isolation.py) check access across organizations.
- CI is configured for SQLite and PostgreSQL. `create_all` plus a SQLite-only column shim is not a migration strategy; Alembic is still a TODO.
- The evaluation covers 25 synthetic threads, one run per method. It is a regression gate, not a benchmark.
- The desktop app still uses the CLI rule engine rather than the FastAPI path.
- Slack OAuth, sync and posting are unit-tested but were not exercised against a live workspace here.
- The Docker and Electron build commands are provided but were not verified in this environment.
- The mobile app, Slack Bolt plugin and Teams integration are not implemented.

Roadmap:

- [ ] Alembic migrations
- [ ] Automated browser test for the UI
- [ ] Live-workspace Slack integration test
- [ ] Larger-model evaluation row (Anthropic/OpenAI) under the same harness
- [ ] Unify the desktop app with the FastAPI report path
- [ ] Complete or remove the mobile/plugin scaffolds

## Documentation notes

This README replaces earlier claims that were not supported by the code:

- Removed "Phase 1 Foundation", "All Phases Complete" and "Production deployment ready". There is no production deployment or phase tracking in the repository.
- Downgraded Microsoft Teams, the mobile app and the Slack Bolt plugin from advertised features to Planned/Not implemented; the directories contain scaffolds or placeholders.
- Removed the claim that the desktop app uses the AI backend. It calls the rule-based CLI.
- Removed `BharatCode.txt`. It contained a two-line note and no integration code existed.
- Marked Docker and Electron build commands as unverified rather than presenting them as tested.

## License

MIT. See [LICENSE](LICENSE).
