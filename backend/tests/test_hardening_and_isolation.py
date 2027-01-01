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


def test_numeric_precision_whitespace_weight_clearing_ready_audit_and_prod_config(
    client: TestClient, db_session: Session
) -> None:
    import pytest
    from pydantic import ValidationError
    from sqlalchemy import select
    from app.core.config import DEFAULT_DEV_JWT_SECRET, Settings
    from app.modules.audit.models import AuditLog

    org, admin = create_org_and_user(
        db_session, org_name="Hardening Org", email="admin@harden.com", role=UserRole.ADMIN
    )
    headers = auth_headers(admin)

    # DEF-16: Production config validation
    with pytest.raises(ValidationError):
        Settings(app_env="production", jwt_secret_key=DEFAULT_DEV_JWT_SECRET)
    with pytest.raises(ValidationError):
        Settings(app_env="production", jwt_secret_key="short-secret")
    with pytest.raises(ValidationError):
        Settings(app_env="development", jwt_algorithm="RS256")
    prod_ok = Settings(
        app_env="production",
        jwt_secret_key="prod-strong-random-secret-key-at-least-32-chars",
        jwt_algorithm="HS256",
    )
    assert prod_ok.app_env == "production"

    # DEF-07: Whitespace-only required fields rejected; valid password with spaces preserved
    assert (
        client.post(
            "/api/v1/users",
            headers=headers,
            json={"full_name": "   ", "email": "ws1@harden.com", "password": "ValidPass123!", "role": "DISPATCHER"},
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/v1/users",
            headers=headers,
            json={"full_name": "Space Pass", "email": "ws2@harden.com", "password": "        ", "role": "DISPATCHER"},
        ).status_code
        == 422
    )
    spaced_pw = "  PassWithSpaces123!  "
    u_ok = client.post(
        "/api/v1/users",
        headers=headers,
        json={"full_name": "Spaced User", "email": "spaced@harden.com", "password": spaced_pw, "role": "DRIVER"},
    )
    assert u_ok.status_code == 201
    assert (
        client.post("/api/v1/auth/login", json={"email": "spaced@harden.com", "password": spaced_pw}).status_code
        == 200
    )
    assert (
        client.post(
            "/api/v1/customers",
            headers=headers,
            json={"company_name": "   "},
        ).status_code
        == 422
    )

    cust = client.post("/api/v1/customers", headers=headers, json={"company_name": "Precision Corp"}).json()
    drv = client.post(
        "/api/v1/drivers",
        headers=headers,
        json={"full_name": "Prec Driver", "license_number": "DL-PREC-1", "user_id": u_ok.json()["id"]},
    ).json()

    # DEF-09 & DEF-11: Vehicle capacity NUMERIC(10,2) and year validation
    assert (
        client.post(
            "/api/v1/vehicles",
            headers=headers,
            json={"registration_number": "VEH-BAD-1", "capacity_kg": "12.345"},
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/v1/vehicles",
            headers=headers,
            json={"registration_number": "VEH-BAD-2", "capacity_kg": "100000000.00"},
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/v1/vehicles",
            headers=headers,
            json={"registration_number": "VEH-BAD-3", "year": 1949},
        ).status_code
        == 422
    )
    veh = client.post(
        "/api/v1/vehicles",
        headers=headers,
        json={"registration_number": "VEH-PREC-1", "year": 2024, "capacity_kg": "99999999.99"},
    )
    assert veh.status_code == 201

    # DEF-07 & DEF-09: Shipment whitespace & numeric precision
    assert (
        client.post(
            "/api/v1/shipments",
            headers=headers,
            json={"customer_id": cust["id"], "reference_number": "SHP-WS", "origin_address": "   ", "destination_address": "Dest"},
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/v1/shipments",
            headers=headers,
            json={"customer_id": cust["id"], "reference_number": "SHP-DEC", "origin_address": "Orig", "destination_address": "Dest", "weight_kg": "5.123"},
        ).status_code
        == 422
    )

    shp = client.post(
        "/api/v1/shipments",
        headers=headers,
        json={"customer_id": cust["id"], "reference_number": "SHP-PREC-1", "origin_address": "Orig", "destination_address": "Dest", "weight_kg": "500.25"},
    )
    assert shp.status_code == 201
    sid = shp.json()["id"]

    # DEF-04: mark_ready_for_dispatch writes SHIPMENT_READY_FOR_DISPATCH audit log
    ready_resp = client.post(f"/api/v1/shipments/{sid}/ready-for-dispatch", headers=headers)
    assert ready_resp.status_code == 200
    audit_ready = db_session.scalars(
        select(AuditLog).where(
            AuditLog.organization_id == org.id,
            AuditLog.resource_id == sid,
            AuditLog.action == "SHIPMENT_READY_FOR_DISPATCH",
        )
    ).all()
    assert len(audit_ready) == 1

    # DEF-10: Dispatch and attempt to clear weight_kg while ASSIGNED -> 409
    assert (
        client.post(
            f"/api/v1/shipments/{sid}/assign",
            headers=headers,
            json={"driver_id": drv["id"], "vehicle_id": veh.json()["id"]},
        ).status_code
        == 200
    )
    clear_weight = client.patch(
        f"/api/v1/shipments/{sid}",
        headers=headers,
        json={"weight_kg": None},
    )
    assert clear_weight.status_code == 409


def test_active_assignment_blocks_driver_user_and_vehicle_deactivation_until_released(
    client: TestClient, db_session: Session
) -> None:
    _, admin = create_org_and_user(
        db_session, org_name="Deact Org", email="admin@deact.com", role=UserRole.ADMIN
    )
    headers = auth_headers(admin)

    drv_user = client.post(
        "/api/v1/users",
        headers=headers,
        json={
            "full_name": "Active Drv User",
            "email": "drv-active@deact.com",
            "password": "Password123!",
            "role": "DRIVER",
        },
    ).json()
    drv = client.post(
        "/api/v1/drivers",
        headers=headers,
        json={
            "full_name": "Active Driver",
            "license_number": "DL-DEACT-1",
            "user_id": drv_user["id"],
        },
    ).json()
    veh = client.post(
        "/api/v1/vehicles",
        headers=headers,
        json={"registration_number": "VEH-DEACT-1"},
    ).json()
    cust = client.post(
        "/api/v1/customers",
        headers=headers,
        json={"company_name": "Deact Cust"},
    ).json()
    shp = client.post(
        "/api/v1/shipments",
        headers=headers,
        json={
            "customer_id": cust["id"],
            "reference_number": "SHP-DEACT-1",
            "origin_address": "A",
            "destination_address": "B",
        },
    ).json()
    assert client.post(f"/api/v1/shipments/{shp['id']}/ready-for-dispatch", headers=headers).status_code == 200
    assert (
        client.post(
            f"/api/v1/shipments/{shp['id']}/assign",
            headers=headers,
            json={"driver_id": drv["id"], "vehicle_id": veh["id"]},
        ).status_code
        == 200
    )

    # 1. Driver deactivation (DELETE and PATCH status) -> 409
    assert client.delete(f"/api/v1/drivers/{drv['id']}", headers=headers).status_code == 409
    assert (
        client.patch(
            f"/api/v1/drivers/{drv['id']}",
            headers=headers,
            json={"employment_status": "INACTIVE"},
        ).status_code
        == 409
    )

    # 2. Linked driver user deactivation -> 409
    assert client.patch(f"/api/v1/users/{drv_user['id']}/deactivate", headers=headers).status_code == 409

    # 3. Vehicle deactivation (DELETE and PATCH status) -> 409
    assert client.delete(f"/api/v1/vehicles/{veh['id']}", headers=headers).status_code == 409
    assert (
        client.patch(
            f"/api/v1/vehicles/{veh['id']}",
            headers=headers,
            json={"operational_status": "MAINTENANCE"},
        ).status_code
        == 409
    )

    # Release assignment -> deactivation of driver, vehicle, and linked user now succeeds
    assert client.post(f"/api/v1/shipments/{shp['id']}/release", headers=headers).status_code == 200
    assert client.delete(f"/api/v1/drivers/{drv['id']}", headers=headers).status_code == 200
    assert client.delete(f"/api/v1/vehicles/{veh['id']}", headers=headers).status_code == 200
    assert client.patch(f"/api/v1/users/{drv_user['id']}/deactivate", headers=headers).status_code == 200


def test_driver_user_link_change_or_unlink_blocked_during_active_assignment(
    client: TestClient, db_session: Session
) -> None:
    _, admin = create_org_and_user(
        db_session, org_name="Link Guard Org", email="admin@linkguard.com", role=UserRole.ADMIN
    )
    headers = auth_headers(admin)

    drv_user_1 = client.post(
        "/api/v1/users",
        headers=headers,
        json={"full_name": "Drv 1", "email": "drv1@linkguard.com", "password": "Password123!", "role": "DRIVER"},
    ).json()
    drv_user_2 = client.post(
        "/api/v1/users",
        headers=headers,
        json={"full_name": "Drv 2", "email": "drv2@linkguard.com", "password": "Password123!", "role": "DRIVER"},
    ).json()
    drv = client.post(
        "/api/v1/drivers",
        headers=headers,
        json={"full_name": "Driver One", "license_number": "DL-LG-1", "user_id": drv_user_1["id"]},
    ).json()
    veh = client.post(
        "/api/v1/vehicles",
        headers=headers,
        json={"registration_number": "VEH-LG-1"},
    ).json()
    cust = client.post(
        "/api/v1/customers",
        headers=headers,
        json={"company_name": "LG Cust"},
    ).json()
    shp = client.post(
        "/api/v1/shipments",
        headers=headers,
        json={"customer_id": cust["id"], "reference_number": "SHP-LG-1", "origin_address": "A", "destination_address": "B"},
    ).json()
    assert client.post(f"/api/v1/shipments/{shp['id']}/ready-for-dispatch", headers=headers).status_code == 200
    assert (
        client.post(
            f"/api/v1/shipments/{shp['id']}/assign",
            headers=headers,
            json={"driver_id": drv["id"], "vehicle_id": veh["id"]},
        ).status_code
        == 200
    )

    # Active assignment + user_id=null -> 409
    assert (
        client.patch(
            f"/api/v1/drivers/{drv['id']}",
            headers=headers,
            json={"user_id": None},
        ).status_code
        == 409
    )
    # Active assignment + different user_id -> 409
    assert (
        client.patch(
            f"/api/v1/drivers/{drv['id']}",
            headers=headers,
            json={"user_id": drv_user_2["id"]},
        ).status_code
        == 409
    )
    # Active assignment + unchanged user_id -> 200
    assert (
        client.patch(
            f"/api/v1/drivers/{drv['id']}",
            headers=headers,
            json={"user_id": drv_user_1["id"], "phone": "555-1212"},
        ).status_code
        == 200
    )

    # Release assignment -> unlink and replacement now succeed
    assert client.post(f"/api/v1/shipments/{shp['id']}/release", headers=headers).status_code == 200
    unlink_resp = client.patch(
        f"/api/v1/drivers/{drv['id']}",
        headers=headers,
        json={"user_id": None},
    )
    assert unlink_resp.status_code == 200
    assert unlink_resp.json()["user_id"] is None

    relink_resp = client.patch(
        f"/api/v1/drivers/{drv['id']}",
        headers=headers,
        json={"user_id": drv_user_2["id"]},
    )
    assert relink_resp.status_code == 200
    assert relink_resp.json()["user_id"] == drv_user_2["id"]
