"""Google SRE SLO Error Budget and Multi-Window Burn Rate calculations."""

from dataclasses import dataclass

from app.models.entities import BurnHealth, MonitoredService


@dataclass(frozen=True)
class SLOSnapshot:
    availability_30d_pct: float
    error_budget_remaining_pct: float
    burn_rate_1h: float
    burn_health: BurnHealth


def evaluate_service_slo(service: MonitoredService) -> SLOSnapshot:
    """Compute 30-day availability, remaining Error Budget (%), and 1h Burn Rate."""
    total_30d = max(1, service.total_requests_30d)
    failed_30d = max(0, min(service.failed_requests_30d, total_30d))

    availability = ((total_30d - failed_30d) / total_30d) * 100.0
    allowed_error_ratio = max(1e-6, 1.0 - (service.slo_target_pct / 100.0))
    allowed_failed_requests = max(1.0, total_30d * allowed_error_ratio)

    consumed_ratio = failed_30d / allowed_failed_requests
    budget_remaining = max(0.0, (1.0 - consumed_ratio) * 100.0)

    recent_total = max(1, service.recent_requests_1h)
    recent_failed = max(0, min(service.recent_failures_1h, recent_total))
    recent_error_ratio = recent_failed / recent_total
    burn_rate_1h = recent_error_ratio / allowed_error_ratio

    if burn_rate_1h >= 14.4:
        health = BurnHealth.CRITICAL_BURN
    elif burn_rate_1h >= 6.0:
        health = BurnHealth.FAST_BURN
    elif burn_rate_1h > 1.0:
        health = BurnHealth.ELEVATED
    else:
        health = BurnHealth.HEALTHY

    return SLOSnapshot(
        availability_30d_pct=round(availability, 4),
        error_budget_remaining_pct=round(budget_remaining, 2),
        burn_rate_1h=round(burn_rate_1h, 2),
        burn_health=health,
    )
