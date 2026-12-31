from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.core.database import get_db
from app.main import create_app


class HealthySessionDouble:
    """Controlled test double that records executed SQL statements."""

    def __init__(self) -> None:
        self.executed_queries: list[str] = []

    def execute(self, statement: object) -> int:
        self.executed_queries.append(str(statement))
        return 1


class FailingSessionDouble:
    """Controlled test double that simulates a PostgreSQL connection failure."""

    def execute(self, statement: object) -> None:
        raise OperationalError(
            statement=str(statement),
            params={},
            orig=Exception("postgresql+psycopg://secret_user:secret_pass@db:5432/fleetops"),
        )


def test_app_can_be_instantiated_without_running_database() -> None:
    app = create_app()
    assert app.title == "FleetOps"
    routes = {getattr(route, "path", None) for route in app.routes}
    assert "/health" in routes
    assert "/openapi.json" in routes


def test_health_returns_200_and_executes_select_1() -> None:
    app = create_app()
    fake_db = HealthySessionDouble()
    app.dependency_overrides[get_db] = lambda: fake_db

    with TestClient(app) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "healthy", "database": "connected"}
    assert fake_db.executed_queries == ["SELECT 1"]


def test_health_returns_503_with_safe_error_when_database_unavailable() -> None:
    app = create_app()
    app.dependency_overrides[get_db] = lambda: FailingSessionDouble()

    with TestClient(app) as client:
        response = client.get("/health")

    assert response.status_code == 503
    body = response.json()
    assert body == {"status": "unhealthy", "database": "unavailable"}
    assert "secret_pass" not in response.text
    assert "postgresql" not in response.text
