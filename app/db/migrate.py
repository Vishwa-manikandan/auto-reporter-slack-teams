"""Database schema upgrades, run when the app starts.

New databases are built by Alembic migrations (``migrations/``). Databases made
by older versions of the app, before migrations existed, are brought up to the
baseline in place and then marked as being at the current revision.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Dict, List

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine

logger = logging.getLogger("auto_reporter.migrate")
ROOT = Path(__file__).resolve().parents[2]

# Columns older SQLite databases may be missing (create_all never added columns).
_ADDITIONS: Dict[str, Dict[str, str]] = {
    "accounts": {"email_verified_at": "DATETIME"},
    "organizations": {"timezone": "VARCHAR(64) NOT NULL DEFAULT 'UTC'"},
    "workspaces": {"organization_id": "INTEGER REFERENCES organizations(id)"},
    "reports": {"organization_id": "INTEGER REFERENCES organizations(id)"},
    "oauth_states": {
        "organization_id": "INTEGER REFERENCES organizations(id)",
        "account_id": "INTEGER REFERENCES accounts(id)",
    },
    "report_items": {
        "done": "BOOLEAN NOT NULL DEFAULT 0",
        "confidence": "FLOAT",
        "position": "INTEGER NOT NULL DEFAULT 0",
    },
}


# Columns added after Postgres support shipped, valid DDL on every database.
_PORTABLE_ADDITIONS: Dict[str, Dict[str, str]] = {
    "organizations": {"timezone": "VARCHAR(64) NOT NULL DEFAULT 'UTC'"},
}


def ensure_schema(engine: Engine) -> List[str]:
    """Add missing columns to a pre-migrations database, returning what was applied."""
    additions = _ADDITIONS if engine.dialect.name == "sqlite" else _PORTABLE_ADDITIONS
    applied: List[str] = []
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    with engine.begin() as connection:
        for table, columns in additions.items():
            if table not in tables:
                continue
            existing = {column["name"] for column in inspector.get_columns(table)}
            for name, ddl in columns.items():
                if name in existing:
                    continue
                connection.execute(text(f'ALTER TABLE "{table}" ADD COLUMN "{name}" {ddl}'))
                applied.append(f"{table}.{name}")
    return applied


def _config() -> Config:
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "migrations"))
    return config


def run_migrations(engine: Engine) -> None:
    from app.db.session import Base
    import app.models  # noqa: F401

    tables = set(inspect(engine).get_table_names())
    adopt = "alembic_version" not in tables and "accounts" in tables
    applied = ensure_schema(engine) if adopt else []
    config = _config()
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        if adopt:
            # Made by an older version with create_all: bring it to the baseline, then adopt migrations.
            Base.metadata.create_all(bind=connection)
            command.stamp(config, "0001")
            logger.info("Adopted existing database into migrations%s", f" (added {', '.join(applied)})" if applied else "")
        command.upgrade(config, "head")
