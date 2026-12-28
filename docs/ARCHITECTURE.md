# Architecture

One FastAPI process serves the API (`/api/v1`), the web app (`/ui/`) and the public pages (`/`, `/privacy`, `/terms`), and runs the report scheduler.

- `app/api/` - routes: account (sign-up, sign-in, email confirmation, password, deletion), team, auth (Slack OAuth), slack (channels), sync, reports, paste, dashboard, schedules, organization, ai.
- `app/core/` - settings, authentication and roles (`auth.py`), per-organization queries (`tenancy.py`), token encryption.
- `app/models/` - SQLAlchemy models. Every customer record hangs off an organization.
- `app/services/` - Slack client (`slack_service.py`), incremental sync (`sync_service.py`), report extraction (rules or a model), exports, email, the scheduler (`scheduler.py`) and data export/deletion (`data_lifecycle.py`).
- `migrations/` - Alembic migrations, applied on start (`app/db/migrate.py`).
- `web/` - the app (`index.html`, `assets/app.js`, `assets/app.css`, no build step) and the public pages (`pages/`).
- `tests/slack_double.py` - a local stand-in for the Slack Web API and OAuth used by the end-to-end tests.

The scheduler wakes every `SCHEDULER_INTERVAL_SECONDS`, claims each due schedule with a conditional update (so two processes never run the same one), syncs the channel, makes the report, and posts and/or emails it.
