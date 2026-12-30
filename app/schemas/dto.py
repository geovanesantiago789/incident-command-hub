"""Pydantic v2 contracts with input sanitization for Incident Command Hub."""

import re
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.entities import BurnHealth, IncidentState, SeverityLevel

_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
_SLUG_PATTERN = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")


def _clean_text(value: str) -> str:
    return _CONTROL_CHARS.sub("", value).strip()


class ServiceSLOResponse(BaseModel):
    id: str
    slug: str
    display_name: str
    tier: str
    owner_squad: str
    slo_target_pct: float
    availability_30d_pct: float
    error_budget_remaining_pct: float
    burn_rate_1h: float
    burn_health: BurnHealth
    latency_p95_ms: int
    active_incidents_count: int


class IncidentCreateRequest(BaseModel):
    service_slug: str = Field(..., min_length=3, max_length=80)
    title: str = Field(..., min_length=5, max_length=180)
    summary: str = Field(..., min_length=10, max_length=2000)
    severity: SeverityLevel
    commander: str = Field(..., min_length=2, max_length=100)

    @field_validator("service_slug")
    @classmethod
    def validate_slug(cls, value: str) -> str:
        normalized = _clean_text(value).lower()
        if not _SLUG_PATTERN.match(normalized):
            msg = "service_slug must use lowercase kebab-case (e.g. 'payments-authorizer')."
            raise ValueError(msg)
        return normalized

    @field_validator("title", "summary", "commander")
    @classmethod
    def sanitize_text_fields(cls, value: str) -> str:
        cleaned = _clean_text(value)
        if not cleaned:
            msg = "Text field cannot be blank."
            raise ValueError(msg)
        return cleaned


class IncidentTransitionRequest(BaseModel):
    target_status: IncidentState
    actor: str = Field(..., min_length=2, max_length=100)
    note: str = Field(default="", max_length=1500)
    root_cause: str | None = Field(default=None, max_length=2000)

    @field_validator("actor", "note")
    @classmethod
    def sanitize_actor_note(cls, value: str) -> str:
        return _clean_text(value)

    @field_validator("root_cause")
    @classmethod
    def sanitize_root_cause(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = _clean_text(value)
        return cleaned or None


class TimelineNoteCreateRequest(BaseModel):
    author: str = Field(..., min_length=2, max_length=100)
    message: str = Field(..., min_length=3, max_length=1500)

    @field_validator("author", "message")
    @classmethod
    def sanitize_fields(cls, value: str) -> str:
        cleaned = _clean_text(value)
        if not cleaned:
            msg = "Field cannot be blank."
            raise ValueError(msg)
        return cleaned


class ExternalAlertIngestRequest(BaseModel):
    service_slug: str = Field(..., min_length=3, max_length=80)
    alert_name: str = Field(..., min_length=4, max_length=160)
    description: str = Field(..., min_length=8, max_length=1500)
    severity: SeverityLevel = SeverityLevel.SEV2
    failed_requests_delta: int = Field(default=120, ge=0, le=500_000)
    latency_p95_ms: int | None = Field(default=None, ge=1, le=60_000)


class SimulateSpikeRequest(BaseModel):
    service_slug: str | None = None
    severity: SeverityLevel = SeverityLevel.SEV1


class TimelineEntryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    entry_type: str
    author: str
    message: str
    created_at: datetime


class IncidentSummaryResponse(BaseModel):
    id: str
    service_slug: str
    service_name: str
    title: str
    summary: str
    severity: SeverityLevel
    status: IncidentState
    commander: str
    root_cause: str | None
    opened_at: datetime
    acknowledged_at: datetime | None
    mitigated_at: datetime | None
    resolved_at: datetime | None
    mtta_minutes: float | None
    mttr_minutes: float | None


class IncidentDetailResponse(IncidentSummaryResponse):
    timeline: list[TimelineEntryResponse]


class DashboardOverviewResponse(BaseModel):
    active_incidents_count: int
    active_sev1_count: int
    resolved_incidents_count: int
    mtta_avg_minutes: float
    mttr_avg_minutes: float
    global_error_budget_avg_pct: float
    critical_burn_services_count: int
    services: list[ServiceSLOResponse]


class PostmortemResponse(BaseModel):
    incident_id: str
    title: str
    filename: str
    markdown: str
