"""ORM models for monitored microservices, SRE incidents, and audit timelines."""

import secrets
from datetime import UTC, datetime
from enum import StrEnum

from sqlalchemy import DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _prefixed_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(6)}"


class SeverityLevel(StrEnum):
    SEV1 = "SEV1"
    SEV2 = "SEV2"
    SEV3 = "SEV3"


class IncidentState(StrEnum):
    OPEN = "OPEN"
    ACKNOWLEDGED = "ACKNOWLEDGED"
    MITIGATED = "MITIGATED"
    RESOLVED = "RESOLVED"


class BurnHealth(StrEnum):
    CRITICAL_BURN = "CRITICAL_BURN"
    FAST_BURN = "FAST_BURN"
    ELEVATED = "ELEVATED"
    HEALTHY = "HEALTHY"


class TimelineEntryType(StrEnum):
    STATE_CHANGE = "STATE_CHANGE"
    NOTE = "NOTE"
    ALERT_TRIGGER = "ALERT_TRIGGER"


class MonitoredService(Base):
    """Production service tracked by SLO Error Budget and burn-rate telemetry."""

    __tablename__ = "monitored_services"

    id: Mapped[str] = mapped_column(
        String(24), primary_key=True, default=lambda: _prefixed_id("svc")
    )
    slug: Mapped[str] = mapped_column(String(80), unique=True, index=True, nullable=False)
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    tier: Mapped[str] = mapped_column(String(20), nullable=False)
    owner_squad: Mapped[str] = mapped_column(String(80), nullable=False)
    slo_target_pct: Mapped[float] = mapped_column(Float, nullable=False)
    total_requests_30d: Mapped[int] = mapped_column(Integer, nullable=False)
    failed_requests_30d: Mapped[int] = mapped_column(Integer, nullable=False)
    recent_requests_1h: Mapped[int] = mapped_column(Integer, nullable=False)
    recent_failures_1h: Mapped[int] = mapped_column(Integer, nullable=False)
    latency_p95_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, nullable=False
    )

    incidents: Mapped[list["Incident"]] = relationship(
        back_populates="service", cascade="all, delete-orphan"
    )


class Incident(Base):
    """Production incident with full lifecycle timestamps for MTTA and MTTR analytics."""

    __tablename__ = "incidents"

    id: Mapped[str] = mapped_column(
        String(24), primary_key=True, default=lambda: _prefixed_id("inc")
    )
    service_id: Mapped[str] = mapped_column(
        String(24), ForeignKey("monitored_services.id", ondelete="CASCADE"), index=True
    )
    title: Mapped[str] = mapped_column(String(180), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    severity: Mapped[str] = mapped_column(String(12), index=True, nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), default=IncidentState.OPEN.value, index=True, nullable=False
    )
    commander: Mapped[str] = mapped_column(String(100), nullable=False)
    root_cause: Mapped[str | None] = mapped_column(Text, nullable=True)

    opened_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, nullable=False
    )
    acknowledged_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    mitigated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    service: Mapped["MonitoredService"] = relationship(back_populates="incidents")
    timeline: Mapped[list["IncidentTimelineEntry"]] = relationship(
        back_populates="incident",
        cascade="all, delete-orphan",
        order_by="IncidentTimelineEntry.created_at",
    )


class IncidentTimelineEntry(Base):
    """Immutable chronological audit event within an incident response."""

    __tablename__ = "incident_timeline_entries"

    id: Mapped[str] = mapped_column(
        String(24), primary_key=True, default=lambda: _prefixed_id("tl")
    )
    incident_id: Mapped[str] = mapped_column(
        String(24), ForeignKey("incidents.id", ondelete="CASCADE"), index=True
    )
    entry_type: Mapped[str] = mapped_column(String(24), nullable=False)
    author: Mapped[str] = mapped_column(String(100), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, nullable=False
    )

    incident: Mapped["Incident"] = relationship(back_populates="timeline")
