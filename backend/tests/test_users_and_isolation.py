from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.auth.models import User, UserRole
from tests.conftest import auth_headers, create_org_and_user


def test_admin_can_create_list_and_deactivate_user(
    client: TestClient, db_session: Session
) -> None:
    org, admin = create_org_and_user(
        db_session,
        org_name="Org Alpha",
        email="admin@alpha.com",
        role=UserRole.ADMIN,
    )
    headers = auth_headers(admin)

    create_resp = client.post(
        "/api/v1/users",
        headers=headers,
        json={
            "full_name": "Dana Dispatcher",
            "email": "  Dana@Alpha.Com ",
            "password": "DispatcherPass123!",
            "role": "DISPATCHER",
        },
    )
    assert create_resp.status_code == 201
    created = create_resp.json()
    assert created["email"] == "dana@alpha.com"
    assert created["organization_id"] == str(org.id)
    assert created["role"] == "DISPATCHER"
    assert created["is_active"] is True
    assert "password_hash" not in created
    assert "password" not in created

    stored = db_session.scalar(select(User).where(User.email == "dana@alpha.com"))
    assert stored is not None
    assert stored.password_hash != "DispatcherPass123!"
    assert stored.password_hash.startswith("$argon2")

    list_resp = client.get("/api/v1/users", headers=headers)
    assert list_resp.status_code == 200
    listed = list_resp.json()
    assert len(listed) == 2
    for item in listed:
        assert "password_hash" not in item

    deact_resp = client.patch(
        f"/api/v1/users/{created['id']}/deactivate",
        headers=headers,
    )
    assert deact_resp.status_code == 200
    assert deact_resp.json()["is_active"] is False

    db_session.expire_all()
    still_exists = db_session.scalar(select(User).where(User.id == stored.id))
    assert still_exists is not None
    assert still_exists.is_active is False


def test_admin_cannot_deactivate_self(
    client: TestClient, db_session: Session
) -> None:
    _, admin = create_org_and_user(
        db_session,
        org_name="Org Alpha",
        email="admin@alpha.com",
        role=UserRole.ADMIN,
    )

    resp = client.patch(
        f"/api/v1/users/{admin.id}/deactivate",
        headers=auth_headers(admin),
    )
    assert resp.status_code == 400


def test_dispatcher_and_driver_cannot_manage_users(
    client: TestClient, db_session: Session
) -> None:
    org, admin = create_org_and_user(
        db_session,
        org_name="Org Alpha",
        email="admin@alpha.com",
        role=UserRole.ADMIN,
    )
    dispatcher = User(
        organization_id=org.id,
        full_name="Disp",
        email="disp@alpha.com",
        password_hash=admin.password_hash,
        role=UserRole.DISPATCHER,
        is_active=True,
    )
    driver = User(
        organization_id=org.id,
        full_name="Driver",
        email="driver@alpha.com",
        password_hash=admin.password_hash,
        role=UserRole.DRIVER,
        is_active=True,
    )
    db_session.add_all([dispatcher, driver])
    db_session.commit()

    for non_admin in (dispatcher, driver):
        headers = auth_headers(non_admin)
        assert client.get("/api/v1/users", headers=headers).status_code == 403
        assert (
            client.post(
                "/api/v1/users",
                headers=headers,
                json={
                    "full_name": "Another",
                    "email": "another@alpha.com",
                    "password": "Password123!",
                    "role": "DRIVER",
                },
            ).status_code
            == 403
        )
        assert (
            client.patch(
                f"/api/v1/users/{admin.id}/deactivate",
                headers=headers,
            ).status_code
            == 403
        )


def test_duplicate_email_is_rejected(
    client: TestClient, db_session: Session
) -> None:
    _, admin = create_org_and_user(
        db_session,
        org_name="Org Alpha",
        email="admin@alpha.com",
        role=UserRole.ADMIN,
    )

    resp = client.post(
        "/api/v1/users",
        headers=auth_headers(admin),
        json={
            "full_name": "Dup User",
            "email": "ADMIN@ALPHA.COM",
            "password": "Password123!",
            "role": "DRIVER",
        },
    )
    assert resp.status_code == 409


def test_tenant_isolation_across_two_organizations(
    client: TestClient, db_session: Session
) -> None:
    org_a, admin_a = create_org_and_user(
        db_session,
        org_name="Org Alpha",
        email="admin@alpha.com",
        role=UserRole.ADMIN,
    )
    org_b, admin_b = create_org_and_user(
        db_session,
        org_name="Org Beta",
        email="admin@beta.com",
        role=UserRole.ADMIN,
    )
    headers_a = auth_headers(admin_a)

    # 1. Org A ADMIN only sees Org A users
    list_a = client.get("/api/v1/users", headers=headers_a)
    assert list_a.status_code == 200
    ids_a = {u["id"] for u in list_a.json()}
    assert ids_a == {str(admin_a.id)}

    # 2. Org A cannot retrieve Org B's user by UUID (returns 404)
    get_b = client.get(f"/api/v1/users/{admin_b.id}", headers=headers_a)
    assert get_b.status_code == 404

    # 3. Org A cannot deactivate Org B's user (returns 404, Org B user unchanged)
    deact_b = client.patch(
        f"/api/v1/users/{admin_b.id}/deactivate",
        headers=headers_a,
    )
    assert deact_b.status_code == 404
    db_session.expire_all()
    refreshed_b = db_session.scalar(select(User).where(User.id == admin_b.id))
    assert refreshed_b is not None and refreshed_b.is_active is True

    # 4. Forged organization_id in payload cannot override server-derived tenant context
    forged_create = client.post(
        "/api/v1/users",
        headers=headers_a,
        json={
            "full_name": "Scoped Driver",
            "email": "driver@alpha.com",
            "password": "Password123!",
            "role": "DRIVER",
            "organization_id": str(org_b.id),
        },
    )
    assert forged_create.status_code == 201
    assert forged_create.json()["organization_id"] == str(org_a.id)


def test_role_escalation_via_request_body_or_params_is_blocked(
    client: TestClient, db_session: Session
) -> None:
    _, dispatcher = create_org_and_user(
        db_session,
        org_name="Org Alpha",
        email="disp@alpha.com",
        role=UserRole.DISPATCHER,
    )
    resp = client.post(
        "/api/v1/users?role=ADMIN",
        headers=auth_headers(dispatcher),
        json={
            "full_name": "Escalated",
            "email": "esc@alpha.com",
            "password": "Password123!",
            "role": "ADMIN",
        },
    )
    assert resp.status_code == 403


def test_inactive_organization_cannot_access_authenticated_endpoints(
    client: TestClient, db_session: Session
) -> None:
    org, admin = create_org_and_user(
        db_session,
        org_name="Org Alpha",
        email="admin@alpha.com",
        role=UserRole.ADMIN,
    )
    headers = auth_headers(admin)
    assert client.get("/api/v1/users", headers=headers).status_code == 200

    org.is_active = False
    db_session.commit()

    assert client.get("/api/v1/users", headers=headers).status_code == 401
