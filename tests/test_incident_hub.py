"""Unit and integration tests for Incident Command Hub (SLO math, state machine, UI & security)."""

from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.models.entities import BurnHealth, MonitoredService
from app.services.slo_engine import evaluate_service_slo

TEST_ALERT_TOKEN = "alert_token_secret_for_automated_pytest_2026"


@pytest.fixture()
def client(tmp_path: Path) -> Generator[TestClient, None, None]:
    db_file = tmp_path / "incident_hub_test.db"
    settings = Settings(
        app_name="Incident Command Hub Test",
        app_env="test",
        database_url=f"sqlite:///{db_file.as_posix()}",
        auto_seed_demo_data=True,
        alert_ingest_token=TEST_ALERT_TOKEN,
    )
    app = create_app(settings=settings)
    with TestClient(app) as test_client:
        yield test_client


def test_google_sre_burn_rate_and_error_budget_math() -> None:
    critical_service = MonitoredService(
        slug="payments-core",
        display_name="Payments Core",
        tier="Tier-0",
        owner_squad="Payments",
        slo_target_pct=99.90,
        total_requests_30d=1_000_000,
        failed_requests_30d=250,
        recent_requests_1h=10_000,
        recent_failures_1h=150,
        latency_p95_ms=950,
    )
    snap = evaluate_service_slo(critical_service)
    assert snap.availability_30d_pct == 99.975
    assert snap.error_budget_remaining_pct == 75.0
    assert snap.burn_rate_1h == 15.0
    assert snap.burn_health == BurnHealth.CRITICAL_BURN


def test_frontend_spa_and_strict_security_headers(client: TestClient) -> None:
    index_resp = client.get("/")
    assert index_resp.status_code == 200
    assert "Incident Command Hub" in index_resp.text
    assert "script-src 'self'" in index_resp.headers["Content-Security-Policy"]
    assert index_resp.headers["X-Content-Type-Options"] == "nosniff"
    assert index_resp.headers["X-Frame-Options"] == "DENY"

    js_resp = client.get("/static/app.js")
    assert js_resp.status_code == 200
    assert "ALLOWED_TRANSITIONS" in js_resp.text


def test_seeded_dashboard_overview_and_filtering(client: TestClient) -> None:
    overview = client.get("/api/v1/dashboard/overview").json()
    assert len(overview["services"]) == 5
    assert overview["active_incidents_count"] >= 2
    assert overview["mtta_avg_minutes"] > 0
    assert overview["mttr_avg_minutes"] > 0

    sev1_only = client.get("/api/v1/incidents?severity=SEV1").json()
    assert len(sev1_only) >= 2
    assert all(item["severity"] == "SEV1" for item in sev1_only)


def test_full_incident_lifecycle_state_machine_and_postmortem(client: TestClient) -> None:
    created_resp = client.post(
        "/api/v1/incidents",
        json={
            "service_slug": "ledger-settlement",
            "title": "Fila Kafka de conciliação com lag crítico",
            "summary": "Partições 4 e 5 paradas após rebalanceamento de consumer group.",
            "severity": "SEV1",
            "commander": "Ana Ribeiro (Principal SRE)",
        },
    )
    assert created_resp.status_code == 201
    inc_id = created_resp.json()["id"]
    assert created_resp.json()["status"] == "OPEN"

    invalid_jump = client.post(
        f"/api/v1/incidents/{inc_id}/transitions",
        json={
            "target_status": "RESOLVED",
            "actor": "Ana Ribeiro",
            "root_cause": "Tentativa inválida sem passar por ACK ou MITIGATED.",
        },
    )
    assert invalid_jump.status_code == 409
    assert invalid_jump.headers["content-type"].startswith("application/problem+json")

    ack_resp = client.post(
        f"/api/v1/incidents/{inc_id}/transitions",
        json={
            "target_status": "ACKNOWLEDGED",
            "actor": "Ana Ribeiro",
            "note": "Escalando consumers horizontais.",
        },
    )
    assert ack_resp.status_code == 200
    assert ack_resp.json()["status"] == "ACKNOWLEDGED"
    assert ack_resp.json()["mtta_minutes"] is not None

    note_resp = client.post(
        f"/api/v1/incidents/{inc_id}/notes",
        json={
            "author": "Pedro Lima",
            "message": "Identificado deadlock em batch de commit transacional.",
        },
    )
    assert note_resp.status_code == 201
    assert len(note_resp.json()["timeline"]) == 3

    missing_rca = client.post(
        f"/api/v1/incidents/{inc_id}/transitions",
        json={"target_status": "RESOLVED", "actor": "Ana Ribeiro"},
    )
    assert missing_rca.status_code == 400

    resolved_resp = client.post(
        f"/api/v1/incidents/{inc_id}/transitions",
        json={
            "target_status": "RESOLVED",
            "actor": "Ana Ribeiro",
            "note": "Lag zerado em todas as partições.",
            "root_cause": (
                "Timeout de lock pessimista ao processar lote acima de 5.000 mensagens "
                "sem particionamento por chave de conta."
            ),
        },
    )
    assert resolved_resp.status_code == 200
    resolved_body = resolved_resp.json()
    assert resolved_body["status"] == "RESOLVED"
    assert resolved_body["mttr_minutes"] is not None

    pm_resp = client.get(f"/api/v1/incidents/{inc_id}/postmortem")
    assert pm_resp.status_code == 200
    pm_md = pm_resp.json()["markdown"]
    assert "Postmortem SRE (Blameless)" in pm_md
    assert "Timeout de lock pessimista" in pm_md
    assert "Pedro Lima" in pm_md


def test_chaos_simulation_and_authenticated_alertmanager_webhook(client: TestClient) -> None:
    sim_resp = client.post(
        "/api/v1/simulate/spike",
        json={"service_slug": "identity-sso", "severity": "SEV1"},
    )
    assert sim_resp.status_code == 201
    assert "Burn" in sim_resp.json()["title"]

    unauth_alert = client.post(
        "/api/v1/alerts/ingest",
        json={
            "service_slug": "checkout-orchestrator",
            "alert_name": "CheckoutHigh5xxRate",
            "description": "Taxa de erro 5xx acima de 4% nos últimos 5 minutos.",
            "severity": "SEV2",
        },
    )
    assert unauth_alert.status_code == 401

    auth_alert = client.post(
        "/api/v1/alerts/ingest",
        headers={"X-Alert-Token": TEST_ALERT_TOKEN},
        json={
            "service_slug": "checkout-orchestrator",
            "alert_name": "CheckoutHigh5xxRate",
            "description": "Taxa de erro 5xx acima de 4% nos últimos 5 minutos.",
            "severity": "SEV2",
        },
    )
    assert auth_alert.status_code == 201
    assert auth_alert.json()["title"] == "[Alertmanager] CheckoutHigh5xxRate"


def test_placeholder_alert_token_is_always_rejected() -> None:
    placeholder_cfg = Settings(
        alert_ingest_token="CHANGE_ME_GENERATE_STRONG_ALERT_INGEST_TOKEN",
    )
    assert (
        placeholder_cfg.verify_alert_token("CHANGE_ME_GENERATE_STRONG_ALERT_INGEST_TOKEN")
        is False
    )
    assert placeholder_cfg.verify_alert_token("") is False


@pytest.mark.parametrize(
    ("failures_1h", "expected_health"),
    [
        (2, BurnHealth.HEALTHY),
        (25, BurnHealth.ELEVATED),
        (75, BurnHealth.FAST_BURN),
        (160, BurnHealth.CRITICAL_BURN),
    ],
)
def test_burn_rate_health_thresholds(
    failures_1h: int,
    expected_health: BurnHealth,
) -> None:
    svc = MonitoredService(
        slug="threshold-svc",
        display_name="Threshold Test",
        tier="Tier-1",
        owner_squad="SRE",
        slo_target_pct=99.90,
        total_requests_30d=1_000_000,
        failed_requests_30d=100,
        recent_requests_1h=10_000,
        recent_failures_1h=failures_1h,
        latency_p95_ms=120,
    )
    assert evaluate_service_slo(svc).burn_health == expected_health


def test_input_sanitization_and_rfc7807_not_found(client: TestClient) -> None:
    missing = client.get("/api/v1/incidents/inc_does_not_exist")
    assert missing.status_code == 404
    assert missing.headers["content-type"].startswith("application/problem+json")

    created = client.post(
        "/api/v1/incidents",
        json={
            "service_slug": "payments-authorizer",
            "title": "Falha\x00 de timeout\x07 na borda",
            "summary": "Caracteres de controle removidos com segurança na ingestão.",
            "severity": "SEV3",
            "commander": "SRE\x00Guard",
        },
    )
    assert created.status_code == 201
    assert "\x00" not in created.json()["title"]
    assert created.json()["commander"] == "SREGuard"
