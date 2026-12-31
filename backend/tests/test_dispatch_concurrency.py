import threading
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.modules.auth.models import Organization, User, UserRole
from app.modules.customers.models import Customer
from app.modules.fleet.models import (
    Driver,
    DriverEmploymentStatus,
    Vehicle,
    VehicleOperationalStatus,
)
from app.modules.shipments import service as shipment_service
from app.modules.shipments.models import Assignment, Shipment, ShipmentStatus
from app.modules.shipments.schemas import DispatchRequest


def _run_concurrent_dispatch(
    test_engine,
    org_id,
    actor_id,
    calls: list[tuple],
) -> list[str]:
    """Execute two dispatch_shipment calls concurrently using separate SQLAlchemy sessions."""
    SessionFactory = sessionmaker(bind=test_engine, autocommit=False, autoflush=False, class_=Session)
    barrier = threading.Barrier(len(calls))

    def worker(shipment_id, driver_id, vehicle_id) -> str:
        session = SessionFactory()
        try:
            barrier.wait(timeout=10)
            shipment_service.dispatch_shipment(
                session,
                organization_id=org_id,
                actor_user_id=actor_id,
                shipment_id=shipment_id,
                payload=DispatchRequest(driver_id=driver_id, vehicle_id=vehicle_id),
            )
            return "SUCCESS"
        except shipment_service.ShipmentConflictError:
            return "CONFLICT"
        finally:
            session.close()

    with ThreadPoolExecutor(max_workers=len(calls)) as pool:
        futures = [pool.submit(worker, s, d, v) for s, d, v in calls]
        return [f.result() for f in futures]


def test_concurrent_dispatch_same_driver_allows_only_one(test_engine, db_session: Session) -> None:
    org = Organization(name="Concurrent Org", is_active=True)
    db_session.add(org)
    db_session.flush()
    admin = User(
        organization_id=org.id,
        full_name="Admin",
        email="conc1@org.com",
        password_hash="hash",
        role=UserRole.ADMIN,
    )
    cust = Customer(organization_id=org.id, company_name="Cust", is_active=True)
    drv = Driver(
        organization_id=org.id,
        full_name="Shared Driver",
        license_number="DL-CONC-1",
        employment_status=DriverEmploymentStatus.ACTIVE,
    )
    v1 = Vehicle(
        organization_id=org.id,
        registration_number="V-CONC-1",
        operational_status=VehicleOperationalStatus.ACTIVE,
    )
    v2 = Vehicle(
        organization_id=org.id,
        registration_number="V-CONC-2",
        operational_status=VehicleOperationalStatus.ACTIVE,
    )
    db_session.add_all([admin, cust, drv, v1, v2])
    db_session.flush()

    s1 = Shipment(
        organization_id=org.id,
        customer_id=cust.id,
        reference_number="CONC-S1",
        origin_address="A",
        destination_address="B",
        status=ShipmentStatus.READY_FOR_DISPATCH,
    )
    s2 = Shipment(
        organization_id=org.id,
        customer_id=cust.id,
        reference_number="CONC-S2",
        origin_address="A",
        destination_address="B",
        status=ShipmentStatus.READY_FOR_DISPATCH,
    )
    db_session.add_all([s1, s2])
    db_session.commit()

    results = _run_concurrent_dispatch(
        test_engine,
        org.id,
        admin.id,
        [(s1.id, drv.id, v1.id), (s2.id, drv.id, v2.id)],
    )
    assert sorted(results) == ["CONFLICT", "SUCCESS"]

    db_session.expire_all()
    active_for_driver = db_session.scalars(
        select(Assignment).where(
            Assignment.driver_id == drv.id,
            Assignment.released_at.is_(None),
        )
    ).all()
    assert len(active_for_driver) == 1


def test_concurrent_dispatch_same_vehicle_allows_only_one(test_engine, db_session: Session) -> None:
    org = Organization(name="Concurrent Org V", is_active=True)
    db_session.add(org)
    db_session.flush()
    admin = User(
        organization_id=org.id,
        full_name="Admin",
        email="conc2@org.com",
        password_hash="hash",
        role=UserRole.ADMIN,
    )
    cust = Customer(organization_id=org.id, company_name="Cust", is_active=True)
    d1 = Driver(
        organization_id=org.id,
        full_name="Driver 1",
        license_number="DL-V1",
        employment_status=DriverEmploymentStatus.ACTIVE,
    )
    d2 = Driver(
        organization_id=org.id,
        full_name="Driver 2",
        license_number="DL-V2",
        employment_status=DriverEmploymentStatus.ACTIVE,
    )
    veh = Vehicle(
        organization_id=org.id,
        registration_number="V-SHARED",
        operational_status=VehicleOperationalStatus.ACTIVE,
    )
    db_session.add_all([admin, cust, d1, d2, veh])
    db_session.flush()

    s1 = Shipment(
        organization_id=org.id,
        customer_id=cust.id,
        reference_number="CONC-VS1",
        origin_address="A",
        destination_address="B",
        status=ShipmentStatus.READY_FOR_DISPATCH,
    )
    s2 = Shipment(
        organization_id=org.id,
        customer_id=cust.id,
        reference_number="CONC-VS2",
        origin_address="A",
        destination_address="B",
        status=ShipmentStatus.READY_FOR_DISPATCH,
    )
    db_session.add_all([s1, s2])
    db_session.commit()

    results = _run_concurrent_dispatch(
        test_engine,
        org.id,
        admin.id,
        [(s1.id, d1.id, veh.id), (s2.id, d2.id, veh.id)],
    )
    assert sorted(results) == ["CONFLICT", "SUCCESS"]

    db_session.expire_all()
    active_for_vehicle = db_session.scalars(
        select(Assignment).where(
            Assignment.vehicle_id == veh.id,
            Assignment.released_at.is_(None),
        )
    ).all()
    assert len(active_for_vehicle) == 1


def test_concurrent_dispatch_same_shipment_allows_only_one(test_engine, db_session: Session) -> None:
    org = Organization(name="Concurrent Org S", is_active=True)
    db_session.add(org)
    db_session.flush()
    admin = User(
        organization_id=org.id,
        full_name="Admin",
        email="conc3@org.com",
        password_hash="hash",
        role=UserRole.ADMIN,
    )
    cust = Customer(organization_id=org.id, company_name="Cust", is_active=True)
    d1 = Driver(
        organization_id=org.id,
        full_name="Driver 1",
        license_number="DL-S1",
        employment_status=DriverEmploymentStatus.ACTIVE,
    )
    d2 = Driver(
        organization_id=org.id,
        full_name="Driver 2",
        license_number="DL-S2",
        employment_status=DriverEmploymentStatus.ACTIVE,
    )
    v1 = Vehicle(
        organization_id=org.id,
        registration_number="V-S1",
        operational_status=VehicleOperationalStatus.ACTIVE,
    )
    v2 = Vehicle(
        organization_id=org.id,
        registration_number="V-S2",
        operational_status=VehicleOperationalStatus.ACTIVE,
    )
    db_session.add_all([admin, cust, d1, d2, v1, v2])
    db_session.flush()

    s = Shipment(
        organization_id=org.id,
        customer_id=cust.id,
        reference_number="CONC-SAME-S",
        origin_address="A",
        destination_address="B",
        status=ShipmentStatus.READY_FOR_DISPATCH,
    )
    db_session.add(s)
    db_session.commit()

    results = _run_concurrent_dispatch(
        test_engine,
        org.id,
        admin.id,
        [(s.id, d1.id, v1.id), (s.id, d2.id, v2.id)],
    )
    assert sorted(results) == ["CONFLICT", "SUCCESS"]

    db_session.expire_all()
    active_for_shipment = db_session.scalars(
        select(Assignment).where(
            Assignment.shipment_id == s.id,
            Assignment.released_at.is_(None),
        )
    ).all()
    assert len(active_for_shipment) == 1
