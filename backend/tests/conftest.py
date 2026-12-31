from collections.abc import Generator
from urllib.parse import urlparse, urlunparse

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import create_access_token, hash_password
from app.main import create_app
from app.modules.auth.models import Organization, User, UserRole


def _resolve_test_database_url() -> str:
    settings = get_settings()
    if settings.test_database_url:
        test_url = settings.test_database_url
    else:
        parsed = urlparse(settings.database_url)
        db_name = parsed.path.lstrip("/")
        test_url = urlunparse(parsed._replace(path=f"/{db_name}_test"))

    if test_url == settings.database_url:
        raise RuntimeError(
            "TEST_DATABASE_URL must point to a dedicated test database, "
            "not the development database."
        )
    return test_url


def _ensure_test_database_exists(test_url: str) -> None:
    parsed = urlparse(test_url)
    target_db = parsed.path.lstrip("/")
    admin_url = urlunparse(parsed._replace(path="/postgres")).replace(
        "postgresql+psycopg://", "postgresql://"
    )
    with psycopg.connect(admin_url, autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (target_db,))
            if cur.fetchone() is None:
                cur.execute(f'CREATE DATABASE "{target_db}"')


TEST_DATABASE_URL = _resolve_test_database_url()


@pytest.fixture(scope="session")
def test_engine():
    _ensure_test_database_exists(TEST_DATABASE_URL)

    alembic_cfg = Config("alembic.ini")
    alembic_cfg.set_main_option("sqlalchemy.url", TEST_DATABASE_URL)
    command.upgrade(alembic_cfg, "head")

    engine = create_engine(TEST_DATABASE_URL, pool_pre_ping=True)
    yield engine
    engine.dispose()


@pytest.fixture()
def db_session(test_engine) -> Generator[Session, None, None]:
    TestingSessionLocal = sessionmaker(
        bind=test_engine,
        autocommit=False,
        autoflush=False,
        class_=Session,
    )
    session = TestingSessionLocal()
    session.execute(
        text(
            "TRUNCATE TABLE audit_logs, exceptions, shipment_events, assignments, shipments, "
            "drivers, vehicles, customers, users, organizations "
            "RESTART IDENTITY CASCADE"
        )
    )
    session.commit()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture()
def client(db_session: Session) -> Generator[TestClient, None, None]:
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db_session
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def create_org_and_user(
    db: Session,
    *,
    org_name: str,
    email: str,
    password: str = "StrongPass123!",
    role: UserRole = UserRole.ADMIN,
    full_name: str = "Test User",
    org_active: bool = True,
    user_active: bool = True,
) -> tuple[Organization, User]:
    """Helper to seed an organization and user in the test database."""
    org = Organization(name=org_name, is_active=org_active)
    db.add(org)
    db.flush()
    user = User(
        organization_id=org.id,
        full_name=full_name,
        email=email.strip().lower(),
        password_hash=hash_password(password),
        role=role,
        is_active=user_active,
    )
    db.add(user)
    db.commit()
    db.refresh(org)
    db.refresh(user)
    return org, user


def auth_headers(user: User) -> dict[str, str]:
    """Build Authorization header for an existing user."""
    token = create_access_token(subject=user.id)
    return {"Authorization": f"Bearer {token}"}
