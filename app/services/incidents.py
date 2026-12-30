"""Incident lifecycle state machine, MTTA/MTTR analytics, chaos simulator, and postmortems."""

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import DomainError, InvalidTransitionError, NotFoundError
from app.models.entities import (
    BurnHealth,
    Incident,
    IncidentState,
    IncidentTimelineEntry,
    MonitoredService,
    SeverityLevel,
    TimelineEntryType,
)
from app.schemas.dto import (
    DashboardOverviewResponse,
    ExternalAlertIngestRequest,
    IncidentCreateRequest,
    IncidentDetailResponse,
    IncidentSummaryResponse,
    IncidentTransitionRequest,
    PostmortemResponse,
    ServiceSLOResponse,
    SimulateSpikeRequest,
    TimelineEntryResponse,
    TimelineNoteCreateRequest,
)
from app.services.slo_engine import evaluate_service_slo

_ALLOWED_TRANSITIONS: dict[IncidentState, set[IncidentState]] = {
    IncidentState.OPEN: {IncidentState.ACKNOWLEDGED, IncidentState.MITIGATED},
    IncidentState.ACKNOWLEDGED: {IncidentState.MITIGATED, IncidentState.RESOLVED},
    IncidentState.MITIGATED: {IncidentState.RESOLVED},
    IncidentState.RESOLVED: set(),
}


def as_utc(dt: datetime) -> datetime:
    """Normalize SQLite-loaded naive timestamps back to UTC-aware datetimes."""
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def compute_mtta_minutes(incident: Incident) -> float | None:
    """Compute Mean Time to Acknowledge (minutes) from `opened_at` to first ACK/Mitigation."""
    ack_ref = incident.acknowledged_at or incident.mitigated_at
    if ack_ref is None:
        return None
    delta_secs = max(0.0, (as_utc(ack_ref) - as_utc(incident.opened_at)).total_seconds())
    return round(delta_secs / 60.0, 1)


def compute_mttr_minutes(incident: Incident) -> float | None:
    """Compute Mean Time to Resolve (minutes) from `opened_at` to `resolved_at`."""
    if incident.resolved_at is None:
        return None
    delta_secs = max(
        0.0, (as_utc(incident.resolved_at) - as_utc(incident.opened_at)).total_seconds()
    )
    return round(delta_secs / 60.0, 1)


def to_incident_summary(incident: Incident) -> IncidentSummaryResponse:
    return IncidentSummaryResponse(
        id=incident.id,
        service_slug=incident.service.slug,
        service_name=incident.service.display_name,
        title=incident.title,
        summary=incident.summary,
        severity=SeverityLevel(incident.severity),
        status=IncidentState(incident.status),
        commander=incident.commander,
        root_cause=incident.root_cause,
        opened_at=as_utc(incident.opened_at),
        acknowledged_at=as_utc(incident.acknowledged_at) if incident.acknowledged_at else None,
        mitigated_at=as_utc(incident.mitigated_at) if incident.mitigated_at else None,
        resolved_at=as_utc(incident.resolved_at) if incident.resolved_at else None,
        mtta_minutes=compute_mtta_minutes(incident),
        mttr_minutes=compute_mttr_minutes(incident),
    )


def to_incident_detail(incident: Incident) -> IncidentDetailResponse:
    base = to_incident_summary(incident)
    entries = [
        TimelineEntryResponse(
            id=entry.id,
            entry_type=entry.entry_type,
            author=entry.author,
            message=entry.message,
            created_at=as_utc(entry.created_at),
        )
        for entry in incident.timeline
    ]
    return IncidentDetailResponse(**base.model_dump(), timeline=entries)


def build_dashboard_overview(db: Session) -> DashboardOverviewResponse:
    """Aggregate global SRE KPIs, MTTA, MTTR, and per-service SLO Error Budget health."""
    services = list(db.scalars(select(MonitoredService).order_by(MonitoredService.tier.asc())))
    incidents = list(db.scalars(select(Incident)))

    active_by_service: dict[str, int] = {}
    active_count = 0
    active_sev1 = 0
    resolved_count = 0
    mtta_samples: list[float] = []
    mttr_samples: list[float] = []

    for inc in incidents:
        if inc.status != IncidentState.RESOLVED.value:
            active_count += 1
            active_by_service[inc.service_id] = active_by_service.get(inc.service_id, 0) + 1
            if inc.severity == SeverityLevel.SEV1.value:
                active_sev1 += 1
        else:
            resolved_count += 1

        mtta = compute_mtta_minutes(inc)
        if mtta is not None:
            mtta_samples.append(mtta)
        mttr = compute_mttr_minutes(inc)
        if mttr is not None:
            mttr_samples.append(mttr)

    service_dtos: list[ServiceSLOResponse] = []
    critical_burn_count = 0
    for svc in services:
        snap = evaluate_service_slo(svc)
        if snap.burn_health == BurnHealth.CRITICAL_BURN:
            critical_burn_count += 1
        service_dtos.append(
            ServiceSLOResponse(
                id=svc.id,
                slug=svc.slug,
                display_name=svc.display_name,
                tier=svc.tier,
                owner_squad=svc.owner_squad,
                slo_target_pct=svc.slo_target_pct,
                availability_30d_pct=snap.availability_30d_pct,
                error_budget_remaining_pct=snap.error_budget_remaining_pct,
                burn_rate_1h=snap.burn_rate_1h,
                burn_health=snap.burn_health,
                latency_p95_ms=svc.latency_p95_ms,
                active_incidents_count=active_by_service.get(svc.id, 0),
            )
        )

    avg_mtta = round(sum(mtta_samples) / len(mtta_samples), 1) if mtta_samples else 0.0
    avg_mttr = round(sum(mttr_samples) / len(mttr_samples), 1) if mttr_samples else 0.0
    avg_budget = (
        round(sum(s.error_budget_remaining_pct for s in service_dtos) / len(service_dtos), 2)
        if service_dtos
        else 100.0
    )

    return DashboardOverviewResponse(
        active_incidents_count=active_count,
        active_sev1_count=active_sev1,
        resolved_incidents_count=resolved_count,
        mtta_avg_minutes=avg_mtta,
        mttr_avg_minutes=avg_mttr,
        global_error_budget_avg_pct=avg_budget,
        critical_burn_services_count=critical_burn_count,
        services=service_dtos,
    )


def create_incident(db: Session, payload: IncidentCreateRequest) -> Incident:
    """Open a new production incident and record its initial timeline entry."""
    service = db.scalar(
        select(MonitoredService).where(MonitoredService.slug == payload.service_slug)
    )
    if service is None:
        raise NotFoundError(f"Monitored service '{payload.service_slug}' not found.")

    now = datetime.now(UTC)
    incident = Incident(
        service_id=service.id,
        title=payload.title,
        summary=payload.summary,
        severity=payload.severity.value,
        status=IncidentState.OPEN.value,
        commander=payload.commander,
        opened_at=now,
    )
    db.add(incident)
    db.flush()

    db.add(
        IncidentTimelineEntry(
            incident_id=incident.id,
            entry_type=TimelineEntryType.STATE_CHANGE.value,
            author=payload.commander,
            message=f"Incidente aberto ({payload.severity.value}): {payload.summary}",
            created_at=now,
        )
    )
    db.commit()
    db.refresh(incident)
    return incident


def transition_incident_state(
    db: Session,
    incident_id: str,
    payload: IncidentTransitionRequest,
) -> Incident:
    """Validate and apply an incident workflow transition."""
    incident = db.scalar(select(Incident).where(Incident.id == incident_id))
    if incident is None:
        raise NotFoundError(f"Incident '{incident_id}' not found.")

    current_state = IncidentState(incident.status)
    target_state = payload.target_status
    if target_state not in _ALLOWED_TRANSITIONS[current_state]:
        allowed = ", ".join(s.value for s in sorted(_ALLOWED_TRANSITIONS[current_state])) or "none"
        raise InvalidTransitionError(
            f"Cannot transition incident from {current_state.value} to {target_state.value}. "
            f"Allowed targets: {allowed}."
        )

    if target_state == IncidentState.RESOLVED:
        effective_root_cause = payload.root_cause or incident.root_cause
        if not effective_root_cause or len(effective_root_cause.strip()) < 10:
            raise DomainError(
                "Resolving an incident requires a root_cause summary of at least 10 characters."
            )
        incident.root_cause = effective_root_cause.strip()

    now = datetime.now(UTC)
    incident.status = target_state.value
    if target_state == IncidentState.ACKNOWLEDGED and incident.acknowledged_at is None:
        incident.acknowledged_at = now
    elif target_state == IncidentState.MITIGATED:
        if incident.acknowledged_at is None:
            incident.acknowledged_at = now
        incident.mitigated_at = now
    elif target_state == IncidentState.RESOLVED:
        if incident.acknowledged_at is None:
            incident.acknowledged_at = now
        if incident.mitigated_at is None:
            incident.mitigated_at = now
        incident.resolved_at = now
        incident.service.recent_failures_1h = max(1, incident.service.recent_failures_1h // 10)
        incident.service.latency_p95_ms = min(incident.service.latency_p95_ms, 240)
        incident.service.updated_at = now

    note_suffix = f" — {payload.note}" if payload.note else ""
    db.add(
        IncidentTimelineEntry(
            incident_id=incident.id,
            entry_type=TimelineEntryType.STATE_CHANGE.value,
            author=payload.actor,
            message=f"Estado alterado: {current_state.value} -> {target_state.value}{note_suffix}",
            created_at=now,
        )
    )
    db.commit()
    db.refresh(incident)
    return incident


def append_timeline_note(
    db: Session,
    incident_id: str,
    payload: TimelineNoteCreateRequest,
) -> Incident:
    """Append an operational investigation or mitigation note to an incident."""
    incident = db.scalar(select(Incident).where(Incident.id == incident_id))
    if incident is None:
        raise NotFoundError(f"Incident '{incident_id}' not found.")

    db.add(
        IncidentTimelineEntry(
            incident_id=incident.id,
            entry_type=TimelineEntryType.NOTE.value,
            author=payload.author,
            message=payload.message,
            created_at=datetime.now(UTC),
        )
    )
    db.commit()
    db.refresh(incident)
    return incident


def simulate_traffic_spike(db: Session, payload: SimulateSpikeRequest) -> Incident:
    """Inject a realistic 1h error-budget burn spike and open a correlated SRE incident."""
    if payload.service_slug:
        service = db.scalar(
            select(MonitoredService).where(MonitoredService.slug == payload.service_slug)
        )
    else:
        service = db.scalar(
            select(MonitoredService).order_by(MonitoredService.slo_target_pct.desc())
        )
    if service is None:
        raise NotFoundError("No monitored service available for simulation.")

    now = datetime.now(UTC)
    allowed_error_ratio = max(1e-6, 1.0 - (service.slo_target_pct / 100.0))
    spike_failures = max(45, int(service.recent_requests_1h * allowed_error_ratio * 18.5))
    service.recent_failures_1h = min(service.recent_requests_1h, spike_failures)
    service.failed_requests_30d += spike_failures
    service.latency_p95_ms = max(service.latency_p95_ms, 1480)
    service.updated_at = now

    snap = evaluate_service_slo(service)
    incident = Incident(
        service_id=service.id,
        title=f"High Error Budget Burn ({snap.burn_rate_1h}x) em {service.display_name}",
        summary=(
            f"Burn rate de 1h atingiu {snap.burn_rate_1h}x (limiar crítico SRE: 14.4x) com "
            f"latência P95 em {service.latency_p95_ms}ms."
        ),
        severity=payload.severity.value,
        status=IncidentState.OPEN.value,
        commander="On-Call SRE Bot",
        opened_at=now,
    )
    db.add(incident)
    db.flush()

    db.add(
        IncidentTimelineEntry(
            incident_id=incident.id,
            entry_type=TimelineEntryType.ALERT_TRIGGER.value,
            author="SLO Burn AlertEngine",
            message=(
                f"Alerta automático disparado: burn_rate_1h={snap.burn_rate_1h}x, "
                f"Error Budget restante={snap.error_budget_remaining_pct}%."
            ),
            created_at=now,
        )
    )
    db.commit()
    db.refresh(incident)
    return incident


def ingest_external_alert(db: Session, payload: ExternalAlertIngestRequest) -> Incident:
    """Create a correlated incident from an authenticated Alertmanager/Prometheus webhook."""
    service = db.scalar(
        select(MonitoredService).where(MonitoredService.slug == payload.service_slug)
    )
    if service is None:
        raise NotFoundError(f"Monitored service '{payload.service_slug}' not found.")

    now = datetime.now(UTC)
    service.recent_failures_1h = min(
        service.recent_requests_1h,
        service.recent_failures_1h + payload.failed_requests_delta,
    )
    service.failed_requests_30d += payload.failed_requests_delta
    if payload.latency_p95_ms is not None:
        service.latency_p95_ms = payload.latency_p95_ms
    service.updated_at = now

    incident = Incident(
        service_id=service.id,
        title=f"[Alertmanager] {payload.alert_name}",
        summary=payload.description,
        severity=payload.severity.value,
        status=IncidentState.OPEN.value,
        commander="Alertmanager Webhook",
        opened_at=now,
    )
    db.add(incident)
    db.flush()

    db.add(
        IncidentTimelineEntry(
            incident_id=incident.id,
            entry_type=TimelineEntryType.ALERT_TRIGGER.value,
            author="Prometheus / Alertmanager",
            message=payload.description,
            created_at=now,
        )
    )
    db.commit()
    db.refresh(incident)
    return incident


def generate_postmortem(db: Session, incident_id: str) -> PostmortemResponse:
    """Build a structured, blameless Markdown SRE Postmortem for an incident."""
    incident = db.scalar(select(Incident).where(Incident.id == incident_id))
    if incident is None:
        raise NotFoundError(f"Incident '{incident_id}' not found.")

    svc = incident.service
    snap = evaluate_service_slo(svc)
    mtta = compute_mtta_minutes(incident)
    mttr = compute_mttr_minutes(incident)

    mtta_label = f"{mtta} min" if mtta is not None else "Em andamento (não reconhecido)"
    mttr_label = f"{mttr} min" if mttr is not None else "Em aberto (não resolvido)"
    root_cause_text = (
        incident.root_cause
        or "Em investigação — incidente ainda não encerrado formalmente."
    )

    timeline_lines = [
        f"- **{as_utc(entry.created_at).strftime('%Y-%m-%d %H:%M:%S UTC')}** "
        f"`[{entry.entry_type}]` ({entry.author}): {entry.message}"
        for entry in incident.timeline
    ]
    timeline_md = "\n".join(timeline_lines) if timeline_lines else "- Sem eventos registrados."

    markdown = f"""# Postmortem SRE (Blameless): {incident.title}

- **ID do Incidente:** `{incident.id}`
- **Serviço Impactado:** `{svc.slug}` ({svc.display_name} — {svc.tier})
- **Squad Responsável:** {svc.owner_squad}
- **Severidade:** `{incident.severity}` | **Status Atual:** `{incident.status}`
- **Incident Commander:** {incident.commander}

---

## 1. Resumo Executivo
{incident.summary}

## 2. Métricas de Resposta e Impacto em SLO
| Indicador | Valor Registrado |
| :--- | :--- |
| **Abertura (UTC)** | {as_utc(incident.opened_at).strftime('%Y-%m-%d %H:%M:%S UTC')} |
| **MTTA (Time to Acknowledge)** | {mtta_label} |
| **MTTR (Time to Resolve)** | {mttr_label} |
| **SLO Alvo do Serviço** | {svc.slo_target_pct:.2f}% |
| **Disponibilidade 30d Atual** | {snap.availability_30d_pct:.4f}% |
| **Error Budget Restante** | {snap.error_budget_remaining_pct:.2f}% |
| **Burn Rate (Janela 1h)** | {snap.burn_rate_1h:.2f}x (`{snap.burn_health.value}`) |

## 3. Análise de Causa Raiz (RCA)
{root_cause_text}

## 4. Linha do Tempo Cronológica (UTC)
{timeline_md}

## 5. Plano de Ação Preventivo (Follow-ups)
- [ ] Revisar alertas de *Multi-Window Burn Rate* (14.4x / 6.0x) para `{svc.slug}`.
- [ ] Adicionar teste automatizado de regressão cobrindo o cenário identificado na causa raiz.
- [ ] Validar *runbook* de mitigação e *circuit breaker* com a squad **{svc.owner_squad}**.
"""
    return PostmortemResponse(
        incident_id=incident.id,
        title=incident.title,
        filename=f"postmortem-{incident.id}.md",
        markdown=markdown,
    )
