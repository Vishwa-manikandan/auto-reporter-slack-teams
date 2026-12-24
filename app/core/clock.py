"""UTC clock helper.

The database stores naive UTC datetimes (SQLAlchemy ``DateTime`` without a
timezone). ``datetime.utcnow()`` is deprecated as of Python 3.12, so this
returns the same naive-UTC value without the deprecated call. Keeping the
values naive avoids comparing aware and naive datetimes against stored rows.
"""
from datetime import datetime, timezone


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)
