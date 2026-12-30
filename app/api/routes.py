"""REST API endpoints powering the SRE Incident Command Hub UI and integrations."""

from typing import Any

from fastapi import APIRouter, Depends, Header, Query, Request, status
from sqlalchemy import or_, select, text
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.exceptions import NotFoundError, UnauthorizedAlertError
from app.db.session import get_db
from app.models.entities import Incident, IncidentState, SeverityLevel
from app.schemas.dto import (
    DashboardOverviewResponse,
    ExternalAlertIngestRequest,
    IncidentCreateRequest,
    IncidentDetailResponse,
    IncidentSummaryResponse,
    IncidentTransitionRequest,
    PostmortemResponse,
    SimulateSpikeRequest,
    TimelineNoteCreateRequest,
)
from app.services.incidents import (
    append_timeline_note,
    build_dashboard_overview,
    create_incident,
    generate_postmortem,
    ingest_external_alert,
    simulate_traffic_spike,
    to_incident_detail,
    to_incident_summary,
    transition_incident_state,
)

router = APIRouter()


def get_app_settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


@router.get("/health", tags=["Health"])
def health_probe(db: Session = Depends(get_db)) -> dict[str, str]:
    db.execute(text("SELECT 1"))
    return {"status": "healthy", "database": "connected"}


@router.get(
    "/api/v1/dashboard/overview",
    response_model=DashboardOverviewResponse,
    tags=["Dashboard & SLO"],
)
def get_overview(db: Session = Depends(get_db)) -> DashboardOverviewResponse:
    """Return global MTTA/MTTR KPIs and per-service Error Budget & Burn Rate metrics."""
    return build_dashboard_overview(db)


@router.get(
    "/api/v1/incidents",
    response_model=list[IncidentSummaryResponse],
    tags=["Incidents"],
)
def list_incidents(
    incident_status: IncidentState | None = Query(default=None, alias="status"),
    severity: SeverityLevel | None = Query(default=None),
    search: str | None = Query(default=None, max_length=120),
    db: Session = Depends(get_db),
) -> list[IncidentSummaryResponse]:
    """List incidents with optional status, severity, and text search filters."""
    stmt: Any = select(Incident)
    if incident_status is not None:
        stmt = stmt.where(Incident.status == incident_status.value)
    if severity is not None:
        stmt = stmt.where(Incident.severity == severity.value)
    if search and search.strip():
        term = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(
                Incident.title.ilike(term),
                Incident.summary.ilike(term),
                Incident.commander.ilike(term),
            )
        )
    stmt = stmt.order_by(Incident.opened_at.desc())
    return [to_incident_summary(inc) for inc in db.scalars(stmt)]


@router.post(
    "/api/v1/incidents",
    response_model=IncidentDetailResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["Incidents"],
)
def open_incident(
    payload: IncidentCreateRequest,
    db: Session = Depends(get_db),
) -> IncidentDetailResponse:
    """Declare a new SRE incident."""
    incident = create_incident(db, payload)
    return to_incident_detail(incident)


@router.get(
    "/api/v1/incidents/{incident_id}",
    response_model=IncidentDetailResponse,
    tags=["Incidents"],
)
def read_incident(
    incident_id: str,
    db: Session = Depends(get_db),
) -> IncidentDetailResponse:
    """Retrieve full incident details and chronological timeline."""
    incident = db.scalar(select(Incident).where(Incident.id == incident_id))
    if incident is None:
        raise NotFoundError(f"Incident '{incident_id}' not found.")
    return to_incident_detail(incident)


@router.post(
    "/api/v1/incidents/{incident_id}/transitions",
    response_model=IncidentDetailResponse,
    tags=["Incidents"],
)
def transition_incident(
    incident_id: str,
    payload: IncidentTransitionRequest,
    db: Session = Depends(get_db),
) -> IncidentDetailResponse:
    """Transition incident lifecycle state (`OPEN -> ACKNOWLEDGED -> MITIGATED -> RESOLVED`)."""
    updated = transition_incident_state(db, incident_id, payload)
    return to_incident_detail(updated)


@router.post(
    "/api/v1/incidents/{incident_id}/notes",
    response_model=IncidentDetailResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["Incidents"],
)
def add_incident_note(
    incident_id: str,
    payload: TimelineNoteCreateRequest,
    db: Session = Depends(get_db),
) -> IncidentDetailResponse:
    """Append an investigation or mitigation note to the incident timeline."""
    updated = append_timeline_note(db, incident_id, payload)
    return to_incident_detail(updated)


@router.get(
    "/api/v1/incidents/{incident_id}/postmortem",
    response_model=PostmortemResponse,
    tags=["Postmortem"],
)
def get_incident_postmortem(
    incident_id: str,
    db: Session = Depends(get_db),
) -> PostmortemResponse:
    """Generate a structured blameless Markdown Postmortem for the incident."""
    return generate_postmortem(db, incident_id)


@router.post(
    "/api/v1/simulate/spike",
    response_model=IncidentDetailResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["Simulation & Chaos"],
)
def trigger_chaos_spike(
    payload: SimulateSpikeRequest,
    db: Session = Depends(get_db),
) -> IncidentDetailResponse:
    """Simulate a 1h SLO error-budget burn spike and open an automated incident."""
    incident = simulate_traffic_spike(db, payload)
    return to_incident_detail(incident)


@router.post(
    "/api/v1/alerts/ingest",
    response_model=IncidentDetailResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["External Integrations"],
)
def ingest_alertmanager_webhook(
    payload: ExternalAlertIngestRequest,
    x_alert_token: str | None = Header(default=None, alias="X-Alert-Token"),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> IncidentDetailResponse:
    """Authenticated webhook endpoint for Prometheus / Alertmanager firing alerts."""
    if not settings.verify_alert_token(x_alert_token):
        raise UnauthorizedAlertError(
            "Missing or invalid X-Alert-Token header for alert ingestion."
        )
    incident = ingest_external_alert(db, payload)
    return to_incident_detail(incident)
