from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.audit.models import AuditLog
from app.modules.audit.service import record_audit_log
from app.modules.auth.models import User, UserRole
from app.modules.shipments import service as shipment_service
from app.modules.shipments.models import Shipment, ShipmentStatus
from app.modules.shipments.schemas import DispatchRequest
from tests.conftest import auth_headers, create_org_and_user


def test_audit_api_permissions_filtering_pagination_and_append_only(
    client: TestClient, db_session: Session
) -> None:
    org_a, admin_a = create_org_and_user(
        db_session, org_name="Org Alpha", email="admin@alpha.com", role=UserRole.ADMIN
    )
    disp_a = User(
        organization_id=org_a.id,
        full_name="Disp",
        email="disp@alpha.com",
        password_hash=admin_a.password_hash,
        role=UserRole.DISPATCHER,
        is_active=True,
    )
    drv_a = User(
        organization_id=org_a.id,
        full_name="Drv",
        email="drv@alpha.com",
        password_hash=admin_a.password_hash,
        role=UserRole.DRIVER,
        is_active=True,
    )
    _, admin_b = create_org_and_user(
        db_session, org_name="Org Beta", email="admin@beta.com", role=UserRole.ADMIN
    )
    db_session.add_all([disp_a, drv_a])
    db_session.commit()

    # Login creates LOGIN_SUCCESS audit log without credentials/tokens
    login_resp = client.post(
        "/api/v1/auth/login",
        json={"email": "admin@alpha.com", "password": "StrongPass123!"},
    )
    assert login_resp.status_code == 200

    # Create a driver and a vehicle to generate audit entries
    d_resp = client.post(
        "/api/v1/drivers",
        headers=auth_headers(admin_a),
        json={"full_name": "Audit Drv", "license_number": "DL-AUD-1"},
    )
    assert d_resp.status_code == 201
    driver_id = d_resp.json()["id"]

    # Org B activity must never appear in Org A's audit logs
    b_cust = client.post(
        "/api/v1/customers",
        headers=auth_headers(admin_b),
        json={"company_name": "Beta Co"},
    )
    assert b_cust.status_code == 201

    # DRIVER receives 403 on list & detail
    assert client.get("/api/v1/audit-logs", headers=auth_headers(drv_a)).status_code == 403

    # ADMIN and DISPATCHER can list; newest-first deterministic ordering
    list_admin = client.get("/api/v1/audit-logs", headers=auth_headers(admin_a))
    list_disp = client.get("/api/v1/audit-logs", headers=auth_headers(disp_a))
    assert list_admin.status_code == 200 and list_disp.status_code == 200
    logs = list_admin.json()
    assert len(logs) == 2
    assert logs[0]["action"] == "DRIVER_CREATED"
    assert logs[1]["action"] == "LOGIN_SUCCESS"
    assert all(entry["organization_id"] == str(org_a.id) for entry in logs)

    # Login audit metadata must never contain passwords or tokens
    login_meta = str(logs[1]["metadata"])
    assert "StrongPass123!" not in login_meta
    assert login_resp.json()["access_token"] not in login_meta

    # Filters: action, resource_type, resource_id, date range, pagination
    assert len(client.get("/api/v1/audit-logs?action=DRIVER_CREATED", headers=auth_headers(admin_a)).json()) == 1
    assert len(client.get(f"/api/v1/audit-logs?resource_type=DRIVER&resource_id={driver_id}", headers=auth_headers(admin_a)).json()) == 1
    assert len(client.get("/api/v1/audit-logs?skip=1&limit=1", headers=auth_headers(admin_a)).json()) == 1
    assert client.get("/api/v1/audit-logs?action=NO_SUCH_ACTION", headers=auth_headers(admin_a)).json() == []

    now = datetime.now(UTC)
    valid_range = client.get(
        "/api/v1/audit-logs",
        headers=auth_headers(admin_a),
        params={
            "start_date": (now - timedelta(hours=1)).isoformat(),
            "end_date": (now + timedelta(hours=1)).isoformat(),
        },
    )
    assert valid_range.status_code == 200 and len(valid_range.json()) == 2

    # Invalid date range & pagination -> 422
    bad_range = client.get(
        "/api/v1/audit-logs",
        headers=auth_headers(admin_a),
        params={
            "start_date": (now + timedelta(hours=1)).isoformat(),
            "end_date": (now - timedelta(hours=1)).isoformat(),
        },
    )
    assert bad_range.status_code == 422
    assert client.get("/api/v1/audit-logs?limit=500", headers=auth_headers(admin_a)).status_code == 422

    # Detail endpoint: ADMIN & DISPATCHER allowed, DRIVER 403, cross-org 404, nonexistent 404
    audit_id = logs[0]["id"]
    assert client.get(f"/api/v1/audit-logs/{audit_id}", headers=auth_headers(disp_a)).status_code == 200
    assert client.get(f"/api/v1/audit-logs/{audit_id}", headers=auth_headers(drv_a)).status_code == 403
    assert client.get(f"/api/v1/audit-logs/{audit_id}", headers=auth_headers(admin_b)).status_code == 404
    assert client.get(f"/api/v1/audit-logs/{uuid4()}", headers=auth_headers(admin_a)).status_code == 404

    # Append-only: no POST/PATCH/DELETE routes on /api/v1/audit-logs
    assert client.post("/api/v1/audit-logs", headers=auth_headers(admin_a), json={}).status_code == 405
    assert client.patch(f"/api/v1/audit-logs/{audit_id}", headers=auth_headers(admin_a), json={}).status_code == 405
    assert client.delete(f"/api/v1/audit-logs/{audit_id}", headers=auth_headers(admin_a)).status_code == 405


def test_end_to_end_audit_actions_and_idempotency(
    client: TestClient, db_session: Session
) -> None:
    org, admin = create_org_and_user(
        db_session, org_name="E2E Org", email="admin@e2e.com", role=UserRole.ADMIN
    )
    headers = auth_headers(admin)

    # User create & deactivate
    u_resp = client.post(
        "/api/v1/users",
        headers=headers,
        json={"full_name": "Drv", "email": "drv@e2e.com", "password": "Password123!", "role": "DRIVER"},
    )
    drv_user_id = u_resp.json()["id"]
    u2_resp = client.post(
        "/api/v1/users",
        headers=headers,
        json={"full_name": "Temp", "email": "temp@e2e.com", "password": "Password123!", "role": "DISPATCHER"},
    )
    client.patch(f"/api/v1/users/{u2_resp.json()['id']}/deactivate", headers=headers)

    # Driver create, update, deactivate (and a second active driver for dispatch)
    d1 = client.post(
        "/api/v1/drivers",
        headers=headers,
        json={"full_name": "D1", "license_number": "DL-E2E-1", "user_id": drv_user_id},
    ).json()
    client.patch(f"/api/v1/drivers/{d1['id']}", headers=headers, json={"phone": "555-1111"})
    d2 = client.post("/api/v1/drivers", headers=headers, json={"full_name": "D2", "license_number": "DL-E2E-2"}).json()
    client.delete(f"/api/v1/drivers/{d2['id']}", headers=headers)

    # Vehicle create, update, deactivate
    v1 = client.post("/api/v1/vehicles", headers=headers, json={"registration_number": "V-E2E-1"}).json()
    client.patch(f"/api/v1/vehicles/{v1['id']}", headers=headers, json={"make": "Volvo"})
    v2 = client.post("/api/v1/vehicles", headers=headers, json={"registration_number": "V-E2E-2"}).json()
    client.delete(f"/api/v1/vehicles/{v2['id']}", headers=headers)

    # Customer create, update, deactivate
    c1 = client.post("/api/v1/customers", headers=headers, json={"company_name": "Cust 1"}).json()
    client.patch(f"/api/v1/customers/{c1['id']}", headers=headers, json={"city": "Delhi"})
    c2 = client.post("/api/v1/customers", headers=headers, json={"company_name": "Cust 2"}).json()
    client.delete(f"/api/v1/customers/{c2['id']}", headers=headers)

    # Shipment create, update, ready, assign, release, assign, cancel
    s1 = client.post(
        "/api/v1/shipments",
        headers=headers,
        json={"customer_id": c1["id"], "reference_number": "SHP-E2E-1", "origin_address": "A", "destination_address": "B"},
    ).json()
    client.patch(f"/api/v1/shipments/{s1['id']}", headers=headers, json={"description": "Fragile"})
    client.post(f"/api/v1/shipments/{s1['id']}/ready-for-dispatch", headers=headers)
    client.post(f"/api/v1/shipments/{s1['id']}/assign", headers=headers, json={"driver_id": d1["id"], "vehicle_id": v1["id"]})
    client.post(f"/api/v1/shipments/{s1['id']}/release", headers=headers, json={"reason": "Swap"})
    client.post(f"/api/v1/shipments/{s1['id']}/assign", headers=headers, json={"driver_id": d1["id"], "vehicle_id": v1["id"]})

    # Driver tracking + replay -> only ONE TRACKING_EVENT_RECORDED audit log
    drv_user = db_session.scalar(select(User).where(User.id == drv_user_id))
    drv_headers = auth_headers(drv_user)
    t1 = datetime.now(UTC).isoformat()
    client.post(
        f"/api/v1/shipments/{s1['id']}/tracking",
        headers=drv_headers,
        json={"event_type": "PICKED_UP", "event_timestamp": t1, "idempotency_key": "e2e-k1"},
    )
    client.post(
        f"/api/v1/shipments/{s1['id']}/tracking",
        headers=drv_headers,
        json={"event_type": "PICKED_UP", "event_timestamp": t1, "idempotency_key": "e2e-k1"},
    )

    # Failed delivery -> resolve -> retry -> assign -> deliver
    client.post(
        f"/api/v1/shipments/{s1['id']}/tracking",
        headers=drv_headers,
        json={"event_type": "DELIVERY_FAILED", "event_timestamp": t1, "description": "Closed", "idempotency_key": "e2e-fail"},
    )
    ex_id = client.get("/api/v1/exceptions", headers=headers).json()[0]["id"]
    client.post(f"/api/v1/exceptions/{ex_id}/resolve", headers=headers, json={"resolution_notes": "Re-scheduled"})
    client.post(f"/api/v1/shipments/{s1['id']}/retry", headers=headers)
    client.post(f"/api/v1/shipments/{s1['id']}/assign", headers=headers, json={"driver_id": d1["id"], "vehicle_id": v1["id"]})
    for step, key in [("PICKED_UP", "e2e-p2"), ("IN_TRANSIT", "e2e-t2"), ("OUT_FOR_DELIVERY", "e2e-o2"), ("DELIVERED", "e2e-d2")]:
        client.post(f"/api/v1/shipments/{s1['id']}/tracking", headers=drv_headers, json={"event_type": step, "event_timestamp": t1, "idempotency_key": key})

    # Cancelled shipment
    s2 = client.post(
        "/api/v1/shipments",
        headers=headers,
        json={"customer_id": c1["id"], "reference_number": "SHP-E2E-2", "origin_address": "A", "destination_address": "B"},
    ).json()
    client.post(f"/api/v1/shipments/{s2['id']}/cancel", headers=headers)

    actions = [
        row.action
        for row in db_session.scalars(select(AuditLog).where(AuditLog.organization_id == org.id)).all()
    ]
    for expected in (
        "USER_CREATED",
        "USER_DEACTIVATED",
        "DRIVER_CREATED",
        "DRIVER_UPDATED",
        "DRIVER_DEACTIVATED",
        "VEHICLE_CREATED",
        "VEHICLE_UPDATED",
        "VEHICLE_DEACTIVATED",
        "CUSTOMER_CREATED",
        "CUSTOMER_UPDATED",
        "CUSTOMER_DEACTIVATED",
        "SHIPMENT_CREATED",
        "SHIPMENT_UPDATED",
        "SHIPMENT_ASSIGNED",
        "ASSIGNMENT_RELEASED",
        "SHIPMENT_CANCELLED",
        "TRACKING_EVENT_RECORDED",
        "DELIVERY_FAILED",
        "EXCEPTION_RESOLVED",
        "SHIPMENT_RETRY_ENABLED",
        "DELIVERY_COMPLETED",
    ):
        assert expected in actions

    # Replay did not duplicate TRACKING_EVENT_RECORDED for e2e-k1 (4 tracking events total: 1st PICKED_UP + 3 before DELIVERED)
    assert actions.count("TRACKING_EVENT_RECORDED") == 4


def test_audit_log_rolls_back_when_business_transaction_fails(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    org, admin = create_org_and_user(
        db_session, org_name="RB Org", email="admin@rb.com", role=UserRole.ADMIN
    )
    cust = client.post("/api/v1/customers", headers=auth_headers(admin), json={"company_name": "C"}).json()
    drv_u = client.post(
        "/api/v1/users",
        headers=auth_headers(admin),
        json={"full_name": "D User", "email": "d_rb@rb.com", "password": "Password123!", "role": "DRIVER"},
    ).json()
    drv = client.post(
        "/api/v1/drivers",
        headers=auth_headers(admin),
        json={"full_name": "D", "license_number": "DL-RB", "user_id": drv_u["id"]},
    ).json()
    veh = client.post("/api/v1/vehicles", headers=auth_headers(admin), json={"registration_number": "V-RB"}).json()
    shp = client.post(
        "/api/v1/shipments",
        headers=auth_headers(admin),
        json={"customer_id": cust["id"], "reference_number": "SHP-RB", "origin_address": "A", "destination_address": "B"},
    ).json()
    client.post(f"/api/v1/shipments/{shp['id']}/ready-for-dispatch", headers=auth_headers(admin))

    def boom(*args, **kwargs):
        raise RuntimeError("Injected dispatch failure")

    monkeypatch.setattr(shipment_service, "record_audit_log", boom)

    with pytest.raises(RuntimeError, match="Injected dispatch failure"):
        shipment_service.dispatch_shipment(
            db_session,
            organization_id=org.id,
            actor_user_id=admin.id,
            shipment_id=db_session.scalar(select(Shipment.id).where(Shipment.id == shp["id"])),
            payload=DispatchRequest(driver_id=drv["id"], vehicle_id=veh["id"]),
        )

    db_session.expire_all()
    assert db_session.scalar(select(Shipment).where(Shipment.id == shp["id"])).status == ShipmentStatus.READY_FOR_DISPATCH
    assert db_session.scalars(select(AuditLog).where(AuditLog.action == "SHIPMENT_ASSIGNED")).all() == []


def test_audit_metadata_sanitizer_strips_sensitive_keys(db_session: Session) -> None:
    org, admin = create_org_and_user(
        db_session, org_name="San Org", email="admin@san.com", role=UserRole.ADMIN
    )
    entry = record_audit_log(
        db_session,
        organization_id=org.id,
        actor_user_id=admin.id,
        action="TEST_ACTION",
        resource_type="USER",
        resource_id=admin.id,
        metadata={
            "safe": "ok",
            "password": "leaked",
            "access_token": "jwt",
            "nested": {"jwt_secret": "s", "kept": 1},
        },
    )
    db_session.commit()
    assert entry.event_metadata == {"safe": "ok", "nested": {"kept": 1}}


def test_audit_metadata_sanitizer_handles_nested_lists_and_preserves_input(
    db_session: Session,
) -> None:
    org, admin = create_org_and_user(
        db_session, org_name="List San Org", email="admin@listsan.com", role=UserRole.ADMIN
    )
    original_metadata = {
        "changes": [
            {"password": "sensitive-value", "status": "ACTIVE"},
            [
                {"Access_Token": "jwt-123", "CLIENT_SECRET": "sec", "step": 1},
                {"nested": [{"Authorization": "Bearer abc", "note": "kept"}]},
            ],
        ],
        "tags": ["alpha", "beta"],
    }

    entry = record_audit_log(
        db_session,
        organization_id=org.id,
        actor_user_id=admin.id,
        action="TEST_LIST_SAN",
        resource_type="USER",
        resource_id=admin.id,
        metadata=original_metadata,
    )
    db_session.commit()

    assert entry.event_metadata == {
        "changes": [
            {"status": "ACTIVE"},
            [
                {"step": 1},
                {"nested": [{"note": "kept"}]},
            ],
        ],
        "tags": ["alpha", "beta"],
    }
    # Original input must not be mutated
    assert original_metadata["changes"][0]["password"] == "sensitive-value"
    assert original_metadata["changes"][1][0]["Access_Token"] == "jwt-123"
