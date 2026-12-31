from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.modules.audit.service import record_audit_log
from app.modules.auth.models import User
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
    user_exists = db.scalar(
        select(User.id).where(
            User.id == user_id,
            User.organization_id == organization_id,
        )
    )
    if user_exists is None:
        raise FleetNotFoundError("Linked user not found.")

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
    stmt = stmt.order_by(Driver.created_at.asc()).offset(skip).limit(limit)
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
    driver = get_driver_by_id(db, organization_id, driver_id)
    updates = payload.model_dump(exclude_unset=True)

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
    driver = get_driver_by_id(db, organization_id, driver_id)
    if driver.employment_status == DriverEmploymentStatus.TERMINATED:
        raise FleetConflictError("Terminated driver cannot be deactivated to INACTIVE.")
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
    stmt = stmt.order_by(Vehicle.created_at.asc()).offset(skip).limit(limit)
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
    vehicle = get_vehicle_by_id(db, organization_id, vehicle_id)
    updates = payload.model_dump(exclude_unset=True)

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
    vehicle = get_vehicle_by_id(db, organization_id, vehicle_id)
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
