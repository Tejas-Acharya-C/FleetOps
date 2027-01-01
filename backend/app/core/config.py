from functools import lru_cache
from pathlib import Path

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Resolve repository root .env so configuration works whether commands run
# from the repo root or from backend/.
ROOT_ENV_FILE = Path(__file__).resolve().parents[3] / ".env"

DEFAULT_DEV_JWT_SECRET = "dev-only-jwt-secret-key-at-least-32-bytes-long"
KNOWN_INSECURE_JWT_SECRETS = {
    DEFAULT_DEV_JWT_SECRET,
    "change-me-in-production-use-a-long-random-secret",
}
SUPPORTED_JWT_ALGORITHMS = {"HS256", "HS384", "HS512"}


class Settings(BaseSettings):
    """Centralized application settings loaded from environment variables."""

    app_name: str = "FleetOps"
    app_env: str = "development"
    database_url: str = (
        "postgresql+psycopg://fleetops:fleetops_dev_password@localhost:5432/fleetops"
    )
    test_database_url: str | None = None

    jwt_secret_key: str = DEFAULT_DEV_JWT_SECRET
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_minutes: int = 60

    bootstrap_org_name: str | None = None
    bootstrap_admin_email: str | None = None
    bootstrap_admin_password: str | None = None

    @model_validator(mode="after")
    def validate_security_configuration(self) -> "Settings":
        """Enforce supported JWT algorithms and reject insecure secrets outside dev/test."""
        if self.jwt_algorithm not in SUPPORTED_JWT_ALGORITHMS:
            raise ValueError(
                f"Unsupported JWT algorithm '{self.jwt_algorithm}'. "
                f"Allowed algorithms: {', '.join(sorted(SUPPORTED_JWT_ALGORITHMS))}."
            )

        env_name = self.app_env.strip().lower()
        secret = self.jwt_secret_key.strip()
        if env_name not in {"development", "dev", "test", "testing"}:
            if not secret or secret in KNOWN_INSECURE_JWT_SECRETS:
                raise ValueError(
                    "JWT_SECRET_KEY must be set to a strong non-default secret when APP_ENV is not development."
                )
            if len(secret) < 32:
                raise ValueError(
                    "JWT_SECRET_KEY must be at least 32 characters when APP_ENV is not development."
                )
        return self

    model_config = SettingsConfigDict(
        env_file=(str(ROOT_ENV_FILE), ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()
