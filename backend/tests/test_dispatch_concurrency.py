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
    drv_user = User(
        organization_id=org.id,
        full_name="Shared Driver User",
        email="drv_conc1@org.com",
        password_hash="hash",
        role=UserRole.DRIVER,
        is_active=True,
    )
    db_session.add(drv_user)
    db_session.flush()
    drv = Driver(
        organization_id=org.id,
        user_id=drv_user.id,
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
    du1 = User(organization_id=org.id, full_name="DU1", email="du1_v@org.com", password_hash="hash", role=UserRole.DRIVER, is_active=True)
    du2 = User(organization_id=org.id, full_name="DU2", email="du2_v@org.com", password_hash="hash", role=UserRole.DRIVER, is_active=True)
    db_session.add_all([du1, du2])
    db_session.flush()
    d1 = Driver(
        organization_id=org.id,
        user_id=du1.id,
        full_name="Driver 1",
        license_number="DL-V1",
        employment_status=DriverEmploymentStatus.ACTIVE,
    )
    d2 = Driver(
        organization_id=org.id,
        user_id=du2.id,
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
    du1 = User(organization_id=org.id, full_name="DU1", email="du1_s@org.com", password_hash="hash", role=UserRole.DRIVER, is_active=True)
    du2 = User(organization_id=org.id, full_name="DU2", email="du2_s@org.com", password_hash="hash", role=UserRole.DRIVER, is_active=True)
    db_session.add_all([du1, du2])
    db_session.flush()
    d1 = Driver(
        organization_id=org.id,
        user_id=du1.id,
        full_name="Driver 1",
        license_number="DL-S1",
        employment_status=DriverEmploymentStatus.ACTIVE,
    )
    d2 = Driver(
        organization_id=org.id,
        user_id=du2.id,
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


def test_concurrent_dispatch_vs_deactivation_preserves_invariants(
    test_engine, db_session: Session
) -> None:
    from app.modules.auth import service as auth_service
    from app.modules.fleet import service as fleet_service

    org = Organization(name="Conc Deact Org", is_active=True)
    db_session.add(org)
    db_session.flush()
    admin = User(
        organization_id=org.id,
        full_name="Admin",
        email="conc_deact@org.com",
        password_hash="hash",
        role=UserRole.ADMIN,
    )
    cust = Customer(organization_id=org.id, company_name="Cust", is_active=True)
    db_session.add_all([admin, cust])
    db_session.flush()

    org_id = org.id
    admin_id = admin.id
    cust_id = cust.id

    SessionFactory = sessionmaker(bind=test_engine, autocommit=False, autoflush=False, class_=Session)

    for target_kind in ("driver", "vehicle", "user"):
        drv_user = User(
            organization_id=org_id,
            full_name=f"Drv {target_kind}",
            email=f"drv_{target_kind}@org.com",
            password_hash="hash",
            role=UserRole.DRIVER,
            is_active=True,
        )
        db_session.add(drv_user)
        db_session.flush()
        drv = Driver(
            organization_id=org_id,
            user_id=drv_user.id,
            full_name=f"Driver {target_kind}",
            license_number=f"DL-CD-{target_kind}",
            employment_status=DriverEmploymentStatus.ACTIVE,
        )
        veh = Vehicle(
            organization_id=org_id,
            registration_number=f"V-CD-{target_kind}",
            operational_status=VehicleOperationalStatus.ACTIVE,
        )
        db_session.add_all([drv, veh])
        db_session.flush()
        shp = Shipment(
            organization_id=org_id,
            customer_id=cust_id,
            reference_number=f"SHP-CD-{target_kind}",
            origin_address="A",
            destination_address="B",
            status=ShipmentStatus.READY_FOR_DISPATCH,
        )
        db_session.add(shp)
        db_session.commit()

        drv_user_id = drv_user.id
        drv_id = drv.id
        veh_id = veh.id
        shp_id = shp.id

        barrier = threading.Barrier(2)

        def dispatch_worker() -> str:
            session = SessionFactory()
            try:
                barrier.wait(timeout=10)
                shipment_service.dispatch_shipment(
                    session,
                    organization_id=org_id,
                    actor_user_id=admin_id,
                    shipment_id=shp_id,
                    payload=DispatchRequest(driver_id=drv_id, vehicle_id=veh_id),
                )
                return "DISPATCHED"
            except shipment_service.ShipmentConflictError:
                return "DISPATCH_CONFLICT"
            finally:
                session.close()

        def deactivate_worker() -> str:
            session = SessionFactory()
            try:
                barrier.wait(timeout=10)
                if target_kind == "driver":
                    fleet_service.deactivate_driver(session, org_id, admin_id, drv_id)
                elif target_kind == "vehicle":
                    fleet_service.deactivate_vehicle(session, org_id, admin_id, veh_id)
                else:
                    auth_service.deactivate_user(session, org_id, drv_user_id, admin_id)
                return "DEACTIVATED"
            except (fleet_service.FleetConflictError, auth_service.UserConflictError):
                return "DEACT_CONFLICT"
            finally:
                session.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            f_disp = pool.submit(dispatch_worker)
            f_deact = pool.submit(deactivate_worker)
            disp_res = f_disp.result()
            deact_res = f_deact.result()

        assert {disp_res, deact_res} in (
            {"DISPATCHED", "DEACT_CONFLICT"},
            {"DISPATCH_CONFLICT", "DEACTIVATED"},
        )

        db_session.expire_all()
        active_asn = db_session.scalar(
            select(Assignment).where(
                Assignment.shipment_id == shp_id,
                Assignment.released_at.is_(None),
            )
        )
        drv_row = db_session.scalar(select(Driver).where(Driver.id == drv_id))
        veh_row = db_session.scalar(select(Vehicle).where(Vehicle.id == veh_id))
        usr_row = db_session.scalar(select(User).where(User.id == drv_user_id))
        if disp_res == "DISPATCHED":
            assert active_asn is not None
            assert drv_row.employment_status == DriverEmploymentStatus.ACTIVE
            assert veh_row.operational_status == VehicleOperationalStatus.ACTIVE
            assert usr_row.is_active is True
        else:
            assert active_asn is None


def test_concurrent_dispatch_vs_driver_unlink_preserves_invariants(
    test_engine, db_session: Session
) -> None:
    from app.modules.fleet import service as fleet_service
    from app.modules.fleet.schemas import DriverUpdateRequest

    org = Organization(name="Conc Unlink Org", is_active=True)
    db_session.add(org)
    db_session.flush()
    admin = User(
        organization_id=org.id,
        full_name="Admin",
        email="conc_unlink@org.com",
        password_hash="hash",
        role=UserRole.ADMIN,
    )
    cust = Customer(organization_id=org.id, company_name="Cust", is_active=True)
    drv_user = User(
        organization_id=org.id,
        full_name="Drv Unlink",
        email="drv_unlink@org.com",
        password_hash="hash",
        role=UserRole.DRIVER,
        is_active=True,
    )
    db_session.add_all([admin, cust, drv_user])
    db_session.flush()
    drv = Driver(
        organization_id=org.id,
        user_id=drv_user.id,
        full_name="Driver Unlink",
        license_number="DL-CD-UNLINK",
        employment_status=DriverEmploymentStatus.ACTIVE,
    )
    veh = Vehicle(
        organization_id=org.id,
        registration_number="V-CD-UNLINK",
        operational_status=VehicleOperationalStatus.ACTIVE,
    )
    db_session.add_all([drv, veh])
    db_session.flush()
    shp = Shipment(
        organization_id=org.id,
        customer_id=cust.id,
        reference_number="SHP-CD-UNLINK",
        origin_address="A",
        destination_address="B",
        status=ShipmentStatus.READY_FOR_DISPATCH,
    )
    db_session.add(shp)
    db_session.commit()

    org_id = org.id
    admin_id = admin.id
    drv_id = drv.id
    veh_id = veh.id
    shp_id = shp.id
    drv_user_id = drv_user.id

    SessionFactory = sessionmaker(bind=test_engine, autocommit=False, autoflush=False, class_=Session)
    barrier = threading.Barrier(2)

    def dispatch_worker() -> str:
        session = SessionFactory()
        try:
            barrier.wait(timeout=10)
            shipment_service.dispatch_shipment(
                session,
                organization_id=org_id,
                actor_user_id=admin_id,
                shipment_id=shp_id,
                payload=DispatchRequest(driver_id=drv_id, vehicle_id=veh_id),
            )
            return "DISPATCHED"
        except shipment_service.ShipmentConflictError:
            return "DISPATCH_CONFLICT"
        finally:
            session.close()

    def unlink_worker() -> str:
        session = SessionFactory()
        try:
            barrier.wait(timeout=10)
            fleet_service.update_driver(
                session,
                organization_id=org_id,
                actor_user_id=admin_id,
                driver_id=drv_id,
                payload=DriverUpdateRequest(user_id=None),
            )
            return "UNLINKED"
        except fleet_service.FleetConflictError:
            return "UNLINK_CONFLICT"
        finally:
            session.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        f_disp = pool.submit(dispatch_worker)
        f_unlink = pool.submit(unlink_worker)
        disp_res = f_disp.result()
        unlink_res = f_unlink.result()

    assert {disp_res, unlink_res} in (
        {"DISPATCHED", "UNLINK_CONFLICT"},
        {"DISPATCH_CONFLICT", "UNLINKED"},
    )

    db_session.expire_all()
    active_asn = db_session.scalar(
        select(Assignment).where(
            Assignment.shipment_id == shp_id,
            Assignment.released_at.is_(None),
        )
    )
    drv_row = db_session.scalar(select(Driver).where(Driver.id == drv_id))
    if disp_res == "DISPATCHED":
        assert active_asn is not None
        assert drv_row.user_id == drv_user_id
    else:
        assert active_asn is None
        assert drv_row.user_id is None
