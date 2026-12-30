"""Environment-driven configuration for Incident Command Hub."""

import hmac
from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed application settings loaded from `.env` or OS environment."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = "Incident Command Hub"
    app_env: Literal["development", "staging", "production", "test"] = "development"
    database_url: str = "sqlite:///./incident_hub.db"
    auto_seed_demo_data: bool = True
    alert_ingest_token: str = ""
    cors_allowed_origins: str = "http://127.0.0.1:8080,http://localhost:8080"

    def parsed_cors_origins(self) -> list[str]:
        return [o.strip() for o in self.cors_allowed_origins.split(",") if o.strip()]

    def verify_alert_token(self, candidate: str | None) -> bool:
        """Constant-time verification of external Alertmanager ingestion token."""
        configured = self.alert_ingest_token.strip()
        if (
            len(configured) < 16
            or configured.upper().startswith("CHANGE_ME")
            or not candidate
        ):
            return False
        return hmac.compare_digest(configured.encode("utf-8"), candidate.strip().encode("utf-8"))


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
