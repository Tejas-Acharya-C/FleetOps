import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.modules.auth.models import User, UserRole
from app.modules.customers.models import Customer
from app.modules.fleet.models import (
    Driver,
    DriverEmploymentStatus,
    Vehicle,
    VehicleOperationalStatus,
)
from app.modules.shipments import service as shipment_service
from app.modules.shipments.models import (
    Assignment,
    Shipment,
    ShipmentEvent,
    ShipmentException,
    ShipmentStatus,
)
from app.modules.shipments.schemas import TrackingEventType, TrackingSubmissionRequest
from tests.conftest import auth_headers, create_org_and_user


def _setup_assigned_shipment(
    client: TestClient,
    db: Session,
    *,
    org_name: str = "Track Org",
    admin_email: str = "admin@track.com",
    driver_email: str = "drv@track.com",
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
        full_name="Drv",
        email=driver_email,
        password_hash=admin.password_hash,
        role=UserRole.DRIVER,
        is_active=True,
    )
    other_driver_user = User(
        organization_id=org.id,
        full_name="Other Drv",
        email=f"other-{driver_email}",
        password_hash=admin.password_hash,
        role=UserRole.DRIVER,
        is_active=True,
    )
    unlinked_driver_user = User(
        organization_id=org.id,
        full_name="Unlinked Drv",
        email=f"unlinked-{driver_email}",
        password_hash=admin.password_hash,
        role=UserRole.DRIVER,
        is_active=True,
    )
    db.add_all([dispatcher, driver_user, other_driver_user, unlinked_driver_user])
    db.flush()

    customer = Customer(organization_id=org.id, company_name="Track Cust", is_active=True)
    driver = Driver(
        organization_id=org.id,
        user_id=driver_user.id,
        full_name="Assigned Driver",
        license_number=f"DL-{org_name[:4].upper()}-1",
        employment_status=DriverEmploymentStatus.ACTIVE,
    )
    other_driver = Driver(
        organization_id=org.id,
        user_id=other_driver_user.id,
        full_name="Other Driver",
        license_number=f"DL-{org_name[:4].upper()}-2",
        employment_status=DriverEmploymentStatus.ACTIVE,
    )
    vehicle = Vehicle(
        organization_id=org.id,
        registration_number=f"REG-{org_name[:4].upper()}-1",
        operational_status=VehicleOperationalStatus.ACTIVE,
    )
    db.add_all([customer, driver, other_driver, vehicle])
    db.commit()

    s_resp = client.post(
        "/api/v1/shipments",
        headers=auth_headers(dispatcher),
        json={
            "customer_id": str(customer.id),
            "reference_number": f"TRK-{org_name[:3].upper()}-1",
            "origin_address": "Origin",
            "destination_address": "Dest",
        },
    )
    sid = s_resp.json()["id"]
    client.post(f"/api/v1/shipments/{sid}/ready-for-dispatch", headers=auth_headers(dispatcher))
    client.post(
        f"/api/v1/shipments/{sid}/assign",
        headers=auth_headers(dispatcher),
        json={"driver_id": str(driver.id), "vehicle_id": str(vehicle.id)},
    )
    return {
        "org": org,
        "admin": admin,
        "dispatcher": dispatcher,
        "driver_user": driver_user,
        "other_driver_user": other_driver_user,
        "unlinked_driver_user": unlinked_driver_user,
        "driver": driver,
        "vehicle": vehicle,
        "shipment_id": sid,
    }


def test_tracking_progression_idempotency_timezone_and_out_of_order(
    client: TestClient, db_session: Session
) -> None:
    data = _setup_assigned_shipment(client, db_session)
    sid = data["shipment_id"]
    drv_headers = auth_headers(data["driver_user"])

    t1 = datetime(2026, 12, 31, 12, 0, 0, tzinfo=UTC)
    t1_ist = t1.astimezone(timezone(timedelta(hours=5, minutes=30)))

    # Missing idempotency_key -> 422
    assert (
        client.post(
            f"/api/v1/shipments/{sid}/tracking",
            headers=drv_headers,
            json={"event_type": "PICKED_UP", "event_timestamp": t1.isoformat()},
        ).status_code
        == 422
    )

    # 1. Valid PICKED_UP
    r1 = client.post(
        f"/api/v1/shipments/{sid}/tracking",
        headers=drv_headers,
        json={
            "event_type": "PICKED_UP",
            "event_timestamp": t1.isoformat(),
            "description": "Picked up at dock",
            "idempotency_key": "key-pickup-1",
        },
    )
    assert r1.status_code == 200
    assert r1.json()["event_type"] == "PICKED_UP"
    assert r1.json()["received_at"] != r1.json()["event_timestamp"]

    # Same key + equivalent timezone offset -> idempotent replay (returns same event ID)
    r1_replay = client.post(
        f"/api/v1/shipments/{sid}/tracking",
        headers=drv_headers,
        json={
            "event_type": "PICKED_UP",
            "event_timestamp": t1_ist.isoformat(),
            "description": "  Picked up at dock ",
            "idempotency_key": "key-pickup-1",
        },
    )
    assert r1_replay.status_code == 200
    assert r1_replay.json()["id"] == r1.json()["id"]

    # Same key + different payload -> 409
    r1_conflict = client.post(
        f"/api/v1/shipments/{sid}/tracking",
        headers=drv_headers,
        json={
            "event_type": "IN_TRANSIT",
            "event_timestamp": t1.isoformat(),
            "idempotency_key": "key-pickup-1",
        },
    )
    assert r1_conflict.status_code == 409

    # Invalid skip (PICKED_UP -> DELIVERED) -> 409
    assert (
        client.post(
            f"/api/v1/shipments/{sid}/tracking",
            headers=drv_headers,
            json={
                "event_type": "DELIVERED",
                "event_timestamp": (t1 + timedelta(minutes=5)).isoformat(),
                "idempotency_key": "key-skip",
            },
        ).status_code
        == 409
    )

    # 2. Valid IN_TRANSIT
    t2 = t1 + timedelta(minutes=30)
    r2 = client.post(
        f"/api/v1/shipments/{sid}/tracking",
        headers=drv_headers,
        json={
            "event_type": "IN_TRANSIT",
            "event_timestamp": t2.isoformat(),
            "idempotency_key": "key-transit-1",
        },
    )
    assert r2.status_code == 200

    # Out-of-order delayed PICKED_UP while IN_TRANSIT -> recorded without regressing status
    r_delayed = client.post(
        f"/api/v1/shipments/{sid}/tracking",
        headers=drv_headers,
        json={
            "event_type": "PICKED_UP",
            "event_timestamp": (t1 + timedelta(minutes=1)).isoformat(),
            "description": "Delayed scan",
            "idempotency_key": "key-delayed-pickup",
        },
    )
    assert r_delayed.status_code == 200
    s_check = client.get(f"/api/v1/shipments/{sid}", headers=drv_headers).json()
    assert s_check["status"] == "IN_TRANSIT"

    # 3. Valid OUT_FOR_DELIVERY
    t3 = t2 + timedelta(minutes=30)
    r3 = client.post(
        f"/api/v1/shipments/{sid}/tracking",
        headers=drv_headers,
        json={
            "event_type": "OUT_FOR_DELIVERY",
            "event_timestamp": t3.isoformat(),
            "idempotency_key": "key-ofd-1",
        },
    )
    assert r3.status_code == 200

    # 4. Valid DELIVERED -> releases assignment; terminal replay by owner succeeds idempotently,
    #    while normal shipment access remains restricted (404).
    t4 = t3 + timedelta(minutes=30)
    r4 = client.post(
        f"/api/v1/shipments/{sid}/tracking",
        headers=drv_headers,
        json={
            "event_type": "DELIVERED",
            "event_timestamp": t4.isoformat(),
            "description": "Signed by recipient",
            "idempotency_key": "key-delivered-1",
        },
    )
    assert r4.status_code == 200
    r4_replay = client.post(
        f"/api/v1/shipments/{sid}/tracking",
        headers=drv_headers,
        json={
            "event_type": "DELIVERED",
            "event_timestamp": t4.isoformat(),
            "description": "Signed by recipient",
            "idempotency_key": "key-delivered-1",
        },
    )
    assert r4_replay.status_code == 200
    assert r4_replay.json()["id"] == r4.json()["id"]
    assert client.get(f"/api/v1/shipments/{sid}", headers=drv_headers).status_code == 404

    # Verify DB state: DELIVERED, assignment released, history preserved
    db_session.expire_all()
    shipment_row = db_session.scalar(select(Shipment).where(Shipment.id == sid))
    assert shipment_row is not None and shipment_row.status == ShipmentStatus.DELIVERED
    assignments = db_session.scalars(
        select(Assignment).where(Assignment.shipment_id == sid)
    ).all()
    assert len(assignments) == 1
    assert assignments[0].released_at is not None
    assert assignments[0].release_reason == "DELIVERED"


def test_failed_delivery_exceptions_resolution_and_retry_workflow(
    client: TestClient, db_session: Session
) -> None:
    data = _setup_assigned_shipment(client, db_session)
    sid = data["shipment_id"]
    drv_headers = auth_headers(data["driver_user"])
    disp_headers = auth_headers(data["dispatcher"])
    t1 = datetime(2026, 12, 31, 12, 0, 0, tzinfo=UTC)

    # Failed delivery before pickup -> 409
    assert (
        client.post(
            f"/api/v1/shipments/{sid}/tracking",
            headers=drv_headers,
            json={
                "event_type": "DELIVERY_FAILED",
                "event_timestamp": t1.isoformat(),
                "description": "Too early",
                "idempotency_key": "fail-early",
            },
        ).status_code
        == 409
    )

    # Move to PICKED_UP then report DELIVERY_FAILED
    client.post(
        f"/api/v1/shipments/{sid}/tracking",
        headers=drv_headers,
        json={
            "event_type": "PICKED_UP",
            "event_timestamp": t1.isoformat(),
            "idempotency_key": "p1",
        },
    )
    fail_resp = client.post(
        f"/api/v1/shipments/{sid}/tracking",
        headers=drv_headers,
        json={
            "event_type": "DELIVERY_FAILED",
            "event_timestamp": (t1 + timedelta(minutes=20)).isoformat(),
            "description": "Customer unavailable",
            "idempotency_key": "fail-1",
        },
    )
    assert fail_resp.status_code == 200

    # Terminal replay of failed delivery by the same driver succeeds idempotently (200)
    # without creating a second exception
    fail_replay = client.post(
        f"/api/v1/shipments/{sid}/tracking",
        headers=drv_headers,
        json={
            "event_type": "DELIVERY_FAILED",
            "event_timestamp": (t1 + timedelta(minutes=20)).isoformat(),
            "description": "Customer unavailable",
            "idempotency_key": "fail-1",
        },
    )
    assert fail_replay.status_code == 200
    assert fail_replay.json()["id"] == fail_resp.json()["id"]

    ex_list = client.get(f"/api/v1/exceptions?shipment_id={sid}", headers=disp_headers).json()
    assert len(ex_list) == 1
    ex_id = ex_list[0]["id"]
    assert ex_list[0]["status"] == "OPEN"

    # Retry while OPEN exception exists -> 409
    assert (
        client.post(f"/api/v1/shipments/{sid}/retry", headers=disp_headers).status_code
        == 409
    )

    # Resolve exception
    res = client.post(
        f"/api/v1/exceptions/{ex_id}/resolve",
        headers=disp_headers,
        json={"resolution_notes": "Rescheduled with customer"},
    )
    assert res.status_code == 200
    assert res.json()["status"] == "RESOLVED"
    assert res.json()["resolved_by_user_id"] == str(data["dispatcher"].id)

    # Already resolved exception cannot be resolved again -> 409
    assert (
        client.post(
            f"/api/v1/exceptions/{ex_id}/resolve",
            headers=disp_headers,
            json={"resolution_notes": "Again"},
        ).status_code
        == 409
    )

    # Retry succeeds -> READY_FOR_DISPATCH, no assignment created yet
    retry_resp = client.post(f"/api/v1/shipments/{sid}/retry", headers=disp_headers)
    assert retry_resp.status_code == 200
    assert retry_resp.json()["status"] == "READY_FOR_DISPATCH"

    # Re-dispatch creates a NEW assignment; old assignment and exception remain preserved
    re_assign = client.post(
        f"/api/v1/shipments/{sid}/assign",
        headers=disp_headers,
        json={"driver_id": str(data["driver"].id), "vehicle_id": str(data["vehicle"].id)},
    )
    assert re_assign.status_code == 200
    assignments = client.get(f"/api/v1/shipments/{sid}/assignments", headers=disp_headers).json()
    assert len(assignments) == 2

    # Second failure creates a second exception; both preserved
    client.post(
        f"/api/v1/shipments/{sid}/tracking",
        headers=drv_headers,
        json={
            "event_type": "PICKED_UP",
            "event_timestamp": (t1 + timedelta(hours=2)).isoformat(),
            "idempotency_key": "p2",
        },
    )
    client.post(
        f"/api/v1/shipments/{sid}/tracking",
        headers=drv_headers,
        json={
            "event_type": "DELIVERY_FAILED",
            "event_timestamp": (t1 + timedelta(hours=3)).isoformat(),
            "description": "Address unreachable",
            "idempotency_key": "fail-2",
        },
    )
    all_ex = client.get(f"/api/v1/exceptions?shipment_id={sid}", headers=disp_headers).json()
    assert len(all_ex) == 2
    assert {e["status"] for e in all_ex} == {"OPEN", "RESOLVED"}


def test_tracking_authorization_and_cross_org_isolation(
    client: TestClient, db_session: Session
) -> None:
    alpha = _setup_assigned_shipment(
        client, db_session, org_name="Alpha", admin_email="a@alpha.com", driver_email="d@alpha.com"
    )
    beta = _setup_assigned_shipment(
        client, db_session, org_name="Beta", admin_email="a@beta.com", driver_email="d@beta.com"
    )
    sid_a = alpha["shipment_id"]
    payload = {
        "event_type": "PICKED_UP",
        "event_timestamp": datetime.now(UTC).isoformat(),
        "idempotency_key": "auth-check",
    }

    # ADMIN / DISPATCHER cannot submit driver tracking -> 403
    assert client.post(f"/api/v1/shipments/{sid_a}/tracking", headers=auth_headers(alpha["admin"]), json=payload).status_code == 403
    assert client.post(f"/api/v1/shipments/{sid_a}/tracking", headers=auth_headers(alpha["dispatcher"]), json=payload).status_code == 403

    # Other driver in same org -> 403
    assert client.post(f"/api/v1/shipments/{sid_a}/tracking", headers=auth_headers(alpha["other_driver_user"]), json=payload).status_code == 403

    # Unlinked driver user -> 403
    assert client.post(f"/api/v1/shipments/{sid_a}/tracking", headers=auth_headers(alpha["unlinked_driver_user"]), json=payload).status_code == 403

    # Cross-org driver -> 404
    assert client.post(f"/api/v1/shipments/{sid_a}/tracking", headers=auth_headers(beta["driver_user"]), json=payload).status_code == 404

    # DRIVER cannot list/resolve exceptions or retry -> 403
    drv_headers = auth_headers(alpha["driver_user"])
    assert client.get("/api/v1/exceptions", headers=drv_headers).status_code == 403
    assert client.post(f"/api/v1/shipments/{sid_a}/retry", headers=drv_headers).status_code == 403

    # Cross-org exception lookup -> 404
    client.post(f"/api/v1/shipments/{sid_a}/tracking", headers=drv_headers, json=payload)
    client.post(
        f"/api/v1/shipments/{sid_a}/tracking",
        headers=drv_headers,
        json={
            "event_type": "DELIVERY_FAILED",
            "event_timestamp": datetime.now(UTC).isoformat(),
            "description": "Damaged",
            "idempotency_key": "fail-xorg",
        },
    )
    ex_id = client.get("/api/v1/exceptions", headers=auth_headers(alpha["dispatcher"])).json()[0]["id"]
    assert client.get(f"/api/v1/exceptions/{ex_id}", headers=auth_headers(beta["admin"])).status_code == 404


def test_delivery_completion_and_failure_rollback_on_error(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = _setup_assigned_shipment(client, db_session)
    sid = data["shipment_id"]
    drv_user = data["driver_user"]
    t1 = datetime.now(UTC)

    # Advance to OUT_FOR_DELIVERY
    for step, key in [
        ("PICKED_UP", "rb-1"),
        ("IN_TRANSIT", "rb-2"),
        ("OUT_FOR_DELIVERY", "rb-3"),
    ]:
        client.post(
            f"/api/v1/shipments/{sid}/tracking",
            headers=auth_headers(drv_user),
            json={"event_type": step, "event_timestamp": t1.isoformat(), "idempotency_key": key},
        )

    def boom(*args, **kwargs):
        raise RuntimeError("Simulated DB error")

    monkeypatch.setattr(shipment_service, "_record_event", boom)

    # 1. Delivery completion rollback
    with pytest.raises(RuntimeError, match="Simulated DB error"):
        shipment_service.submit_tracking_event(
            db_session,
            current_user=drv_user,
            shipment_id=data["org"].id if False else db_session.scalar(select(Shipment.id).where(Shipment.id == sid)),
            payload=TrackingSubmissionRequest(
                event_type=TrackingEventType.DELIVERED,
                event_timestamp=t1,
                idempotency_key="rb-deliv",
            ),
        )
    db_session.expire_all()
    assert db_session.scalar(select(Shipment).where(Shipment.id == sid)).status == ShipmentStatus.OUT_FOR_DELIVERY
    assert db_session.scalar(select(Assignment).where(Assignment.shipment_id == sid)).released_at is None

    # 2. Failed delivery rollback (no exception or assignment release persisted)
    with pytest.raises(RuntimeError, match="Simulated DB error"):
        shipment_service.submit_tracking_event(
            db_session,
            current_user=drv_user,
            shipment_id=db_session.scalar(select(Shipment.id).where(Shipment.id == sid)),
            payload=TrackingSubmissionRequest(
                event_type=TrackingEventType.DELIVERY_FAILED,
                event_timestamp=t1,
                description="Gate locked",
                idempotency_key="rb-fail",
            ),
        )
    db_session.expire_all()
    assert db_session.scalar(select(Shipment).where(Shipment.id == sid)).status == ShipmentStatus.OUT_FOR_DELIVERY
    assert db_session.scalar(select(Assignment).where(Assignment.shipment_id == sid)).released_at is None
    assert db_session.scalars(select(ShipmentException).where(ShipmentException.shipment_id == sid)).all() == []


def test_concurrent_duplicate_tracking_requests_create_single_event(
    test_engine, client: TestClient, db_session: Session
) -> None:
    data = _setup_assigned_shipment(client, db_session)
    sid = data["shipment_id"]
    drv_user = data["driver_user"]
    t1 = datetime.now(UTC)

    SessionFactory = sessionmaker(bind=test_engine, autocommit=False, autoflush=False, class_=Session)
    barrier = threading.Barrier(2)

    def worker() -> str:
        session = SessionFactory()
        try:
            user_in_session = session.scalar(select(User).where(User.id == drv_user.id))
            barrier.wait(timeout=10)
            _, created = shipment_service.submit_tracking_event(
                session,
                current_user=user_in_session,
                shipment_id=db_session.scalar(select(Shipment.id).where(Shipment.id == sid)),
                payload=TrackingSubmissionRequest(
                    event_type=TrackingEventType.PICKED_UP,
                    event_timestamp=t1,
                    description="Concurrent scan",
                    idempotency_key="conc-track-key",
                ),
            )
            return "CREATED" if created else "REPLAYED"
        finally:
            session.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = [f.result() for f in [pool.submit(worker), pool.submit(worker)]]

    assert sorted(results) == ["CREATED", "REPLAYED"]
    db_session.expire_all()
    events = db_session.scalars(
        select(ShipmentEvent).where(
            ShipmentEvent.shipment_id == sid,
            ShipmentEvent.idempotency_key == "conc-track-key",
        )
    ).all()
    assert len(events) == 1


def test_cross_driver_idempotency_replay_rejected_and_owner_replay_preserved(
    client: TestClient, db_session: Session
) -> None:
    data = _setup_assigned_shipment(client, db_session)
    sid = data["shipment_id"]
    driver_a_headers = auth_headers(data["driver_user"])
    driver_b_headers = auth_headers(data["other_driver_user"])
    t1 = datetime(2026, 12, 31, 12, 0, 0, tzinfo=UTC)

    # Advance to OUT_FOR_DELIVERY as Driver A (active assignment)
    for step, key in [
        ("PICKED_UP", "cd-p1"),
        ("IN_TRANSIT", "cd-p2"),
    ]:
        assert (
            client.post(
                f"/api/v1/shipments/{sid}/tracking",
                headers=driver_a_headers,
                json={"event_type": step, "event_timestamp": t1.isoformat(), "idempotency_key": key},
            ).status_code
            == 200
        )

    ofd_payload = {
        "event_type": "OUT_FOR_DELIVERY",
        "event_timestamp": (t1 + timedelta(minutes=5)).isoformat(),
        "description": "Out on final leg",
        "idempotency_key": "cd-ofd-key",
    }
    ofd_resp = client.post(
        f"/api/v1/shipments/{sid}/tracking",
        headers=driver_a_headers,
        json=ofd_payload,
    )
    assert ofd_resp.status_code == 200
    original_event_id = ofd_resp.json()["id"]

    # Test A: Driver B attempts to replay Driver A's key (same payload) -> 403
    replay_b_same = client.post(
        f"/api/v1/shipments/{sid}/tracking",
        headers=driver_b_headers,
        json=ofd_payload,
    )
    assert replay_b_same.status_code == 403
    assert "id" not in replay_b_same.json()

    # Driver B attempting same key with different payload -> still 403 (does not leak 409)
    replay_b_diff = client.post(
        f"/api/v1/shipments/{sid}/tracking",
        headers=driver_b_headers,
        json={
            "event_type": "IN_TRANSIT",
            "event_timestamp": t1.isoformat(),
            "idempotency_key": "cd-ofd-key",
        },
    )
    assert replay_b_diff.status_code == 403

    # Test B: Driver A replays exact same request while actively assigned -> 200 with original event
    replay_a = client.post(
        f"/api/v1/shipments/{sid}/tracking",
        headers=driver_a_headers,
        json=ofd_payload,
    )
    assert replay_a.status_code == 200
    assert replay_a.json()["id"] == original_event_id

    # Test C: Driver A submits same key with different payload while actively assigned -> 409
    conflict_a = client.post(
        f"/api/v1/shipments/{sid}/tracking",
        headers=driver_a_headers,
        json={
            "event_type": "PICKED_UP",
            "event_timestamp": t1.isoformat(),
            "idempotency_key": "cd-ofd-key",
        },
    )
    assert conflict_a.status_code == 409

    # Complete delivery -> releases assignment; Driver A replay after release is now rejected (403)
    deliv_resp = client.post(
        f"/api/v1/shipments/{sid}/tracking",
        headers=driver_a_headers,
        json={
            "event_type": "DELIVERED",
            "event_timestamp": (t1 + timedelta(minutes=10)).isoformat(),
            "description": "Left at reception",
            "idempotency_key": "cd-delivered-key",
        },
    )
    assert deliv_resp.status_code == 200
    assert (
        client.post(
            f"/api/v1/shipments/{sid}/tracking",
            headers=driver_a_headers,
            json=ofd_payload,
        ).status_code
        == 403
    )

    # Verify DB state unchanged (no extra events, exceptions, or assignments)
    db_session.expire_all()
    assert len(db_session.scalars(select(ShipmentEvent).where(ShipmentEvent.shipment_id == sid, ShipmentEvent.idempotency_key == "cd-ofd-key")).all()) == 1
    assert len(db_session.scalars(select(ShipmentException).where(ShipmentException.shipment_id == sid)).all()) == 0
    assert len(db_session.scalars(select(Assignment).where(Assignment.shipment_id == sid)).all()) == 1


def test_inactive_or_terminated_driver_and_deactivated_user_blocked_from_tracking(
    client: TestClient, db_session: Session
) -> None:
    from app.modules.fleet.models import Driver, DriverEmploymentStatus

    data = _setup_assigned_shipment(client, db_session)
    sid = data["shipment_id"]
    drv_headers = auth_headers(data["driver_user"])
    t1 = datetime(2026, 12, 31, 12, 0, 0, tzinfo=UTC)

    # Mark driver profile INACTIVE after dispatch -> tracking blocked (403)
    drv_row = db_session.scalar(select(Driver).where(Driver.user_id == data["driver_user"].id))
    assert drv_row is not None
    drv_row.employment_status = DriverEmploymentStatus.INACTIVE
    db_session.commit()

    assert (
        client.post(
            f"/api/v1/shipments/{sid}/tracking",
            headers=drv_headers,
            json={"event_type": "PICKED_UP", "event_timestamp": t1.isoformat(), "idempotency_key": "k-inact"},
        ).status_code
        == 403
    )

    # Mark driver profile TERMINATED -> tracking blocked (403)
    drv_row.employment_status = DriverEmploymentStatus.TERMINATED
    db_session.commit()
    assert (
        client.post(
            f"/api/v1/shipments/{sid}/tracking",
            headers=drv_headers,
            json={"event_type": "PICKED_UP", "event_timestamp": t1.isoformat(), "idempotency_key": "k-term"},
        ).status_code
        == 403
    )

    # Restore ACTIVE driver, deactivate User -> 401
    drv_row.employment_status = DriverEmploymentStatus.ACTIVE
    data["driver_user"].is_active = False
    db_session.commit()
    assert (
        client.post(
            f"/api/v1/shipments/{sid}/tracking",
            headers=drv_headers,
            json={"event_type": "PICKED_UP", "event_timestamp": t1.isoformat(), "idempotency_key": "k-user-inact"},
        ).status_code
        == 401
    )


def test_terminal_delivery_failed_replay_reassignment_and_concurrency(
    test_engine, client: TestClient, db_session: Session
) -> None:
    data = _setup_assigned_shipment(client, db_session, org_name="Term Org", admin_email="admin@term.com", driver_email="drv@term.com")
    sid = data["shipment_id"]
    drv_a_headers = auth_headers(data["driver_user"])
    drv_b_headers = auth_headers(data["other_driver_user"])
    disp_headers = auth_headers(data["dispatcher"])
    t1 = datetime(2026, 12, 31, 12, 0, 0, tzinfo=UTC)

    # Advance to PICKED_UP
    assert (
        client.post(
            f"/api/v1/shipments/{sid}/tracking",
            headers=drv_a_headers,
            json={"event_type": "PICKED_UP", "event_timestamp": t1.isoformat(), "idempotency_key": "term-p1"},
        ).status_code
        == 200
    )

    # Concurrent duplicate DELIVERY_FAILED requests via separate PostgreSQL sessions
    SessionFactory = sessionmaker(bind=test_engine, autocommit=False, autoflush=False, class_=Session)
    barrier = threading.Barrier(2)
    t_fail = t1 + timedelta(minutes=10)

    def fail_worker() -> str:
        session = SessionFactory()
        try:
            user_in_session = session.scalar(select(User).where(User.id == data["driver_user"].id))
            barrier.wait(timeout=10)
            _, created = shipment_service.submit_tracking_event(
                session,
                current_user=user_in_session,
                shipment_id=db_session.scalar(select(Shipment.id).where(Shipment.id == sid)),
                payload=TrackingSubmissionRequest(
                    event_type=TrackingEventType.DELIVERY_FAILED,
                    event_timestamp=t_fail,
                    description="Customer unavailable",
                    idempotency_key="term-fail-key",
                ),
            )
            return "CREATED" if created else "REPLAYED"
        finally:
            session.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = [f.result() for f in [pool.submit(fail_worker), pool.submit(fail_worker)]]
    assert sorted(results) == ["CREATED", "REPLAYED"]

    # Same driver replays DELIVERY_FAILED with same key & payload -> 200, no duplicate exception
    fail_payload = {
        "event_type": "DELIVERY_FAILED",
        "event_timestamp": t_fail.isoformat(),
        "description": "  Customer unavailable ",
        "idempotency_key": "term-fail-key",
    }
    replay_ok = client.post(f"/api/v1/shipments/{sid}/tracking", headers=drv_a_headers, json=fail_payload)
    assert replay_ok.status_code == 200

    # Same key with different payload -> 409
    replay_conflict = client.post(
        f"/api/v1/shipments/{sid}/tracking",
        headers=drv_a_headers,
        json={
            "event_type": "DELIVERY_FAILED",
            "event_timestamp": t_fail.isoformat(),
            "description": "Wrong address",
            "idempotency_key": "term-fail-key",
        },
    )
    assert replay_conflict.status_code == 409

    # Different driver -> 403
    assert (
        client.post(f"/api/v1/shipments/{sid}/tracking", headers=drv_b_headers, json=fail_payload).status_code
        == 403
    )

    # Normal shipment access remains restricted after assignment release -> 404
    assert client.get(f"/api/v1/shipments/{sid}", headers=drv_a_headers).status_code == 404

    # Resolve exception, retry, and reassign to Driver B
    exc_list = client.get(f"/api/v1/exceptions?shipment_id={sid}", headers=disp_headers).json()
    assert len(exc_list) == 1
    assert (
        client.post(
            f"/api/v1/exceptions/{exc_list[0]['id']}/resolve",
            headers=disp_headers,
            json={"resolution_notes": "Rescheduled"},
        ).status_code
        == 200
    )
    assert client.post(f"/api/v1/shipments/{sid}/retry", headers=disp_headers).status_code == 200

    other_driver = db_session.scalar(
        select(Driver).where(Driver.user_id == data["other_driver_user"].id)
    )
    assert other_driver is not None
    assert (
        client.post(
            f"/api/v1/shipments/{sid}/assign",
            headers=disp_headers,
            json={"driver_id": str(other_driver.id), "vehicle_id": str(data["vehicle"].id)},
        ).status_code
        == 200
    )

    # Old driver (Driver A) after reassignment -> 403 even with original terminal key
    assert (
        client.post(f"/api/v1/shipments/{sid}/tracking", headers=drv_a_headers, json=fail_payload).status_code
        == 403
    )
