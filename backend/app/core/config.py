from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# Resolve repository root .env so configuration works whether commands run
# from the repo root or from backend/.
ROOT_ENV_FILE = Path(__file__).resolve().parents[3] / ".env"


class Settings(BaseSettings):
    """Centralized application settings loaded from environment variables."""

    app_name: str = "FleetOps"
    app_env: str = "development"
    database_url: str = (
        "postgresql+psycopg://fleetops:fleetops_dev_password@localhost:5432/fleetops"
    )
    test_database_url: str | None = None

    jwt_secret_key: str = "dev-only-jwt-secret-key-at-least-32-bytes-long"
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_minutes: int = 60

    bootstrap_org_name: str | None = None
    bootstrap_admin_email: str | None = None
    bootstrap_admin_password: str | None = None

    model_config = SettingsConfigDict(
        env_file=(str(ROOT_ENV_FILE), ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()
