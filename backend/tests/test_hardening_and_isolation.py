from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.main import create_app
from app.modules.auth.models import UserRole
from tests.conftest import auth_headers, create_org_and_user


def test_validation_hardening_rejects_malformed_inputs(
    client: TestClient, db_session: Session
) -> None:
    _, admin = create_org_and_user(
        db_session, org_name="Val Org", email="admin@val.com", role=UserRole.ADMIN
    )
    headers = auth_headers(admin)

    # Invalid UUID -> 422
    assert client.get("/api/v1/shipments/not-a-uuid", headers=headers).status_code == 422
    assert client.get("/api/v1/audit-logs/not-a-uuid", headers=headers).status_code == 422

    # Invalid pagination -> 422
    assert client.get("/api/v1/shipments?skip=-1", headers=headers).status_code == 422
    assert client.get("/api/v1/shipments?limit=999", headers=headers).status_code == 422

    # Empty strings / invalid enums / negative weights
    assert (
        client.post(
            "/api/v1/drivers",
            headers=headers,
            json={"full_name": "", "license_number": "DL-1", "employment_status": "BOGUS"},
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/v1/vehicles",
            headers=headers,
            json={"registration_number": "V-1", "capacity_kg": "-5"},
        ).status_code
        == 422
    )


def test_unhandled_sqlalchemy_error_returns_safe_500() -> None:
    class BrokenSession:
        def scalar(self, *args, **kwargs):
            raise SQLAlchemyError("postgresql+psycopg://user:secret@host/db")

        def scalars(self, *args, **kwargs):
            raise SQLAlchemyError("postgresql+psycopg://user:secret@host/db")

    app = create_app()
    app.dependency_overrides[get_db] = lambda: BrokenSession()
    with TestClient(app, raise_server_exceptions=False) as test_client:
        resp = test_client.post(
            "/api/v1/auth/login",
            json={"email": "a@b.com", "password": "Password123!"},
        )
    assert resp.status_code == 500
    assert resp.json() == {"detail": "Internal server error."}
    assert "secret" not in resp.text
    assert "postgresql" not in resp.text


def test_complete_cross_organization_isolation_matrix(
    client: TestClient, db_session: Session
) -> None:
    org_a, admin_a = create_org_and_user(
        db_session, org_name="Org Alpha", email="admin@alpha.com", role=UserRole.ADMIN
    )
    org_b, admin_b = create_org_and_user(
        db_session, org_name="Org Beta", email="admin@beta.com", role=UserRole.ADMIN
    )
    headers_a = auth_headers(admin_a)
    headers_b = auth_headers(admin_b)

    # Seed full workflow in Org B
    drv_b = client.post("/api/v1/drivers", headers=headers_b, json={"full_name": "DB", "license_number": "DL-B"}).json()
    veh_b = client.post("/api/v1/vehicles", headers=headers_b, json={"registration_number": "V-B"}).json()
    cust_b = client.post("/api/v1/customers", headers=headers_b, json={"company_name": "Cust B"}).json()
    shp_b = client.post(
        "/api/v1/shipments",
        headers=headers_b,
        json={"customer_id": cust_b["id"], "reference_number": "SHP-B", "origin_address": "A", "destination_address": "B"},
    ).json()
    client.post(f"/api/v1/shipments/{shp_b['id']}/ready-for-dispatch", headers=headers_b)
    client.post(f"/api/v1/shipments/{shp_b['id']}/assign", headers=headers_b, json={"driver_id": drv_b["id"], "vehicle_id": veh_b["id"]})

    # Org A cannot access any Org B resource (all 404)
    assert client.get(f"/api/v1/users/{admin_b.id}", headers=headers_a).status_code == 404
    assert client.get(f"/api/v1/drivers/{drv_b['id']}", headers=headers_a).status_code == 404
    assert client.get(f"/api/v1/vehicles/{veh_b['id']}", headers=headers_a).status_code == 404
    assert client.get(f"/api/v1/customers/{cust_b['id']}", headers=headers_a).status_code == 404
    assert client.get(f"/api/v1/shipments/{shp_b['id']}", headers=headers_a).status_code == 404
    assert client.get(f"/api/v1/shipments/{shp_b['id']}/assignments", headers=headers_a).status_code == 404
    assert client.get(f"/api/v1/shipments/{shp_b['id']}/events", headers=headers_a).status_code == 404

    # Org A cannot mix Org B's customer into Org A's shipment
    assert (
        client.post(
            "/api/v1/shipments",
            headers=headers_a,
            json={"customer_id": cust_b["id"], "reference_number": "MIXED", "origin_address": "A", "destination_address": "B"},
        ).status_code
        == 404
    )
    # Org A cannot assign Org B's shipment
    assert (
        client.post(
            f"/api/v1/shipments/{shp_b['id']}/assign",
            headers=headers_a,
            json={"driver_id": drv_b["id"], "vehicle_id": veh_b["id"]},
        ).status_code
        == 404
    )
