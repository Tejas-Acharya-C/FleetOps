from datetime import UTC, datetime

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.auth.models import User, UserRole
from app.modules.fleet.models import Vehicle, VehicleOperationalStatus
from tests.conftest import auth_headers, create_org_and_user


def test_admin_and_dispatcher_vehicle_crud(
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

    resp = client.post(
        "/api/v1/vehicles",
        headers=auth_headers(admin),
        json={
            "registration_number": "  ka-01-ab-1234 ",
            "make": "Tata",
            "model": "Ace",
            "year": 2024,
            "capacity_kg": "1500.50",
        },
    )
    assert resp.status_code == 201
    v = resp.json()
    assert v["registration_number"] == "KA-01-AB-1234"
    assert v["operational_status"] == "ACTIVE"
    assert v["capacity_kg"] == "1500.50"

    list_resp = client.get("/api/v1/vehicles?operational_status=ACTIVE", headers=auth_headers(dispatcher))
    assert list_resp.status_code == 200
    assert len(list_resp.json()) == 1

    get_resp = client.get(f"/api/v1/vehicles/{v['id']}", headers=auth_headers(dispatcher))
    assert get_resp.status_code == 200

    patch_resp = client.patch(
        f"/api/v1/vehicles/{v['id']}",
        headers=auth_headers(dispatcher),
        json={"operational_status": "MAINTENANCE"},
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["operational_status"] == "MAINTENANCE"

    del_resp = client.delete(f"/api/v1/vehicles/{v['id']}", headers=auth_headers(admin))
    assert del_resp.status_code == 200
    assert del_resp.json()["operational_status"] == "OUT_OF_SERVICE"

    db_session.expire_all()
    row = db_session.scalar(select(Vehicle).where(Vehicle.id == v["id"]))
    assert row is not None and row.operational_status == VehicleOperationalStatus.OUT_OF_SERVICE


def test_driver_cannot_manage_vehicles(
    client: TestClient, db_session: Session
) -> None:
    _, driver_user = create_org_and_user(
        db_session, org_name="Org Alpha", email="drv@alpha.com", role=UserRole.DRIVER
    )
    headers = auth_headers(driver_user)
    assert client.get("/api/v1/vehicles", headers=headers).status_code == 403
    assert (
        client.post(
            "/api/v1/vehicles",
            headers=headers,
            json={"registration_number": "TRUCK-1"},
        ).status_code
        == 403
    )


def test_vehicle_validation_and_uniqueness(
    client: TestClient, db_session: Session
) -> None:
    _, admin_a = create_org_and_user(
        db_session, org_name="Org Alpha", email="admin@alpha.com", role=UserRole.ADMIN
    )
    _, admin_b = create_org_and_user(
        db_session, org_name="Org Beta", email="admin@beta.com", role=UserRole.ADMIN
    )

    # Invalid capacity
    assert (
        client.post(
            "/api/v1/vehicles",
            headers=auth_headers(admin_a),
            json={"registration_number": "V-1", "capacity_kg": 0},
        ).status_code
        == 422
    )
    # Invalid future year
    assert (
        client.post(
            "/api/v1/vehicles",
            headers=auth_headers(admin_a),
            json={"registration_number": "V-1", "year": datetime.now(UTC).year + 2},
        ).status_code
        == 422
    )

    assert (
        client.post(
            "/api/v1/vehicles",
            headers=auth_headers(admin_a),
            json={"registration_number": "REG-100"},
        ).status_code
        == 201
    )
    # Duplicate in same org -> 409
    assert (
        client.post(
            "/api/v1/vehicles",
            headers=auth_headers(admin_a),
            json={"registration_number": "reg-100"},
        ).status_code
        == 409
    )
    # Same registration in another org -> 201
    b_resp = client.post(
        "/api/v1/vehicles",
        headers=auth_headers(admin_b),
        json={"registration_number": "REG-100"},
    )
    assert b_resp.status_code == 201
    b_id = b_resp.json()["id"]

    # Cross-org lookup/update -> 404
    assert client.get(f"/api/v1/vehicles/{b_id}", headers=auth_headers(admin_a)).status_code == 404
    assert (
        client.patch(
            f"/api/v1/vehicles/{b_id}",
            headers=auth_headers(admin_a),
            json={"make": "Other"},
        ).status_code
        == 404
    )
