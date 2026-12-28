"""Migrations build the same schema as the models, and older databases are adopted safely."""
import os

from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect, text

import app.models  # noqa: F401
from app.db.migrate import run_migrations
from app.db.session import Base


def _engine(tmp_path, name):
    url = os.environ.get("TEST_DATABASE_URL")
    if url:
        engine = create_engine(url)
        with engine.begin() as conn:
            Base.metadata.drop_all(bind=conn)
            conn.execute(text("DROP TABLE IF EXISTS alembic_version"))
        return engine
    return create_engine(f"sqlite:///{tmp_path / name}")


def test_migrations_match_the_models(tmp_path):
    engine = _engine(tmp_path, "fresh.db")
    run_migrations(engine)
    run_migrations(engine)  # running again on start is a no-op
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn, opts={"compare_type": False}), Base.metadata)
    assert diff == [], diff
    engine.dispose()


def test_older_database_is_adopted_without_losing_data(tmp_path):
    engine = _engine(tmp_path, "old.db")
    ts = "TIMESTAMP" if engine.dialect.name == "postgresql" else "DATETIME"
    with engine.begin() as conn:
        conn.execute(text(f"CREATE TABLE organizations (id INTEGER PRIMARY KEY, name VARCHAR(120) NOT NULL, created_at {ts} NOT NULL)"))
        conn.execute(text("CREATE TABLE accounts (id INTEGER PRIMARY KEY, email VARCHAR(254) NOT NULL, name VARCHAR(120) NOT NULL, "
                          f"password_hash VARCHAR(255) NOT NULL, is_active BOOLEAN NOT NULL, created_at {ts} NOT NULL, last_login_at {ts})"))
        conn.execute(text("INSERT INTO organizations (id, name, created_at) VALUES (1, 'Acme', '2026-01-01')"))
    run_migrations(engine)
    inspector = inspect(engine)
    assert "report_schedules" in inspector.get_table_names()
    assert "timezone" in {c["name"] for c in inspector.get_columns("organizations")}
    if engine.dialect.name == "sqlite":  # Postgres databases always had this column
        assert "email_verified_at" in {c["name"] for c in inspector.get_columns("accounts")}
    with engine.connect() as conn:
        assert conn.execute(text("SELECT name, timezone FROM organizations")).one() == ("Acme", "UTC")
        assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar() == "0001"
    engine.dispose()
