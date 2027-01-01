from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.modules.audit.service import record_audit_log
from app.modules.auth.models import User, UserRole
from app.modules.fleet.models import (
    Driver,
    DriverEmploymentStatus,
    Vehicle,
    VehicleOperationalStatus,
)
from app.modules.fleet.schemas import (
    DriverCreateRequest,
    DriverUpdateRequest,
    VehicleCreateRequest,
    VehicleUpdateRequest,
)
from app.modules.shipments.models import Assignment


class FleetNotFoundError(Exception):
    """Raised when a driver, vehicle, or linked user does not exist in the organization."""


class FleetConflictError(Exception):
    """Raised on duplicate license/registration, user link conflict, or invalid state change."""


def _validate_linked_user(
    db: Session,
    organization_id: UUID,
    user_id: UUID,
    exclude_driver_id: UUID | None = None,
) -> None:
    user = db.scalar(
        select(User).where(
            User.id == user_id,
            User.organization_id == organization_id,
        )
    )
    if user is None:
        raise FleetNotFoundError("Linked user not found.")
    if user.role != UserRole.DRIVER:
        raise FleetConflictError("Linked user must have the DRIVER role.")
    if not user.is_active:
        raise FleetConflictError("Linked user account must be active.")

    existing_driver_stmt = select(Driver.id).where(
        Driver.organization_id == organization_id,
        Driver.user_id == user_id,
    )
    if exclude_driver_id is not None:
        existing_driver_stmt = existing_driver_stmt.where(Driver.id != exclude_driver_id)
    if db.scalar(existing_driver_stmt) is not None:
        raise FleetConflictError("This user is already linked to another driver.")


def create_driver(
    db: Session,
    organization_id: UUID,
    actor_user_id: UUID,
    payload: DriverCreateRequest,
) -> Driver:
    """Create a driver in the given organization."""
    if payload.user_id is not None:
        _validate_linked_user(db, organization_id, payload.user_id)

    driver = Driver(
        organization_id=organization_id,
        user_id=payload.user_id,
        full_name=payload.full_name.strip(),
        phone=payload.phone.strip() if payload.phone else None,
        license_number=payload.license_number,
        license_expiry_date=payload.license_expiry_date,
        employment_status=payload.employment_status,
    )
    db.add(driver)
    try:
        db.flush()
        record_audit_log(
            db,
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            action="DRIVER_CREATED",
            resource_type="DRIVER",
            resource_id=driver.id,
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise FleetConflictError(
            "A driver with this license number or linked user already exists."
        ) from exc
    db.refresh(driver)
    return driver


def list_linkable_driver_users(
    db: Session,
    organization_id: UUID,
    driver_id: UUID | None = None,
) -> list[User]:
    """Return active unlinked DRIVER users in the org, plus any user already linked to driver_id."""
    linked_user_subquery = select(Driver.user_id).where(
        Driver.organization_id == organization_id,
        Driver.user_id.is_not(None),
    )
    current_linked_user_id: UUID | None = None
    if driver_id is not None:
        driver = get_driver_by_id(db, organization_id, driver_id)
        current_linked_user_id = driver.user_id
        linked_user_subquery = linked_user_subquery.where(Driver.id != driver_id)

    eligibility = (
        (User.role == UserRole.DRIVER)
        & (User.is_active.is_(True))
        & (~User.id.in_(linked_user_subquery))
    )
    if current_linked_user_id is not None:
        eligibility = eligibility | (User.id == current_linked_user_id)

    stmt = (
        select(User)
        .where(User.organization_id == organization_id, eligibility)
        .order_by(User.full_name.asc(), User.email.asc())
    )
    return list(db.scalars(stmt).all())


def list_drivers(
    db: Session,
    organization_id: UUID,
    skip: int = 0,
    limit: int = 50,
    employment_status: DriverEmploymentStatus | None = None,
) -> list[Driver]:
    """List drivers scoped to the given organization."""
    stmt = select(Driver).where(Driver.organization_id == organization_id)
    if employment_status is not None:
        stmt = stmt.where(Driver.employment_status == employment_status)
    stmt = stmt.order_by(Driver.created_at.desc(), Driver.id.desc()).offset(skip).limit(limit)
    return list(db.scalars(stmt).all())


def get_driver_by_id(
    db: Session,
    organization_id: UUID,
    driver_id: UUID,
) -> Driver:
    """Retrieve a driver strictly within the given organization."""
    driver = db.scalar(
        select(Driver).where(
            Driver.id == driver_id,
            Driver.organization_id == organization_id,
        )
    )
    if driver is None:
        raise FleetNotFoundError("Driver not found.")
    return driver


def update_driver(
    db: Session,
    organization_id: UUID,
    actor_user_id: UUID,
    driver_id: UUID,
    payload: DriverUpdateRequest,
) -> Driver:
    """Update driver details within the given organization."""
    driver = db.scalar(
        select(Driver)
        .where(
            Driver.id == driver_id,
            Driver.organization_id == organization_id,
        )
        .with_for_update()
    )
    if driver is None:
        raise FleetNotFoundError("Driver not found.")
    updates = payload.model_dump(exclude_unset=True)

    if (
        driver.employment_status == DriverEmploymentStatus.TERMINATED
        and "employment_status" in updates
        and updates["employment_status"] is not None
        and updates["employment_status"] != DriverEmploymentStatus.TERMINATED
    ):
        raise FleetConflictError(
            "Terminated driver cannot transition to another employment status."
        )

    has_active_assignment = (
        db.scalar(
            select(Assignment.id).where(
                Assignment.organization_id == organization_id,
                Assignment.driver_id == driver.id,
                Assignment.released_at.is_(None),
            )
        )
        is not None
    )

    if (
        "employment_status" in updates
        and updates["employment_status"] is not None
        and updates["employment_status"] != DriverEmploymentStatus.ACTIVE
        and has_active_assignment
    ):
        raise FleetConflictError(
            "Cannot deactivate or change driver status from ACTIVE while assigned to an active shipment."
        )

    if (
        "user_id" in updates
        and updates["user_id"] != driver.user_id
        and has_active_assignment
    ):
        raise FleetConflictError(
            "Cannot unlink or change the driver's user account while assigned to an active shipment."
        )

    if "user_id" in updates and updates["user_id"] is not None:
        _validate_linked_user(
            db,
            organization_id,
            updates["user_id"],
            exclude_driver_id=driver.id,
        )

    for field, value in updates.items():
        if value is None and field in ("full_name", "license_number", "employment_status"):
            continue
        if isinstance(value, str) and field in ("full_name", "phone"):
            value = value.strip()
        setattr(driver, field, value)

    record_audit_log(
        db,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        action="DRIVER_UPDATED",
        resource_type="DRIVER",
        resource_id=driver.id,
        metadata={"updated_fields": sorted(updates.keys())},
    )
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise FleetConflictError(
            "A driver with this license number or linked user already exists."
        ) from exc
    db.refresh(driver)
    return driver


def deactivate_driver(
    db: Session,
    organization_id: UUID,
    actor_user_id: UUID,
    driver_id: UUID,
) -> Driver:
    """Soft-deactivate a driver by setting employment_status to INACTIVE."""
    driver = db.scalar(
        select(Driver)
        .where(
            Driver.id == driver_id,
            Driver.organization_id == organization_id,
        )
        .with_for_update()
    )
    if driver is None:
        raise FleetNotFoundError("Driver not found.")
    if driver.employment_status == DriverEmploymentStatus.TERMINATED:
        raise FleetConflictError("Terminated driver cannot be deactivated to INACTIVE.")
    if (
        db.scalar(
            select(Assignment.id).where(
                Assignment.organization_id == organization_id,
                Assignment.driver_id == driver.id,
                Assignment.released_at.is_(None),
            )
        )
        is not None
    ):
        raise FleetConflictError(
            "Cannot deactivate driver while assigned to an active shipment."
        )
    driver.employment_status = DriverEmploymentStatus.INACTIVE
    record_audit_log(
        db,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        action="DRIVER_DEACTIVATED",
        resource_type="DRIVER",
        resource_id=driver.id,
    )
    db.commit()
    db.refresh(driver)
    return driver


def create_vehicle(
    db: Session,
    organization_id: UUID,
    actor_user_id: UUID,
    payload: VehicleCreateRequest,
) -> Vehicle:
    """Create a vehicle in the given organization."""
    vehicle = Vehicle(
        organization_id=organization_id,
        registration_number=payload.registration_number,
        make=payload.make.strip() if payload.make else None,
        model=payload.model.strip() if payload.model else None,
        year=payload.year,
        capacity_kg=payload.capacity_kg,
        operational_status=payload.operational_status,
    )
    db.add(vehicle)
    try:
        db.flush()
        record_audit_log(
            db,
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            action="VEHICLE_CREATED",
            resource_type="VEHICLE",
            resource_id=vehicle.id,
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise FleetConflictError(
            "A vehicle with this registration number already exists."
        ) from exc
    db.refresh(vehicle)
    return vehicle


def list_vehicles(
    db: Session,
    organization_id: UUID,
    skip: int = 0,
    limit: int = 50,
    operational_status: VehicleOperationalStatus | None = None,
) -> list[Vehicle]:
    """List vehicles scoped to the given organization."""
    stmt = select(Vehicle).where(Vehicle.organization_id == organization_id)
    if operational_status is not None:
        stmt = stmt.where(Vehicle.operational_status == operational_status)
    stmt = stmt.order_by(Vehicle.created_at.desc(), Vehicle.id.desc()).offset(skip).limit(limit)
    return list(db.scalars(stmt).all())


def get_vehicle_by_id(
    db: Session,
    organization_id: UUID,
    vehicle_id: UUID,
) -> Vehicle:
    """Retrieve a vehicle strictly within the given organization."""
    vehicle = db.scalar(
        select(Vehicle).where(
            Vehicle.id == vehicle_id,
            Vehicle.organization_id == organization_id,
        )
    )
    if vehicle is None:
        raise FleetNotFoundError("Vehicle not found.")
    return vehicle


def update_vehicle(
    db: Session,
    organization_id: UUID,
    actor_user_id: UUID,
    vehicle_id: UUID,
    payload: VehicleUpdateRequest,
) -> Vehicle:
    """Update vehicle details within the given organization."""
    vehicle = db.scalar(
        select(Vehicle)
        .where(
            Vehicle.id == vehicle_id,
            Vehicle.organization_id == organization_id,
        )
        .with_for_update()
    )
    if vehicle is None:
        raise FleetNotFoundError("Vehicle not found.")
    updates = payload.model_dump(exclude_unset=True)

    if (
        "operational_status" in updates
        and updates["operational_status"] is not None
        and updates["operational_status"] != VehicleOperationalStatus.ACTIVE
        and db.scalar(
            select(Assignment.id).where(
                Assignment.organization_id == organization_id,
                Assignment.vehicle_id == vehicle.id,
                Assignment.released_at.is_(None),
            )
        )
        is not None
    ):
        raise FleetConflictError(
            "Cannot change vehicle status from ACTIVE while assigned to an active shipment."
        )

    for field, value in updates.items():
        if value is None and field in ("registration_number", "operational_status"):
            continue
        if isinstance(value, str) and field in ("make", "model"):
            value = value.strip()
        setattr(vehicle, field, value)

    record_audit_log(
        db,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        action="VEHICLE_UPDATED",
        resource_type="VEHICLE",
        resource_id=vehicle.id,
        metadata={"updated_fields": sorted(updates.keys())},
    )
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise FleetConflictError(
            "A vehicle with this registration number already exists."
        ) from exc
    db.refresh(vehicle)
    return vehicle


def deactivate_vehicle(
    db: Session,
    organization_id: UUID,
    actor_user_id: UUID,
    vehicle_id: UUID,
) -> Vehicle:
    """Soft-deactivate a vehicle by setting operational_status to OUT_OF_SERVICE."""
    vehicle = db.scalar(
        select(Vehicle)
        .where(
            Vehicle.id == vehicle_id,
            Vehicle.organization_id == organization_id,
        )
        .with_for_update()
    )
    if vehicle is None:
        raise FleetNotFoundError("Vehicle not found.")
    if (
        db.scalar(
            select(Assignment.id).where(
                Assignment.organization_id == organization_id,
                Assignment.vehicle_id == vehicle.id,
                Assignment.released_at.is_(None),
            )
        )
        is not None
    ):
        raise FleetConflictError(
            "Cannot deactivate vehicle while assigned to an active shipment."
        )
    vehicle.operational_status = VehicleOperationalStatus.OUT_OF_SERVICE
    record_audit_log(
        db,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        action="VEHICLE_DEACTIVATED",
        resource_type="VEHICLE",
        resource_id=vehicle.id,
    )
    db.commit()
    db.refresh(vehicle)
    return vehicle
