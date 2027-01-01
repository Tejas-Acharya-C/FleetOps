import hashlib
import json
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.modules.audit.service import record_audit_log
from app.modules.auth.models import User, UserRole, utc_now
from app.modules.customers.models import Customer
from app.modules.fleet.models import (
    Driver,
    DriverEmploymentStatus,
    Vehicle,
    VehicleOperationalStatus,
)
from app.modules.shipments.models import (
    Assignment,
    ExceptionStatus,
    Shipment,
    ShipmentEvent,
    ShipmentException,
    ShipmentStatus,
)
from app.modules.shipments.schemas import (
    DispatchRequest,
    ShipmentCreateRequest,
    ShipmentUpdateRequest,
    TrackingEventType,
    TrackingSubmissionRequest,
)


class ShipmentNotFoundError(Exception):
    """Raised when a shipment or related organization-scoped resource is not found."""


class ShipmentConflictError(Exception):
    """Raised on duplicate reference, invalid transition, capacity, or assignment conflict."""


class ShipmentForbiddenError(Exception):
    """Raised when an authenticated driver lacks assignment access for tracking."""


class ShipmentValidationError(Exception):
    """Raised on domain validation failures (e.g. missing failure reason)."""


def _get_driver_id_for_user(
    db: Session,
    organization_id: UUID,
    user_id: UUID,
) -> UUID | None:
    return db.scalar(
        select(Driver.id).where(
            Driver.organization_id == organization_id,
            Driver.user_id == user_id,
        )
    )


def _record_event(
    db: Session,
    *,
    organization_id: UUID,
    shipment_id: UUID,
    event_type: str,
    performed_by_user_id: UUID,
    description: str | None = None,
    event_timestamp: datetime | None = None,
    idempotency_key: str | None = None,
    payload_hash: str | None = None,
) -> ShipmentEvent:
    server_now = utc_now()
    event = ShipmentEvent(
        organization_id=organization_id,
        shipment_id=shipment_id,
        event_type=event_type,
        event_timestamp=(
            event_timestamp.astimezone(UTC) if event_timestamp is not None else server_now
        ),
        received_at=server_now,
        performed_by_user_id=performed_by_user_id,
        description=description,
        idempotency_key=idempotency_key,
        payload_hash=payload_hash,
    )
    db.add(event)
    return event


def _compute_tracking_payload_hash(
    shipment_id: UUID,
    payload: TrackingSubmissionRequest,
) -> str:
    """Build a deterministic SHA-256 hash of normalized tracking payload fields."""
    normalized_desc = (
        payload.description.strip()
        if payload.description is not None and payload.description.strip()
        else None
    )
    canonical = json.dumps(
        {
            "shipment_id": str(shipment_id),
            "event_type": payload.event_type.value,
            "event_timestamp": payload.event_timestamp.astimezone(UTC).isoformat(),
            "description": normalized_desc,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def create_shipment(
    db: Session,
    organization_id: UUID,
    actor_user_id: UUID,
    payload: ShipmentCreateRequest,
) -> Shipment:
    """Create a shipment in CREATED status and record its initial CREATED event."""
    customer = db.scalar(
        select(Customer).where(
            Customer.id == payload.customer_id,
            Customer.organization_id == organization_id,
        )
    )
    if customer is None:
        raise ShipmentNotFoundError("Customer not found.")
    if not customer.is_active:
        raise ShipmentConflictError("Cannot create a shipment for an inactive customer.")

    shipment = Shipment(
        organization_id=organization_id,
        customer_id=customer.id,
        reference_number=payload.reference_number,
        description=payload.description.strip() if payload.description else None,
        origin_address=payload.origin_address.strip(),
        destination_address=payload.destination_address.strip(),
        weight_kg=payload.weight_kg,
        status=ShipmentStatus.CREATED,
    )
    db.add(shipment)
    try:
        db.flush()
        _record_event(
            db,
            organization_id=organization_id,
            shipment_id=shipment.id,
            event_type=ShipmentStatus.CREATED.value,
            performed_by_user_id=actor_user_id,
            description="Shipment created.",
        )
        record_audit_log(
            db,
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            action="SHIPMENT_CREATED",
            resource_type="SHIPMENT",
            resource_id=shipment.id,
            metadata={"reference_number": shipment.reference_number},
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        constraint_name = getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
        if constraint_name == "uq_shipments_organization_reference_number":
            raise ShipmentConflictError(
                "A shipment with this reference number already exists."
            ) from exc
        raise
    except Exception:
        db.rollback()
        raise
    db.refresh(shipment)
    return shipment


def list_shipments(
    db: Session,
    current_user: User,
    skip: int = 0,
    limit: int = 50,
    status_filter: ShipmentStatus | None = None,
    customer_id: UUID | None = None,
    reference_number: str | None = None,
) -> list[Shipment]:
    """List shipments scoped to organization (and active assignment for DRIVER)."""
    stmt = select(Shipment).where(Shipment.organization_id == current_user.organization_id)

    if current_user.role == UserRole.DRIVER:
        driver_id = _get_driver_id_for_user(
            db, current_user.organization_id, current_user.id
        )
        if driver_id is None:
            return []
        stmt = stmt.join(
            Assignment,
            (Assignment.shipment_id == Shipment.id)
            & (Assignment.organization_id == Shipment.organization_id)
            & (Assignment.released_at.is_(None)),
        ).where(Assignment.driver_id == driver_id)

    if status_filter is not None:
        stmt = stmt.where(Shipment.status == status_filter)
    if customer_id is not None:
        stmt = stmt.where(Shipment.customer_id == customer_id)
    if reference_number:
        stmt = stmt.where(
            Shipment.reference_number.ilike(f"%{reference_number.strip().upper()}%")
        )

    stmt = stmt.order_by(Shipment.created_at.desc(), Shipment.id.desc()).offset(skip).limit(limit)
    return list(db.scalars(stmt).all())


def get_shipment_for_user(
    db: Session,
    current_user: User,
    shipment_id: UUID,
) -> Shipment:
    """Retrieve a shipment scoped to organization (and active assignment for DRIVER)."""
    stmt = select(Shipment).where(
        Shipment.id == shipment_id,
        Shipment.organization_id == current_user.organization_id,
    )
    if current_user.role == UserRole.DRIVER:
        driver_id = _get_driver_id_for_user(
            db, current_user.organization_id, current_user.id
        )
        if driver_id is None:
            raise ShipmentNotFoundError("Shipment not found.")
        stmt = stmt.join(
            Assignment,
            (Assignment.shipment_id == Shipment.id)
            & (Assignment.organization_id == Shipment.organization_id)
            & (Assignment.released_at.is_(None)),
        ).where(Assignment.driver_id == driver_id)

    shipment = db.scalar(stmt)
    if shipment is None:
        raise ShipmentNotFoundError("Shipment not found.")
    return shipment


def update_shipment(
    db: Session,
    organization_id: UUID,
    actor_user_id: UUID,
    shipment_id: UUID,
    payload: ShipmentUpdateRequest,
) -> Shipment:
    """Update permitted shipment details while preserving lifecycle and capacity invariants."""
    shipment = db.scalar(
        select(Shipment)
        .where(
            Shipment.id == shipment_id,
            Shipment.organization_id == organization_id,
        )
        .with_for_update()
    )
    if shipment is None:
        raise ShipmentNotFoundError("Shipment not found.")

    if shipment.status not in (
        ShipmentStatus.CREATED,
        ShipmentStatus.READY_FOR_DISPATCH,
        ShipmentStatus.ASSIGNED,
    ):
        raise ShipmentConflictError(
            f"Shipment in status {shipment.status.value} cannot be edited."
        )

    updates = payload.model_dump(exclude_unset=True)

    if shipment.status == ShipmentStatus.ASSIGNED and "weight_kg" in updates:
        if updates["weight_kg"] is None:
            raise ShipmentConflictError(
                "Cannot clear shipment weight while the shipment is actively assigned."
            )
        active_assignment = db.scalar(
            select(Assignment)
            .where(
                Assignment.shipment_id == shipment.id,
                Assignment.organization_id == organization_id,
                Assignment.released_at.is_(None),
            )
            .with_for_update()
        )
        if active_assignment is not None:
            vehicle = db.scalar(
                select(Vehicle)
                .where(
                    Vehicle.id == active_assignment.vehicle_id,
                    Vehicle.organization_id == organization_id,
                )
                .with_for_update()
            )
            if (
                vehicle is not None
                and vehicle.capacity_kg is not None
                and updates["weight_kg"] > vehicle.capacity_kg
            ):
                raise ShipmentConflictError(
                    "Updated shipment weight exceeds the assigned vehicle capacity."
                )

    for field, value in updates.items():
        if value is None and field in ("origin_address", "destination_address"):
            continue
        if isinstance(value, str):
            value = value.strip()
        setattr(shipment, field, value)

    record_audit_log(
        db,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        action="SHIPMENT_UPDATED",
        resource_type="SHIPMENT",
        resource_id=shipment.id,
        metadata={"updated_fields": sorted(updates.keys())},
    )
    db.commit()
    db.refresh(shipment)
    return shipment


def mark_ready_for_dispatch(
    db: Session,
    organization_id: UUID,
    actor_user_id: UUID,
    shipment_id: UUID,
) -> Shipment:
    """Transition a CREATED shipment to READY_FOR_DISPATCH."""
    shipment = db.scalar(
        select(Shipment)
        .where(
            Shipment.id == shipment_id,
            Shipment.organization_id == organization_id,
        )
        .with_for_update()
    )
    if shipment is None:
        raise ShipmentNotFoundError("Shipment not found.")
    if shipment.status != ShipmentStatus.CREATED:
        raise ShipmentConflictError(
            f"Cannot mark shipment READY_FOR_DISPATCH from status {shipment.status.value}."
        )

    shipment.status = ShipmentStatus.READY_FOR_DISPATCH
    _record_event(
        db,
        organization_id=organization_id,
        shipment_id=shipment.id,
        event_type=ShipmentStatus.READY_FOR_DISPATCH.value,
        performed_by_user_id=actor_user_id,
        description="Shipment marked ready for dispatch.",
    )
    record_audit_log(
        db,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        action="SHIPMENT_READY_FOR_DISPATCH",
        resource_type="SHIPMENT",
        resource_id=shipment.id,
    )
    db.commit()
    db.refresh(shipment)
    return shipment


def dispatch_shipment(
    db: Session,
    organization_id: UUID,
    actor_user_id: UUID,
    shipment_id: UUID,
    payload: DispatchRequest,
) -> Assignment:
    """Atomically assign one driver and one vehicle to a READY_FOR_DISPATCH shipment.

    Locks shipment, driver, and vehicle in consistent order using SELECT ... FOR UPDATE.
    """
    try:
        # 1. Lock target shipment
        shipment = db.scalar(
            select(Shipment)
            .where(
                Shipment.id == shipment_id,
                Shipment.organization_id == organization_id,
            )
            .with_for_update()
        )
        if shipment is None:
            raise ShipmentNotFoundError("Shipment not found.")
        if shipment.status != ShipmentStatus.READY_FOR_DISPATCH:
            raise ShipmentConflictError(
                f"Shipment in status {shipment.status.value} cannot be dispatched."
            )

        # 2. Lock driver
        driver = db.scalar(
            select(Driver)
            .where(
                Driver.id == payload.driver_id,
                Driver.organization_id == organization_id,
            )
            .with_for_update()
        )
        if driver is None:
            raise ShipmentNotFoundError("Driver not found.")

        # 3. Lock vehicle
        vehicle = db.scalar(
            select(Vehicle)
            .where(
                Vehicle.id == payload.vehicle_id,
                Vehicle.organization_id == organization_id,
            )
            .with_for_update()
        )
        if vehicle is None:
            raise ShipmentNotFoundError("Vehicle not found.")

        # 4. Validate eligibility
        if driver.employment_status != DriverEmploymentStatus.ACTIVE:
            raise ShipmentConflictError("Driver is not operationally ACTIVE for dispatch.")
        if driver.user_id is None:
            raise ShipmentConflictError(
                "Driver must be linked to an active DRIVER user account before dispatch."
            )
        linked_user = db.scalar(
            select(User)
            .where(
                User.id == driver.user_id,
                User.organization_id == organization_id,
            )
            .with_for_update()
        )
        if (
            linked_user is None
            or not linked_user.is_active
            or linked_user.role != UserRole.DRIVER
        ):
            raise ShipmentConflictError(
                "Driver's linked user account must be an active DRIVER account."
            )
        if vehicle.operational_status != VehicleOperationalStatus.ACTIVE:
            raise ShipmentConflictError("Vehicle is not operationally ACTIVE for dispatch.")

        # 5. Validate availability (no active assignments)
        if (
            db.scalar(
                select(Assignment.id).where(
                    Assignment.shipment_id == shipment.id,
                    Assignment.released_at.is_(None),
                )
            )
            is not None
        ):
            raise ShipmentConflictError("Shipment already has an active assignment.")
        if (
            db.scalar(
                select(Assignment.id).where(
                    Assignment.driver_id == driver.id,
                    Assignment.released_at.is_(None),
                )
            )
            is not None
        ):
            raise ShipmentConflictError("Driver already has an active assignment.")
        if (
            db.scalar(
                select(Assignment.id).where(
                    Assignment.vehicle_id == vehicle.id,
                    Assignment.released_at.is_(None),
                )
            )
            is not None
        ):
            raise ShipmentConflictError("Vehicle already has an active assignment.")

        # 6. Validate capacity when both values are present
        if (
            shipment.weight_kg is not None
            and vehicle.capacity_kg is not None
            and shipment.weight_kg > vehicle.capacity_kg
        ):
            raise ShipmentConflictError(
                "Shipment weight exceeds the selected vehicle capacity."
            )

        # 7. Create assignment, update shipment status, and log event atomically
        assignment = Assignment(
            organization_id=organization_id,
            shipment_id=shipment.id,
            driver_id=driver.id,
            vehicle_id=vehicle.id,
            assigned_at=utc_now(),
        )
        db.add(assignment)
        shipment.status = ShipmentStatus.ASSIGNED
        _record_event(
            db,
            organization_id=organization_id,
            shipment_id=shipment.id,
            event_type=ShipmentStatus.ASSIGNED.value,
            performed_by_user_id=actor_user_id,
            description="Driver and vehicle assigned to shipment.",
        )

        db.flush()
        record_audit_log(
            db,
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            action="SHIPMENT_ASSIGNED",
            resource_type="SHIPMENT",
            resource_id=shipment.id,
            metadata={
                "assignment_id": str(assignment.id),
                "driver_id": str(driver.id),
                "vehicle_id": str(vehicle.id),
            },
        )
        db.commit()
        db.refresh(assignment)
        return assignment
    except IntegrityError as exc:
        db.rollback()
        raise ShipmentConflictError(
            "Concurrent assignment conflict: shipment, driver, or vehicle is already assigned."
        ) from exc
    except Exception:
        db.rollback()
        raise


def release_assignment(
    db: Session,
    organization_id: UUID,
    actor_user_id: UUID,
    shipment_id: UUID,
    reason: str | None = None,
) -> Shipment:
    """Release an active assignment and return the shipment to READY_FOR_DISPATCH."""
    shipment = db.scalar(
        select(Shipment)
        .where(
            Shipment.id == shipment_id,
            Shipment.organization_id == organization_id,
        )
        .with_for_update()
    )
    if shipment is None:
        raise ShipmentNotFoundError("Shipment not found.")
    if shipment.status != ShipmentStatus.ASSIGNED:
        raise ShipmentConflictError(
            f"Cannot release assignment when shipment status is {shipment.status.value}."
        )

    active_assignment = db.scalar(
        select(Assignment)
        .where(
            Assignment.shipment_id == shipment.id,
            Assignment.organization_id == organization_id,
            Assignment.released_at.is_(None),
        )
        .with_for_update()
    )
    if active_assignment is None:
        raise ShipmentConflictError("No active assignment found for shipment.")

    active_assignment.released_at = utc_now()
    active_assignment.release_reason = (
        reason.strip() if reason and reason.strip() else "RELEASED_BY_DISPATCHER"
    )
    shipment.status = ShipmentStatus.READY_FOR_DISPATCH
    _record_event(
        db,
        organization_id=organization_id,
        shipment_id=shipment.id,
        event_type="ASSIGNMENT_RELEASED",
        performed_by_user_id=actor_user_id,
        description=active_assignment.release_reason,
    )
    record_audit_log(
        db,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        action="ASSIGNMENT_RELEASED",
        resource_type="SHIPMENT",
        resource_id=shipment.id,
        metadata={
            "assignment_id": str(active_assignment.id),
            "reason": active_assignment.release_reason,
        },
    )
    db.commit()
    db.refresh(shipment)
    return shipment


def cancel_shipment(
    db: Session,
    organization_id: UUID,
    actor_user_id: UUID,
    shipment_id: UUID,
    reason: str | None = None,
) -> Shipment:
    """Cancel a shipment prior to pickup and release any active assignment."""
    shipment = db.scalar(
        select(Shipment)
        .where(
            Shipment.id == shipment_id,
            Shipment.organization_id == organization_id,
        )
        .with_for_update()
    )
    if shipment is None:
        raise ShipmentNotFoundError("Shipment not found.")

    if shipment.status not in (
        ShipmentStatus.CREATED,
        ShipmentStatus.READY_FOR_DISPATCH,
        ShipmentStatus.ASSIGNED,
    ):
        raise ShipmentConflictError(
            f"Cannot cancel shipment in status {shipment.status.value}."
        )

    if shipment.status == ShipmentStatus.ASSIGNED:
        active_assignment = db.scalar(
            select(Assignment)
            .where(
                Assignment.shipment_id == shipment.id,
                Assignment.organization_id == organization_id,
                Assignment.released_at.is_(None),
            )
            .with_for_update()
        )
        if active_assignment is not None:
            active_assignment.released_at = utc_now()
            active_assignment.release_reason = (
                reason.strip() if reason and reason.strip() else "SHIPMENT_CANCELLED"
            )

    shipment.status = ShipmentStatus.CANCELLED
    _record_event(
        db,
        organization_id=organization_id,
        shipment_id=shipment.id,
        event_type=ShipmentStatus.CANCELLED.value,
        performed_by_user_id=actor_user_id,
        description=reason.strip() if reason and reason.strip() else "Shipment cancelled.",
    )
    record_audit_log(
        db,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        action="SHIPMENT_CANCELLED",
        resource_type="SHIPMENT",
        resource_id=shipment.id,
    )
    db.commit()
    db.refresh(shipment)
    return shipment


def list_shipment_assignments(
    db: Session,
    current_user: User,
    shipment_id: UUID,
) -> list[Assignment]:
    """Return full assignment history for an accessible shipment."""
    get_shipment_for_user(db, current_user, shipment_id)
    stmt = (
        select(Assignment)
        .where(
            Assignment.shipment_id == shipment_id,
            Assignment.organization_id == current_user.organization_id,
        )
        .order_by(Assignment.assigned_at.asc())
    )
    return list(db.scalars(stmt).all())


def list_shipment_events(
    db: Session,
    current_user: User,
    shipment_id: UUID,
) -> list[ShipmentEvent]:
    """Return chronological event history for an accessible shipment."""
    get_shipment_for_user(db, current_user, shipment_id)
    stmt = (
        select(ShipmentEvent)
        .where(
            ShipmentEvent.shipment_id == shipment_id,
            ShipmentEvent.organization_id == current_user.organization_id,
        )
        .order_by(ShipmentEvent.received_at.asc(), ShipmentEvent.event_timestamp.asc())
    )
    return list(db.scalars(stmt).all())


# Allowed normal forward transitions and delayed historical milestones that do not regress state:
_NEXT_IN_PROGRESS_STATUS: dict[ShipmentStatus, TrackingEventType] = {
    ShipmentStatus.ASSIGNED: TrackingEventType.PICKED_UP,
    ShipmentStatus.PICKED_UP: TrackingEventType.IN_TRANSIT,
    ShipmentStatus.IN_TRANSIT: TrackingEventType.OUT_FOR_DELIVERY,
    ShipmentStatus.OUT_FOR_DELIVERY: TrackingEventType.DELIVERED,
}

# Delayed historical events that may still arrive while shipment is further along in transit:
_DELAYED_HISTORICAL_EVENTS: dict[ShipmentStatus, set[TrackingEventType]] = {
    ShipmentStatus.IN_TRANSIT: {TrackingEventType.PICKED_UP},
    ShipmentStatus.OUT_FOR_DELIVERY: {
        TrackingEventType.PICKED_UP,
        TrackingEventType.IN_TRANSIT,
    },
}


def _resolve_idempotent_replay(
    existing_event: ShipmentEvent,
    current_user_id: UUID,
    payload_hash: str,
) -> tuple[ShipmentEvent, bool]:
    """Authorize and resolve an idempotent replay before comparing payload hashes."""
    if existing_event.performed_by_user_id != current_user_id:
        raise ShipmentForbiddenError(
            "You are not the currently assigned driver for this shipment."
        )
    if existing_event.payload_hash == payload_hash:
        return existing_event, False
    raise ShipmentConflictError(
        "Idempotency key was already used with a different tracking payload."
    )


def submit_tracking_event(
    db: Session,
    *,
    current_user: User,
    shipment_id: UUID,
    payload: TrackingSubmissionRequest,
) -> tuple[ShipmentEvent, bool]:
    """Process an idempotent driver tracking update transactionally.

    Returns (event, created_new) where created_new is False on idempotent replay.
    """
    organization_id = current_user.organization_id
    payload_hash = _compute_tracking_payload_hash(shipment_id, payload)
    normalized_desc = (
        payload.description.strip()
        if payload.description is not None and payload.description.strip()
        else None
    )

    try:
        # 1. Lock target shipment within caller's organization
        shipment = db.scalar(
            select(Shipment)
            .where(
                Shipment.id == shipment_id,
                Shipment.organization_id == organization_id,
            )
            .with_for_update()
        )
        if shipment is None:
            raise ShipmentNotFoundError("Shipment not found.")

        # 2. Verify caller has an active linked driver profile
        driver = db.scalar(
            select(Driver)
            .where(
                Driver.organization_id == organization_id,
                Driver.user_id == current_user.id,
            )
            .with_for_update()
        )
        if driver is None:
            raise ShipmentForbiddenError("No driver profile linked to this user.")
        if driver.employment_status != DriverEmploymentStatus.ACTIVE:
            raise ShipmentForbiddenError("Driver profile is not active.")

        # 3. Verify shipment has an active assignment belonging to this driver,
        #    or allow idempotent replay of a terminal event (DELIVERED / DELIVERY_FAILED)
        #    that released this driver's latest assignment when no new assignment exists.
        active_assignment = db.scalar(
            select(Assignment)
            .where(
                Assignment.shipment_id == shipment.id,
                Assignment.organization_id == organization_id,
                Assignment.released_at.is_(None),
            )
            .with_for_update()
        )
        if active_assignment is not None:
            if active_assignment.driver_id != driver.id:
                raise ShipmentForbiddenError(
                    "You are not the currently assigned driver for this shipment."
                )
        else:
            existing_terminal_event = db.scalar(
                select(ShipmentEvent).where(
                    ShipmentEvent.organization_id == organization_id,
                    ShipmentEvent.shipment_id == shipment.id,
                    ShipmentEvent.idempotency_key == payload.idempotency_key,
                )
            )
            latest_assignment = db.scalar(
                select(Assignment)
                .where(
                    Assignment.shipment_id == shipment.id,
                    Assignment.organization_id == organization_id,
                )
                .order_by(Assignment.assigned_at.desc(), Assignment.id.desc())
                .limit(1)
            )
            is_terminal_replay = (
                existing_terminal_event is not None
                and existing_terminal_event.performed_by_user_id == current_user.id
                and existing_terminal_event.event_type
                in (
                    TrackingEventType.DELIVERED.value,
                    TrackingEventType.DELIVERY_FAILED.value,
                )
                and latest_assignment is not None
                and latest_assignment.driver_id == driver.id
                and latest_assignment.release_reason
                in (
                    TrackingEventType.DELIVERED.value,
                    TrackingEventType.DELIVERY_FAILED.value,
                )
            )
            if not is_terminal_replay:
                raise ShipmentForbiddenError(
                    "You are not the currently assigned driver for this shipment."
                )
            return _resolve_idempotent_replay(
                existing_terminal_event,
                current_user_id=current_user.id,
                payload_hash=payload_hash,
            )

        # 4. Check idempotency key for this active assignment
        existing_event = db.scalar(
            select(ShipmentEvent).where(
                ShipmentEvent.organization_id == organization_id,
                ShipmentEvent.shipment_id == shipment.id,
                ShipmentEvent.idempotency_key == payload.idempotency_key,
            )
        )
        if existing_event is not None:
            return _resolve_idempotent_replay(
                existing_event,
                current_user_id=current_user.id,
                payload_hash=payload_hash,
            )

        event_type = payload.event_type
        current_status = shipment.status

        # 5. Validate lifecycle transition / out-of-order rules
        if event_type == TrackingEventType.DELIVERY_FAILED:
            if current_status not in (
                ShipmentStatus.PICKED_UP,
                ShipmentStatus.IN_TRANSIT,
                ShipmentStatus.OUT_FOR_DELIVERY,
            ):
                raise ShipmentConflictError(
                    f"Cannot report DELIVERY_FAILED from status {current_status.value}."
                )
            if normalized_desc is None:
                raise ShipmentValidationError(
                    "A failure reason/description is required when reporting DELIVERY_FAILED."
                )

            server_now = utc_now()
            shipment.status = ShipmentStatus.DELIVERY_FAILED
            active_assignment.released_at = server_now
            active_assignment.release_reason = "DELIVERY_FAILED"

            exception_record = ShipmentException(
                organization_id=organization_id,
                shipment_id=shipment.id,
                exception_type="DELIVERY_FAILED",
                reason=normalized_desc[:255],
                description=normalized_desc,
                status=ExceptionStatus.OPEN,
            )
            db.add(exception_record)

        elif event_type == TrackingEventType.DELIVERED:
            if current_status != ShipmentStatus.OUT_FOR_DELIVERY:
                raise ShipmentConflictError(
                    f"Cannot complete delivery from status {current_status.value}."
                )
            server_now = utc_now()
            shipment.status = ShipmentStatus.DELIVERED
            active_assignment.released_at = server_now
            active_assignment.release_reason = "DELIVERED"

        elif _NEXT_IN_PROGRESS_STATUS.get(current_status) == event_type:
            shipment.status = ShipmentStatus(event_type.value)

        elif event_type in _DELAYED_HISTORICAL_EVENTS.get(current_status, set()):
            # Delayed historical milestone: record event without regressing shipment.status.
            pass

        else:
            raise ShipmentConflictError(
                f"Invalid tracking event {event_type.value} for shipment status {current_status.value}."
            )

        event = _record_event(
            db,
            organization_id=organization_id,
            shipment_id=shipment.id,
            event_type=event_type.value,
            performed_by_user_id=current_user.id,
            description=normalized_desc,
            event_timestamp=payload.event_timestamp,
            idempotency_key=payload.idempotency_key,
            payload_hash=payload_hash,
        )
        db.flush()
        if event_type == TrackingEventType.DELIVERED:
            audit_action = "DELIVERY_COMPLETED"
        elif event_type == TrackingEventType.DELIVERY_FAILED:
            audit_action = "DELIVERY_FAILED"
        else:
            audit_action = "TRACKING_EVENT_RECORDED"
        record_audit_log(
            db,
            organization_id=organization_id,
            actor_user_id=current_user.id,
            action=audit_action,
            resource_type="SHIPMENT",
            resource_id=shipment.id,
            metadata={"event_id": str(event.id), "event_type": event_type.value},
        )
        db.commit()
        db.refresh(event)
        return event, True

    except IntegrityError as exc:
        db.rollback()
        # Handle race where another concurrent transaction inserted the same idempotency_key
        existing_event = db.scalar(
            select(ShipmentEvent).where(
                ShipmentEvent.organization_id == organization_id,
                ShipmentEvent.shipment_id == shipment_id,
                ShipmentEvent.idempotency_key == payload.idempotency_key,
            )
        )
        if existing_event is not None:
            try:
                return _resolve_idempotent_replay(
                    existing_event,
                    current_user_id=current_user.id,
                    payload_hash=payload_hash,
                )
            except (ShipmentForbiddenError, ShipmentConflictError) as replay_exc:
                raise replay_exc from exc
        raise
    except Exception:
        db.rollback()
        raise


def list_exceptions(
    db: Session,
    organization_id: UUID,
    skip: int = 0,
    limit: int = 50,
    status_filter: ExceptionStatus | None = None,
    shipment_id: UUID | None = None,
) -> list[ShipmentException]:
    """List operational exceptions scoped to the organization."""
    stmt = select(ShipmentException).where(
        ShipmentException.organization_id == organization_id
    )
    if status_filter is not None:
        stmt = stmt.where(ShipmentException.status == status_filter)
    if shipment_id is not None:
        stmt = stmt.where(ShipmentException.shipment_id == shipment_id)
    stmt = stmt.order_by(ShipmentException.created_at.desc()).offset(skip).limit(limit)
    return list(db.scalars(stmt).all())


def get_exception_by_id(
    db: Session,
    organization_id: UUID,
    exception_id: UUID,
) -> ShipmentException:
    """Retrieve an exception strictly within the given organization."""
    exc_row = db.scalar(
        select(ShipmentException).where(
            ShipmentException.id == exception_id,
            ShipmentException.organization_id == organization_id,
        )
    )
    if exc_row is None:
        raise ShipmentNotFoundError("Exception not found.")
    return exc_row


def resolve_exception(
    db: Session,
    *,
    organization_id: UUID,
    actor_user_id: UUID,
    exception_id: UUID,
    resolution_notes: str,
) -> ShipmentException:
    """Resolve an OPEN exception within the organization without retrying the shipment."""
    exc_row = db.scalar(
        select(ShipmentException)
        .where(
            ShipmentException.id == exception_id,
            ShipmentException.organization_id == organization_id,
        )
        .with_for_update()
    )
    if exc_row is None:
        raise ShipmentNotFoundError("Exception not found.")
    if exc_row.status != ExceptionStatus.OPEN:
        raise ShipmentConflictError("Exception is already resolved.")

    exc_row.status = ExceptionStatus.RESOLVED
    exc_row.resolved_at = utc_now()
    exc_row.resolved_by_user_id = actor_user_id
    exc_row.resolution_notes = resolution_notes
    record_audit_log(
        db,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        action="EXCEPTION_RESOLVED",
        resource_type="EXCEPTION",
        resource_id=exc_row.id,
        metadata={"shipment_id": str(exc_row.shipment_id)},
    )
    db.commit()
    db.refresh(exc_row)
    return exc_row


def retry_failed_shipment(
    db: Session,
    *,
    organization_id: UUID,
    actor_user_id: UUID,
    shipment_id: UUID,
) -> Shipment:
    """Return an eligible DELIVERY_FAILED shipment to READY_FOR_DISPATCH after all exceptions are resolved."""
    shipment = db.scalar(
        select(Shipment)
        .where(
            Shipment.id == shipment_id,
            Shipment.organization_id == organization_id,
        )
        .with_for_update()
    )
    if shipment is None:
        raise ShipmentNotFoundError("Shipment not found.")
    if shipment.status != ShipmentStatus.DELIVERY_FAILED:
        raise ShipmentConflictError(
            f"Cannot retry shipment in status {shipment.status.value}."
        )

    open_exception = db.scalar(
        select(ShipmentException.id).where(
            ShipmentException.shipment_id == shipment.id,
            ShipmentException.organization_id == organization_id,
            ShipmentException.status == ExceptionStatus.OPEN,
        )
    )
    if open_exception is not None:
        raise ShipmentConflictError(
            "Cannot retry shipment while unresolved OPEN exceptions exist."
        )

    shipment.status = ShipmentStatus.READY_FOR_DISPATCH
    _record_event(
        db,
        organization_id=organization_id,
        shipment_id=shipment.id,
        event_type="RETRY_READY_FOR_DISPATCH",
        performed_by_user_id=actor_user_id,
        description="Shipment returned to READY_FOR_DISPATCH after exception resolution.",
    )
    record_audit_log(
        db,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        action="SHIPMENT_RETRY_ENABLED",
        resource_type="SHIPMENT",
        resource_id=shipment.id,
    )
    db.commit()
    db.refresh(shipment)
    return shipment
