"""Idempotent demo dataset seeder for immediate interactive portfolio exploration."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.entities import (
    Incident,
    IncidentState,
    IncidentTimelineEntry,
    MonitoredService,
    SeverityLevel,
    TimelineEntryType,
)


def seed_demo_data_if_empty(db: Session) -> None:
    """Populate realistic services and SRE incidents when the database is empty."""
    existing_count = db.scalar(select(func.count(MonitoredService.id))) or 0
    if existing_count > 0:
        return

    now = datetime.now(UTC)

    payments = MonitoredService(
        slug="payments-authorizer",
        display_name="Payments Authorizer Core",
        tier="Tier-0",
        owner_squad="Core Payments",
        slo_target_pct=99.95,
        total_requests_30d=4_800_000,
        failed_requests_30d=1_520,
        recent_requests_1h=12_000,
        recent_failures_1h=105,
        latency_p95_ms=1180,
        updated_at=now,
    )
    checkout = MonitoredService(
        slug="checkout-orchestrator",
        display_name="Checkout Orchestrator API",
        tier="Tier-0",
        owner_squad="Checkout Experience",
        slo_target_pct=99.90,
        total_requests_30d=3_200_000,
        failed_requests_30d=1_850,
        recent_requests_1h=9_500,
        recent_failures_1h=64,
        latency_p95_ms=540,
        updated_at=now,
    )
    identity = MonitoredService(
        slug="identity-sso",
        display_name="Identity & OAuth2 Gateway",
        tier="Tier-0",
        owner_squad="IAM & Security",
        slo_target_pct=99.95,
        total_requests_30d=6_100_000,
        failed_requests_30d=780,
        recent_requests_1h=15_000,
        recent_failures_1h=4,
        latency_p95_ms=88,
        updated_at=now,
    )
    ledger = MonitoredService(
        slug="ledger-settlement",
        display_name="Ledger Settlement Worker",
        tier="Tier-1",
        owner_squad="FinOps Platform",
        slo_target_pct=99.90,
        total_requests_30d=1_450_000,
        failed_requests_30d=420,
        recent_requests_1h=3_800,
        recent_failures_1h=2,
        latency_p95_ms=195,
        updated_at=now,
    )
    notify = MonitoredService(
        slug="notification-bus",
        display_name="Realtime Notification Bus",
        tier="Tier-2",
        owner_squad="Engagement",
        slo_target_pct=99.50,
        total_requests_30d=8_900_000,
        failed_requests_30d=12_400,
        recent_requests_1h=20_000,
        recent_failures_1h=35,
        latency_p95_ms=142,
        updated_at=now,
    )

    db.add_all([payments, checkout, identity, ledger, notify])
    db.flush()

    t_inc1 = now - timedelta(minutes=26)
    inc1 = Incident(
        service_id=payments.id,
        title="Timeout elevado no pool de conexões com adquirente primária",
        summary=(
            "Aumento súbito de erros HTTP 504 nas autorizações de cartão de crédito; "
            "burn rate de 1h ultrapassou 17x o orçamento mensal."
        ),
        severity=SeverityLevel.SEV1.value,
        status=IncidentState.ACKNOWLEDGED.value,
        commander="Marina Costa (Staff SRE)",
        opened_at=t_inc1,
        acknowledged_at=t_inc1 + timedelta(minutes=4),
    )

    t_inc2 = now - timedelta(minutes=68)
    inc2 = Incident(
        service_id=checkout.id,
        title="Latência P95 degradada no cálculo de frete síncrono",
        summary=(
            "Cache Redis regional sofreu eviction em massa após deploy de catálogo, "
            "elevando latência de checkout para > 500ms."
        ),
        severity=SeverityLevel.SEV2.value,
        status=IncidentState.MITIGATED.value,
        commander="Lucas Andrade (Tech Lead)",
        opened_at=t_inc2,
        acknowledged_at=t_inc2 + timedelta(minutes=7),
        mitigated_at=t_inc2 + timedelta(minutes=29),
    )

    t_inc3 = now - timedelta(hours=18)
    inc3 = Incident(
        service_id=identity.id,
        title="Falha na rotação automática de chaves JWKS no cluster OAuth2",
        summary="Validação de tokens de refresh rejeitou 3.2% das sessões móveis por 34 minutos.",
        severity=SeverityLevel.SEV1.value,
        status=IncidentState.RESOLVED.value,
        commander="Rafael Mendes (Security SRE)",
        root_cause=(
            "Race condition no job de propagação do novo par de chaves RSA entre pods regionais "
            "quando o cache TTL do JWKS expirou antes do reload do ConfigMap."
        ),
        opened_at=t_inc3,
        acknowledged_at=t_inc3 + timedelta(minutes=3),
        mitigated_at=t_inc3 + timedelta(minutes=19),
        resolved_at=t_inc3 + timedelta(minutes=34),
    )

    db.add_all([inc1, inc2, inc3])
    db.flush()

    db.add_all(
        [
            IncidentTimelineEntry(
                incident_id=inc1.id,
                entry_type=TimelineEntryType.ALERT_TRIGGER.value,
                author="SLO Burn AlertEngine",
                message="Multi-window burn rate > 14.4x detectado em payments-authorizer.",
                created_at=t_inc1,
            ),
            IncidentTimelineEntry(
                incident_id=inc1.id,
                entry_type=TimelineEntryType.STATE_CHANGE.value,
                author="Marina Costa (Staff SRE)",
                message=(
                    "Estado alterado: OPEN -> ACKNOWLEDGED — "
                    "Acionando failover para rota secundária."
                ),
                created_at=t_inc1 + timedelta(minutes=4),
            ),
            IncidentTimelineEntry(
                incident_id=inc2.id,
                entry_type=TimelineEntryType.STATE_CHANGE.value,
                author="Lucas Andrade (Tech Lead)",
                message="Incidente aberto (SEV2): saturação de fallback na API de frete.",
                created_at=t_inc2,
            ),
            IncidentTimelineEntry(
                incident_id=inc2.id,
                entry_type=TimelineEntryType.STATE_CHANGE.value,
                author="Lucas Andrade (Tech Lead)",
                message=(
                    "Estado alterado: ACKNOWLEDGED -> MITIGATED — "
                    "Warmup do cluster Redis concluído."
                ),
                created_at=t_inc2 + timedelta(minutes=29),
            ),
            IncidentTimelineEntry(
                incident_id=inc3.id,
                entry_type=TimelineEntryType.ALERT_TRIGGER.value,
                author="Prometheus / Alertmanager",
                message="Pico de HTTP 401 em /oauth2/token acima do SLO 99.95%.",
                created_at=t_inc3,
            ),
            IncidentTimelineEntry(
                incident_id=inc3.id,
                entry_type=TimelineEntryType.NOTE.value,
                author="Rafael Mendes (Security SRE)",
                message=(
                    "Aplicado grace-period duplo de chaves JWKS "
                    "(kid anterior + kid novo por 2h)."
                ),
                created_at=t_inc3 + timedelta(minutes=19),
            ),
            IncidentTimelineEntry(
                incident_id=inc3.id,
                entry_type=TimelineEntryType.STATE_CHANGE.value,
                author="Rafael Mendes (Security SRE)",
                message=(
                    "Estado alterado: MITIGATED -> RESOLVED — "
                    "Taxa de erro normalizada em 0.01%."
                ),
                created_at=t_inc3 + timedelta(minutes=34),
            ),
        ]
    )
    db.commit()
