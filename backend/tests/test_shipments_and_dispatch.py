from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.auth.models import User, UserRole
from app.modules.customers.models import Customer
from app.modules.fleet.models import (
    Driver,
    DriverEmploymentStatus,
    Vehicle,
    VehicleOperationalStatus,
)
from app.modules.shipments import service as shipment_service
from app.modules.shipments.models import Assignment, Shipment, ShipmentEvent, ShipmentStatus
from app.modules.shipments.schemas import DispatchRequest
from tests.conftest import auth_headers, create_org_and_user


def _seed_dispatch_actors(
    db: Session,
    *,
    org_name: str = "Org Alpha",
    admin_email: str = "admin@alpha.com",
    driver_email: str = "drv@alpha.com",
    capacity_kg: Decimal | None = Decimal("1000.00"),
) -> dict:
    org, admin = create_org_and_user(
        db, org_name=org_name, email=admin_email, role=UserRole.ADMIN
    )
    dispatcher = User(
        organization_id=org.id,
        full_name="Disp",
        email=f"disp-{admin_email}",
        password_hash=admin.password_hash,
        role=UserRole.DISPATCHER,
        is_active=True,
    )
    driver_user = User(
        organization_id=org.id,
        full_name="Driver User",
        email=driver_email,
        password_hash=admin.password_hash,
        role=UserRole.DRIVER,
        is_active=True,
    )
    db.add_all([dispatcher, driver_user])
    db.flush()

    customer = Customer(
        organization_id=org.id,
        company_name="Acme Shipper",
        is_active=True,
    )
    driver = Driver(
        organization_id=org.id,
        user_id=driver_user.id,
        full_name="Alex Driver",
        license_number=f"DL-{org_name[:4].upper()}",
        employment_status=DriverEmploymentStatus.ACTIVE,
    )
    vehicle = Vehicle(
        organization_id=org.id,
        registration_number=f"REG-{org_name[:4].upper()}",
        capacity_kg=capacity_kg,
        operational_status=VehicleOperationalStatus.ACTIVE,
    )
    db.add_all([customer, driver, vehicle])
    db.commit()
    return {
        "org": org,
        "admin": admin,
        "dispatcher": dispatcher,
        "driver_user": driver_user,
        "customer": customer,
        "driver": driver,
        "vehicle": vehicle,
    }


def test_shipment_creation_events_uniqueness_and_validation(
    client: TestClient, db_session: Session
) -> None:
    data = _seed_dispatch_actors(db_session)
    org = data["org"]
    admin = data["admin"]
    dispatcher = data["dispatcher"]
    driver_user = data["driver_user"]
    customer = data["customer"]

    # ADMIN creates shipment -> CREATED + CREATED event
    resp = client.post(
        "/api/v1/shipments",
        headers=auth_headers(admin),
        json={
            "customer_id": str(customer.id),
            "reference_number": "  shp-1001 ",
            "origin_address": "Warehouse A",
            "destination_address": "Hub B",
            "weight_kg": "250.50",
        },
    )
    assert resp.status_code == 201
    s = resp.json()
    assert s["reference_number"] == "SHP-1001"
    assert s["status"] == "CREATED"
    assert s["organization_id"] == str(org.id)

    events_resp = client.get(
        f"/api/v1/shipments/{s['id']}/events",
        headers=auth_headers(dispatcher),
    )
    assert events_resp.status_code == 200
    assert [e["event_type"] for e in events_resp.json()] == ["CREATED"]

    # Duplicate reference in same org -> 409
    dup_resp = client.post(
        "/api/v1/shipments",
        headers=auth_headers(dispatcher),
        json={
            "customer_id": str(customer.id),
            "reference_number": "shp-1001",
            "origin_address": "A",
            "destination_address": "B",
        },
    )
    assert dup_resp.status_code == 409

    # Invalid weight -> 422
    bad_weight = client.post(
        "/api/v1/shipments",
        headers=auth_headers(admin),
        json={
            "customer_id": str(customer.id),
            "reference_number": "SHP-1002",
            "origin_address": "A",
            "destination_address": "B",
            "weight_kg": 0,
        },
    )
    assert bad_weight.status_code == 422

    # Inactive customer -> 409
    inactive_cust = Customer(
        organization_id=org.id,
        company_name="Inactive Co",
        is_active=False,
    )
    db_session.add(inactive_cust)
    db_session.commit()
    assert (
        client.post(
            "/api/v1/shipments",
            headers=auth_headers(admin),
            json={
                "customer_id": str(inactive_cust.id),
                "reference_number": "SHP-1003",
                "origin_address": "A",
                "destination_address": "B",
            },
        ).status_code
        == 409
    )

    # DRIVER cannot create shipments -> 403
    assert (
        client.post(
            "/api/v1/shipments",
            headers=auth_headers(driver_user),
            json={
                "customer_id": str(customer.id),
                "reference_number": "SHP-1004",
                "origin_address": "A",
                "destination_address": "B",
            },
        ).status_code
        == 403
    )


def test_lifecycle_dispatch_release_history_and_driver_scope(
    client: TestClient, db_session: Session
) -> None:
    data = _seed_dispatch_actors(db_session, capacity_kg=Decimal("500.00"))
    dispatcher = data["dispatcher"]
    driver_user = data["driver_user"]
    customer = data["customer"]
    driver = data["driver"]
    vehicle = data["vehicle"]

    s_resp = client.post(
        "/api/v1/shipments",
        headers=auth_headers(dispatcher),
        json={
            "customer_id": str(customer.id),
            "reference_number": "SHP-2001",
            "origin_address": "Origin",
            "destination_address": "Dest",
            "weight_kg": "300.00",
        },
    )
    sid = s_resp.json()["id"]

    # Cannot dispatch from CREATED
    assert (
        client.post(
            f"/api/v1/shipments/{sid}/assign",
            headers=auth_headers(dispatcher),
            json={"driver_id": str(driver.id), "vehicle_id": str(vehicle.id)},
        ).status_code
        == 409
    )

    # Driver does not see unassigned shipment
    assert client.get("/api/v1/shipments", headers=auth_headers(driver_user)).json() == []
    assert client.get(f"/api/v1/shipments/{sid}", headers=auth_headers(driver_user)).status_code == 404

    # Prepare for dispatch
    ready = client.post(
        f"/api/v1/shipments/{sid}/ready-for-dispatch",
        headers=auth_headers(dispatcher),
    )
    assert ready.status_code == 200 and ready.json()["status"] == "READY_FOR_DISPATCH"

    # Dispatch
    assign = client.post(
        f"/api/v1/shipments/{sid}/assign",
        headers=auth_headers(dispatcher),
        json={"driver_id": str(driver.id), "vehicle_id": str(vehicle.id)},
    )
    assert assign.status_code == 200
    assert assign.json()["released_at"] is None

    # Driver now sees assigned shipment, assignments, and events
    drv_list = client.get("/api/v1/shipments", headers=auth_headers(driver_user)).json()
    assert len(drv_list) == 1 and drv_list[0]["id"] == sid
    assert client.get(f"/api/v1/shipments/{sid}/assignments", headers=auth_headers(driver_user)).status_code == 200
    assert client.get(f"/api/v1/shipments/{sid}/events", headers=auth_headers(driver_user)).status_code == 200

    # Driver cannot release or cancel
    assert client.post(f"/api/v1/shipments/{sid}/release", headers=auth_headers(driver_user)).status_code == 403
    assert client.post(f"/api/v1/shipments/{sid}/cancel", headers=auth_headers(driver_user)).status_code == 403

    # Release assignment -> READY_FOR_DISPATCH, history preserved
    rel = client.post(
        f"/api/v1/shipments/{sid}/release",
        headers=auth_headers(dispatcher),
        json={"reason": "Vehicle swap"},
    )
    assert rel.status_code == 200 and rel.json()["status"] == "READY_FOR_DISPATCH"

    # Re-assign same driver & vehicle -> creates NEW assignment row
    assign2 = client.post(
        f"/api/v1/shipments/{sid}/assign",
        headers=auth_headers(dispatcher),
        json={"driver_id": str(driver.id), "vehicle_id": str(vehicle.id)},
    )
    assert assign2.status_code == 200
    assert assign2.json()["id"] != assign.json()["id"]

    history = client.get(
        f"/api/v1/shipments/{sid}/assignments",
        headers=auth_headers(dispatcher),
    ).json()
    assert len(history) == 2
    assert history[0]["released_at"] is not None
    assert history[0]["release_reason"] == "Vehicle swap"
    assert history[1]["released_at"] is None

    # Cancel ASSIGNED shipment -> releases active assignment & sets CANCELLED
    cancel = client.post(
        f"/api/v1/shipments/{sid}/cancel",
        headers=auth_headers(dispatcher),
        json={"reason": "Customer cancelled"},
    )
    assert cancel.status_code == 200 and cancel.json()["status"] == "CANCELLED"
    history_after = client.get(
        f"/api/v1/shipments/{sid}/assignments",
        headers=auth_headers(dispatcher),
    ).json()
    assert all(a["released_at"] is not None for a in history_after)

    # Cannot cancel after PICKED_UP
    db_shipment = db_session.scalar(select(Shipment).where(Shipment.id == sid))
    db_shipment.status = ShipmentStatus.PICKED_UP
    db_session.commit()
    assert client.post(f"/api/v1/shipments/{sid}/cancel", headers=auth_headers(dispatcher)).status_code == 409


def test_dispatch_eligibility_capacity_and_cross_org_isolation(
    client: TestClient, db_session: Session
) -> None:
    alpha = _seed_dispatch_actors(
        db_session,
        org_name="Alpha",
        admin_email="a@alpha.com",
        driver_email="d@alpha.com",
        capacity_kg=Decimal("100.00"),
    )
    beta = _seed_dispatch_actors(
        db_session,
        org_name="Beta",
        admin_email="a@beta.com",
        driver_email="d@beta.com",
        capacity_kg=Decimal("1000.00"),
    )

    # Create heavy shipment in Alpha
    s_resp = client.post(
        "/api/v1/shipments",
        headers=auth_headers(alpha["admin"]),
        json={
            "customer_id": str(alpha["customer"].id),
            "reference_number": "HEAVY-1",
            "origin_address": "A",
            "destination_address": "B",
            "weight_kg": "250.00",
        },
    )
    sid = s_resp.json()["id"]
    client.post(f"/api/v1/shipments/{sid}/ready-for-dispatch", headers=auth_headers(alpha["admin"]))

    # Capacity exceeded -> 409
    assert (
        client.post(
            f"/api/v1/shipments/{sid}/assign",
            headers=auth_headers(alpha["admin"]),
            json={
                "driver_id": str(alpha["driver"].id),
                "vehicle_id": str(alpha["vehicle"].id),
            },
        ).status_code
        == 409
    )

    # Cross-org driver/vehicle -> 404
    assert (
        client.post(
            f"/api/v1/shipments/{sid}/assign",
            headers=auth_headers(alpha["admin"]),
            json={
                "driver_id": str(beta["driver"].id),
                "vehicle_id": str(alpha["vehicle"].id),
            },
        ).status_code
        == 404
    )

    # Cross-org shipment GET/PATCH -> 404
    assert client.get(f"/api/v1/shipments/{sid}", headers=auth_headers(beta["admin"])).status_code == 404
    assert (
        client.patch(
            f"/api/v1/shipments/{sid}",
            headers=auth_headers(beta["admin"]),
            json={"description": "Hijack"},
        ).status_code
        == 404
    )


def test_dispatch_transaction_rolls_back_atomically_on_failure(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = _seed_dispatch_actors(db_session)
    org = data["org"]
    admin = data["admin"]
    customer = data["customer"]
    driver = data["driver"]
    vehicle = data["vehicle"]

    shipment = Shipment(
        organization_id=org.id,
        customer_id=customer.id,
        reference_number="ROLLBACK-1",
        origin_address="A",
        destination_address="B",
        status=ShipmentStatus.READY_FOR_DISPATCH,
    )
    db_session.add(shipment)
    db_session.commit()

    def failing_record_event(*args, **kwargs):
        raise RuntimeError("Simulated failure after assignment insert")

    monkeypatch.setattr(shipment_service, "_record_event", failing_record_event)

    with pytest.raises(RuntimeError, match="Simulated failure"):
        shipment_service.dispatch_shipment(
            db_session,
            organization_id=org.id,
            actor_user_id=admin.id,
            shipment_id=shipment.id,
            payload=DispatchRequest(driver_id=driver.id, vehicle_id=vehicle.id),
        )

    db_session.expire_all()
    refreshed = db_session.scalar(select(Shipment).where(Shipment.id == shipment.id))
    assert refreshed is not None and refreshed.status == ShipmentStatus.READY_FOR_DISPATCH
    assert db_session.scalars(select(Assignment).where(Assignment.shipment_id == shipment.id)).all() == []
    assert db_session.scalars(select(ShipmentEvent).where(ShipmentEvent.shipment_id == shipment.id)).all() == []
