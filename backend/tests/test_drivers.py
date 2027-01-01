from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.auth.models import User, UserRole
from app.modules.fleet.models import Driver, DriverEmploymentStatus
from tests.conftest import auth_headers, create_org_and_user


def test_admin_and_dispatcher_can_create_list_get_and_update_driver(
    client: TestClient, db_session: Session
) -> None:
    org, admin = create_org_and_user(
        db_session, org_name="Org Alpha", email="admin@alpha.com", role=UserRole.ADMIN
    )
    dispatcher = User(
        organization_id=org.id,
        full_name="Disp",
        email="disp@alpha.com",
        password_hash=admin.password_hash,
        role=UserRole.DISPATCHER,
        is_active=True,
    )
    db_session.add(dispatcher)
    db_session.commit()

    # ADMIN creates driver without linked user
    resp1 = client.post(
        "/api/v1/drivers",
        headers=auth_headers(admin),
        json={
            "full_name": "Alex Driver",
            "phone": "555-0100",
            "license_number": "  dl-12345 ",
            "license_expiry_date": "2028-12-31",
        },
    )
    assert resp1.status_code == 201
    d1 = resp1.json()
    assert d1["license_number"] == "DL-12345"
    assert d1["user_id"] is None
    assert d1["employment_status"] == "ACTIVE"
    assert d1["organization_id"] == str(org.id)

    # DISPATCHER cannot create a driver with a linked user (ADMIN-only)
    driver_user = User(
        organization_id=org.id,
        full_name="Sam User",
        email="sam@alpha.com",
        password_hash=admin.password_hash,
        role=UserRole.DRIVER,
        is_active=True,
    )
    db_session.add(driver_user)
    db_session.commit()

    resp_disp_link = client.post(
        "/api/v1/drivers",
        headers=auth_headers(dispatcher),
        json={
            "full_name": "Sam Driver",
            "license_number": "DL-99999",
            "user_id": str(driver_user.id),
        },
    )
    assert resp_disp_link.status_code == 403

    # ADMIN creates driver with linked user in same org
    resp2 = client.post(
        "/api/v1/drivers",
        headers=auth_headers(admin),
        json={
            "full_name": "Sam Driver",
            "license_number": "DL-99999",
            "user_id": str(driver_user.id),
        },
    )
    assert resp2.status_code == 201
    assert resp2.json()["user_id"] == str(driver_user.id)

    # DISPATCHER cannot change user_id via PATCH
    resp_disp_patch_link = client.patch(
        f"/api/v1/drivers/{d1['id']}",
        headers=auth_headers(dispatcher),
        json={"user_id": str(driver_user.id)},
    )
    assert resp_disp_patch_link.status_code == 403

    # List & filter
    list_resp = client.get("/api/v1/drivers?skip=0&limit=10", headers=auth_headers(admin))
    assert list_resp.status_code == 200
    assert len(list_resp.json()) == 2

    # Get
    get_resp = client.get(f"/api/v1/drivers/{d1['id']}", headers=auth_headers(dispatcher))
    assert get_resp.status_code == 200

    # DISPATCHER updates driver details & explicit employment status
    patch_resp = client.patch(
        f"/api/v1/drivers/{d1['id']}",
        headers=auth_headers(dispatcher),
        json={"phone": "555-9999", "employment_status": "ON_LEAVE"},
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["phone"] == "555-9999"
    assert patch_resp.json()["employment_status"] == "ON_LEAVE"

    # Invalid employment status rejected
    bad_status = client.patch(
        f"/api/v1/drivers/{d1['id']}",
        headers=auth_headers(dispatcher),
        json={"employment_status": "AVAILABLE"},
    )
    assert bad_status.status_code == 422


def test_driver_role_cannot_manage_drivers(
    client: TestClient, db_session: Session
) -> None:
    _, driver_user = create_org_and_user(
        db_session, org_name="Org Alpha", email="drv@alpha.com", role=UserRole.DRIVER
    )
    headers = auth_headers(driver_user)
    assert client.get("/api/v1/drivers", headers=headers).status_code == 403
    assert (
        client.post(
            "/api/v1/drivers",
            headers=headers,
            json={"full_name": "X", "license_number": "DL-1"},
        ).status_code
        == 403
    )


def test_duplicate_license_per_org_and_allowed_across_orgs(
    client: TestClient, db_session: Session
) -> None:
    _, admin_a = create_org_and_user(
        db_session, org_name="Org Alpha", email="admin@alpha.com", role=UserRole.ADMIN
    )
    _, admin_b = create_org_and_user(
        db_session, org_name="Org Beta", email="admin@beta.com", role=UserRole.ADMIN
    )

    assert (
        client.post(
            "/api/v1/drivers",
            headers=auth_headers(admin_a),
            json={"full_name": "D1", "license_number": "DL-555"},
        ).status_code
        == 201
    )
    # Same org duplicate -> 409
    assert (
        client.post(
            "/api/v1/drivers",
            headers=auth_headers(admin_a),
            json={"full_name": "D2", "license_number": "dl-555"},
        ).status_code
        == 409
    )
    # Different org same license -> 201
    assert (
        client.post(
            "/api/v1/drivers",
            headers=auth_headers(admin_b),
            json={"full_name": "D3", "license_number": "DL-555"},
        ).status_code
        == 201
    )


def test_driver_cross_org_isolation_and_user_link_protection(
    client: TestClient, db_session: Session
) -> None:
    org_a, admin_a = create_org_and_user(
        db_session, org_name="Org Alpha", email="admin@alpha.com", role=UserRole.ADMIN
    )
    _, admin_b = create_org_and_user(
        db_session, org_name="Org Beta", email="admin@beta.com", role=UserRole.ADMIN
    )

    # Linking user from Org B into Org A's driver is rejected (404)
    cross_link = client.post(
        "/api/v1/drivers",
        headers=auth_headers(admin_a),
        json={
            "full_name": "Bad Link",
            "license_number": "DL-777",
            "user_id": str(admin_b.id),
        },
    )
    assert cross_link.status_code == 404

    # Create driver in Org B (forged organization_id in payload is ignored)
    b_resp = client.post(
        "/api/v1/drivers",
        headers=auth_headers(admin_b),
        json={
            "full_name": "Beta Driver",
            "license_number": "DL-BETA",
            "organization_id": str(org_a.id),
        },
    )
    assert b_resp.status_code == 201
    b_id = b_resp.json()["id"]
    assert b_resp.json()["organization_id"] != str(org_a.id)

    # Cross-org lookup, update, and deactivate return 404
    assert client.get(f"/api/v1/drivers/{b_id}", headers=auth_headers(admin_a)).status_code == 404
    assert (
        client.patch(
            f"/api/v1/drivers/{b_id}",
            headers=auth_headers(admin_a),
            json={"full_name": "Hijacked"},
        ).status_code
        == 404
    )
    assert (
        client.delete(f"/api/v1/drivers/{b_id}", headers=auth_headers(admin_a)).status_code
        == 404
    )


def test_driver_soft_deactivation_preserves_record_and_linked_user(
    client: TestClient, db_session: Session
) -> None:
    org, admin = create_org_and_user(
        db_session, org_name="Org Alpha", email="admin@alpha.com", role=UserRole.ADMIN
    )
    linked_user = User(
        organization_id=org.id,
        full_name="Linked",
        email="linked@alpha.com",
        password_hash=admin.password_hash,
        role=UserRole.DRIVER,
        is_active=True,
    )
    db_session.add(linked_user)
    db_session.commit()

    create_resp = client.post(
        "/api/v1/drivers",
        headers=auth_headers(admin),
        json={
            "full_name": "Linked Driver",
            "license_number": "DL-LINK",
            "user_id": str(linked_user.id),
        },
    )
    driver_id = create_resp.json()["id"]

    del_resp = client.delete(f"/api/v1/drivers/{driver_id}", headers=auth_headers(admin))
    assert del_resp.status_code == 200
    assert del_resp.json()["employment_status"] == "INACTIVE"

    db_session.expire_all()
    driver_row = db_session.scalar(select(Driver).where(Driver.id == driver_id))
    user_row = db_session.scalar(select(User).where(User.id == linked_user.id))
    assert driver_row is not None
    assert driver_row.employment_status == DriverEmploymentStatus.INACTIVE
    assert user_row is not None and user_row.is_active is True

    # Terminated driver is not silently reactivated by unrelated update
    client.patch(
        f"/api/v1/drivers/{driver_id}",
        headers=auth_headers(admin),
        json={"employment_status": "TERMINATED"},
    )
    unrelated_patch = client.patch(
        f"/api/v1/drivers/{driver_id}",
        headers=auth_headers(admin),
        json={"phone": "555-0000"},
    )
    assert unrelated_patch.status_code == 200
    assert unrelated_patch.json()["employment_status"] == "TERMINATED"


def test_terminated_driver_transition_guards_and_linkable_users_endpoint(
    client: TestClient, db_session: Session
) -> None:
    org, admin = create_org_and_user(
        db_session, org_name="Term Org", email="admin@term.com", role=UserRole.ADMIN
    )
    disp = User(
        organization_id=org.id,
        full_name="Disp",
        email="disp@term.com",
        password_hash=admin.password_hash,
        role=UserRole.DISPATCHER,
        is_active=True,
    )
    drv_unlinked = User(
        organization_id=org.id,
        full_name="Unlinked Driver",
        email="unlinked@term.com",
        password_hash=admin.password_hash,
        role=UserRole.DRIVER,
        is_active=True,
    )
    db_session.add_all([disp, drv_unlinked])
    db_session.commit()

    d_term = client.post(
        "/api/v1/drivers",
        headers=auth_headers(admin),
        json={"full_name": "Term Driver", "license_number": "DL-TERM-1", "employment_status": "TERMINATED"},
    ).json()

    # Whitespace-only full_name rejected
    assert (
        client.post(
            "/api/v1/drivers",
            headers=auth_headers(admin),
            json={"full_name": "   ", "license_number": "DL-WS-1"},
        ).status_code
        == 422
    )

    # Terminated driver cannot transition to ACTIVE, INACTIVE, or ON_LEAVE
    for target_status in ("ACTIVE", "INACTIVE", "ON_LEAVE"):
        resp = client.patch(
            f"/api/v1/drivers/{d_term['id']}",
            headers=auth_headers(admin),
            json={"employment_status": target_status},
        )
        assert resp.status_code == 409

    # Harmless non-status edit on terminated driver succeeds
    ok_edit = client.patch(
        f"/api/v1/drivers/{d_term['id']}",
        headers=auth_headers(disp),
        json={"phone": "555-8888"},
    )
    assert ok_edit.status_code == 200
    assert ok_edit.json()["employment_status"] == "TERMINATED"

    # Linkable-users endpoint: ADMIN-only, returns unlinked active DRIVERs
    assert client.get("/api/v1/drivers/linkable-users", headers=auth_headers(disp)).status_code == 403
    linkable = client.get("/api/v1/drivers/linkable-users", headers=auth_headers(admin))
    assert linkable.status_code == 200
    assert [u["id"] for u in linkable.json()] == [str(drv_unlinked.id)]
