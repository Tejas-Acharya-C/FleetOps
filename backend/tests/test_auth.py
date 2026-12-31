from datetime import timedelta

import jwt
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import create_access_token
from app.modules.auth.bootstrap import run_bootstrap
from app.modules.auth.models import Organization, User, UserRole
from tests.conftest import auth_headers, create_org_and_user


def test_login_success_and_email_normalization(
    client: TestClient, db_session: Session
) -> None:
    create_org_and_user(
        db_session,
        org_name="Acme Logistics",
        email="admin@acme.com",
        password="ValidPassword123!",
        role=UserRole.ADMIN,
    )

    response = client.post(
        "/api/v1/auth/login",
        json={"email": "  ADMIN@Acme.Com ", "password": "ValidPassword123!"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"
    assert isinstance(body["access_token"], str) and len(body["access_token"]) > 20

    me_resp = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {body['access_token']}"},
    )
    assert me_resp.status_code == 200
    assert me_resp.json()["email"] == "admin@acme.com"
    assert me_resp.json()["role"] == "ADMIN"
    assert "password_hash" not in me_resp.json()


def test_login_incorrect_password_returns_generic_401(
    client: TestClient, db_session: Session
) -> None:
    create_org_and_user(
        db_session,
        org_name="Acme Logistics",
        email="admin@acme.com",
        password="ValidPassword123!",
    )

    response = client.post(
        "/api/v1/auth/login",
        json={"email": "admin@acme.com", "password": "WrongPassword!"},
    )
    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid email or password."


def test_login_unknown_email_returns_same_generic_401(client: TestClient) -> None:
    response = client.post(
        "/api/v1/auth/login",
        json={"email": "missing@acme.com", "password": "SomePassword123!"},
    )
    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid email or password."


def test_login_inactive_user_rejected(
    client: TestClient, db_session: Session
) -> None:
    create_org_and_user(
        db_session,
        org_name="Acme Logistics",
        email="inactive@acme.com",
        password="ValidPassword123!",
        user_active=False,
    )

    response = client.post(
        "/api/v1/auth/login",
        json={"email": "inactive@acme.com", "password": "ValidPassword123!"},
    )
    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid email or password."


def test_login_inactive_organization_rejected(
    client: TestClient, db_session: Session
) -> None:
    create_org_and_user(
        db_session,
        org_name="Suspended Org",
        email="admin@suspended.com",
        password="ValidPassword123!",
        org_active=False,
    )

    response = client.post(
        "/api/v1/auth/login",
        json={"email": "admin@suspended.com", "password": "ValidPassword123!"},
    )
    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid email or password."


def test_missing_bearer_token_rejected(client: TestClient) -> None:
    response = client.get("/api/v1/users")
    assert response.status_code == 401


def test_malformed_jwt_rejected(client: TestClient) -> None:
    response = client.get(
        "/api/v1/users",
        headers={"Authorization": "Bearer not-a-valid-jwt"},
    )
    assert response.status_code == 401


def test_expired_jwt_rejected(client: TestClient, db_session: Session) -> None:
    _, user = create_org_and_user(
        db_session,
        org_name="Acme Logistics",
        email="admin@acme.com",
    )
    expired_token = create_access_token(
        subject=user.id,
        expires_delta=timedelta(minutes=-5),
    )

    response = client.get(
        "/api/v1/users",
        headers={"Authorization": f"Bearer {expired_token}"},
    )
    assert response.status_code == 401


def test_invalid_jwt_signature_rejected(
    client: TestClient, db_session: Session
) -> None:
    _, user = create_org_and_user(
        db_session,
        org_name="Acme Logistics",
        email="admin@acme.com",
    )
    settings = get_settings()
    forged_token = jwt.encode(
        {"sub": str(user.id), "iat": 1700000000, "exp": 9999999999},
        "wrong-signing-secret-key-that-is-invalid",
        algorithm=settings.jwt_algorithm,
    )

    response = client.get(
        "/api/v1/users",
        headers={"Authorization": f"Bearer {forged_token}"},
    )
    assert response.status_code == 401


def test_deactivated_user_cannot_continue_using_existing_token(
    client: TestClient, db_session: Session
) -> None:
    _, user = create_org_and_user(
        db_session,
        org_name="Acme Logistics",
        email="admin@acme.com",
        role=UserRole.ADMIN,
    )
    headers = auth_headers(user)
    assert client.get("/api/v1/users", headers=headers).status_code == 200

    user.is_active = False
    db_session.commit()

    response = client.get("/api/v1/users", headers=headers)
    assert response.status_code == 401


def test_bootstrap_creates_org_and_admin_once_and_is_idempotent(
    db_session: Session,
) -> None:
    created, msg = run_bootstrap(
        db_session,
        org_name="Initial Fleet Co",
        admin_email="  Boss@Fleet.Com ",
        admin_password="BootstrapPass123!",
    )
    assert created is True
    assert "Bootstrap succeeded" in msg
    assert "BootstrapPass123!" not in msg

    org = db_session.scalar(select(Organization).where(Organization.name == "Initial Fleet Co"))
    user = db_session.scalar(select(User).where(User.email == "boss@fleet.com"))
    assert org is not None
    assert user is not None
    assert user.role == UserRole.ADMIN
    assert user.password_hash != "BootstrapPass123!"

    created_again, msg_again = run_bootstrap(
        db_session,
        org_name="Initial Fleet Co",
        admin_email="boss@fleet.com",
        admin_password="DifferentPassword123!",
    )
    assert created_again is False
    assert "already completed" in msg_again
    assert len(db_session.scalars(select(Organization)).all()) == 1
    assert len(db_session.scalars(select(User)).all()) == 1


def test_bootstrap_missing_vars_and_duplicate_email_safety(
    db_session: Session,
) -> None:
    import pytest

    with pytest.raises(ValueError, match="BOOTSTRAP_ORG_NAME"):
        run_bootstrap(db_session, org_name="", admin_email="a@b.com", admin_password="Password123!")

    with pytest.raises(ValueError, match="BOOTSTRAP_ADMIN_EMAIL"):
        run_bootstrap(db_session, org_name="Org", admin_email=" ", admin_password="Password123!")

    with pytest.raises(ValueError, match="BOOTSTRAP_ADMIN_PASSWORD"):
        run_bootstrap(db_session, org_name="Org", admin_email="a@b.com", admin_password="short")

    # Seed existing user; attempting bootstrap with new org name + existing email must not create new org
    create_org_and_user(db_session, org_name="Existing Org", email="existing@fleet.com")
    created, msg = run_bootstrap(
        db_session,
        org_name="Brand New Org",
        admin_email="existing@fleet.com",
        admin_password="Password123!",
    )
    assert created is False
    assert "already completed" in msg
    assert db_session.scalar(select(Organization).where(Organization.name == "Brand New Org")) is None
