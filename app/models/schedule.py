"""Automatic reports: sync a channel, build its report and share it on a schedule."""
from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, String, Text

from app.core.clock import utcnow
from app.db.base import Base


class ReportSchedule(Base):
    __tablename__ = "report_schedules"

    id = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    channel_id = Column(Integer, ForeignKey("channels.id", ondelete="CASCADE"), nullable=False, unique=True)
    frequency = Column(String(10), nullable=False, default="daily")  # daily | weekly
    weekday = Column(Integer, nullable=False, default=0)  # 0 = Monday, for weekly
    hour = Column(Integer, nullable=False, default=9)  # local hour in the organization's time zone
    minute = Column(Integer, nullable=False, default=0)
    post_to_slack = Column(Boolean, nullable=False, default=True)
    email_team = Column(Boolean, nullable=False, default=False)
    enabled = Column(Boolean, nullable=False, default=True)
    next_run_at = Column(DateTime, nullable=True, index=True)  # naive UTC
    last_run_at = Column(DateTime, nullable=True)
    last_status = Column(String(20), nullable=True)  # ok | failed | skipped
    last_error = Column(Text, nullable=True)
    last_report_id = Column(Integer, ForeignKey("reports.id", ondelete="SET NULL"), nullable=True)
    created_by_id = Column(Integer, ForeignKey("accounts.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime, default=utcnow, nullable=False)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)
