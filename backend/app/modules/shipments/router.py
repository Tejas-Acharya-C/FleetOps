from uuid import UUID

from fastapi import APIRouter, Body, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.modules.auth.dependencies import (
    get_current_organization_id,
    require_roles,
)
from app.modules.auth.models import User, UserRole
from app.modules.shipments import service
from app.modules.shipments.models import ExceptionStatus, ShipmentStatus
from app.modules.shipments.schemas import (
    AssignmentResponse,
    CancelRequest,
    DispatchRequest,
    ExceptionResolveRequest,
    ReleaseRequest,
    ShipmentCreateRequest,
    ShipmentEventResponse,
    ShipmentExceptionResponse,
    ShipmentResponse,
    ShipmentUpdateRequest,
    TrackingSubmissionRequest,
)

shipments_router = APIRouter(prefix="/api/v1/shipments", tags=["shipments"])
exceptions_router = APIRouter(prefix="/api/v1/exceptions", tags=["exceptions"])

_DISPATCH_ROLES = (UserRole.ADMIN, UserRole.DISPATCHER)
_READ_ROLES = (UserRole.ADMIN, UserRole.DISPATCHER, UserRole.DRIVER)


@shipments_router.post(
    "",
    response_model=ShipmentResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_shipment(
    payload: ShipmentCreateRequest,
    current_user: User = Depends(require_roles(*_DISPATCH_ROLES)),
    organization_id: UUID = Depends(get_current_organization_id),
    db: Session = Depends(get_db),
) -> ShipmentResponse:
    try:
        shipment = service.create_shipment(
            db,
            organization_id=organization_id,
            actor_user_id=current_user.id,
            payload=payload,
        )
    except service.ShipmentNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except service.ShipmentConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return ShipmentResponse.model_validate(shipment)


@shipments_router.get("", response_model=list[ShipmentResponse])
def list_shipments(
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    status_filter: ShipmentStatus | None = Query(default=None, alias="status"),
    customer_id: UUID | None = Query(default=None),
    reference_number: str | None = Query(default=None),
    current_user: User = Depends(require_roles(*_READ_ROLES)),
    db: Session = Depends(get_db),
) -> list[ShipmentResponse]:
    shipments = service.list_shipments(
        db,
        current_user=current_user,
        skip=skip,
        limit=limit,
        status_filter=status_filter,
        customer_id=customer_id,
        reference_number=reference_number,
    )
    return [ShipmentResponse.model_validate(s) for s in shipments]


@shipments_router.get("/{shipment_id}", response_model=ShipmentResponse)
def get_shipment(
    shipment_id: UUID,
    current_user: User = Depends(require_roles(*_READ_ROLES)),
    db: Session = Depends(get_db),
) -> ShipmentResponse:
    try:
        shipment = service.get_shipment_for_user(
            db,
            current_user=current_user,
            shipment_id=shipment_id,
        )
    except service.ShipmentNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return ShipmentResponse.model_validate(shipment)


@shipments_router.patch("/{shipment_id}", response_model=ShipmentResponse)
def update_shipment(
    shipment_id: UUID,
    payload: ShipmentUpdateRequest,
    current_user: User = Depends(require_roles(*_DISPATCH_ROLES)),
    organization_id: UUID = Depends(get_current_organization_id),
    db: Session = Depends(get_db),
) -> ShipmentResponse:
    try:
        shipment = service.update_shipment(
            db,
            organization_id=organization_id,
            actor_user_id=current_user.id,
            shipment_id=shipment_id,
            payload=payload,
        )
    except service.ShipmentNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except service.ShipmentConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return ShipmentResponse.model_validate(shipment)


@shipments_router.post(
    "/{shipment_id}/ready-for-dispatch",
    response_model=ShipmentResponse,
)
def ready_for_dispatch(
    shipment_id: UUID,
    current_user: User = Depends(require_roles(*_DISPATCH_ROLES)),
    organization_id: UUID = Depends(get_current_organization_id),
    db: Session = Depends(get_db),
) -> ShipmentResponse:
    try:
        shipment = service.mark_ready_for_dispatch(
            db,
            organization_id=organization_id,
            actor_user_id=current_user.id,
            shipment_id=shipment_id,
        )
    except service.ShipmentNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except service.ShipmentConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return ShipmentResponse.model_validate(shipment)


@shipments_router.post("/{shipment_id}/assign", response_model=AssignmentResponse)
def assign_shipment(
    shipment_id: UUID,
    payload: DispatchRequest,
    current_user: User = Depends(require_roles(*_DISPATCH_ROLES)),
    organization_id: UUID = Depends(get_current_organization_id),
    db: Session = Depends(get_db),
) -> AssignmentResponse:
    try:
        assignment = service.dispatch_shipment(
            db,
            organization_id=organization_id,
            actor_user_id=current_user.id,
            shipment_id=shipment_id,
            payload=payload,
        )
    except service.ShipmentNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except service.ShipmentConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return AssignmentResponse.model_validate(assignment)


@shipments_router.post("/{shipment_id}/release", response_model=ShipmentResponse)
def release_shipment(
    shipment_id: UUID,
    payload: ReleaseRequest | None = Body(default=None),
    current_user: User = Depends(require_roles(*_DISPATCH_ROLES)),
    organization_id: UUID = Depends(get_current_organization_id),
    db: Session = Depends(get_db),
) -> ShipmentResponse:
    try:
        shipment = service.release_assignment(
            db,
            organization_id=organization_id,
            actor_user_id=current_user.id,
            shipment_id=shipment_id,
            reason=payload.reason if payload is not None else None,
        )
    except service.ShipmentNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except service.ShipmentConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return ShipmentResponse.model_validate(shipment)


@shipments_router.post("/{shipment_id}/cancel", response_model=ShipmentResponse)
def cancel_shipment(
    shipment_id: UUID,
    payload: CancelRequest | None = Body(default=None),
    current_user: User = Depends(require_roles(*_DISPATCH_ROLES)),
    organization_id: UUID = Depends(get_current_organization_id),
    db: Session = Depends(get_db),
) -> ShipmentResponse:
    try:
        shipment = service.cancel_shipment(
            db,
            organization_id=organization_id,
            actor_user_id=current_user.id,
            shipment_id=shipment_id,
            reason=payload.reason if payload is not None else None,
        )
    except service.ShipmentNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except service.ShipmentConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return ShipmentResponse.model_validate(shipment)


@shipments_router.get(
    "/{shipment_id}/assignments",
    response_model=list[AssignmentResponse],
)
def get_shipment_assignments(
    shipment_id: UUID,
    current_user: User = Depends(require_roles(*_READ_ROLES)),
    db: Session = Depends(get_db),
) -> list[AssignmentResponse]:
    try:
        assignments = service.list_shipment_assignments(
            db,
            current_user=current_user,
            shipment_id=shipment_id,
        )
    except service.ShipmentNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return [AssignmentResponse.model_validate(a) for a in assignments]


@shipments_router.get(
    "/{shipment_id}/events",
    response_model=list[ShipmentEventResponse],
)
def get_shipment_events(
    shipment_id: UUID,
    current_user: User = Depends(require_roles(*_READ_ROLES)),
    db: Session = Depends(get_db),
) -> list[ShipmentEventResponse]:
    try:
        events = service.list_shipment_events(
            db,
            current_user=current_user,
            shipment_id=shipment_id,
        )
    except service.ShipmentNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return [ShipmentEventResponse.model_validate(e) for e in events]


@shipments_router.post(
    "/{shipment_id}/tracking",
    response_model=ShipmentEventResponse,
)
def submit_tracking(
    shipment_id: UUID,
    payload: TrackingSubmissionRequest,
    current_user: User = Depends(require_roles(UserRole.DRIVER)),
    db: Session = Depends(get_db),
) -> ShipmentEventResponse:
    try:
        event, _ = service.submit_tracking_event(
            db,
            current_user=current_user,
            shipment_id=shipment_id,
            payload=payload,
        )
    except service.ShipmentNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except service.ShipmentForbiddenError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except service.ShipmentValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    except service.ShipmentConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return ShipmentEventResponse.model_validate(event)


@shipments_router.post("/{shipment_id}/retry", response_model=ShipmentResponse)
def retry_shipment(
    shipment_id: UUID,
    current_user: User = Depends(require_roles(*_DISPATCH_ROLES)),
    organization_id: UUID = Depends(get_current_organization_id),
    db: Session = Depends(get_db),
) -> ShipmentResponse:
    try:
        shipment = service.retry_failed_shipment(
            db,
            organization_id=organization_id,
            actor_user_id=current_user.id,
            shipment_id=shipment_id,
        )
    except service.ShipmentNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except service.ShipmentConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return ShipmentResponse.model_validate(shipment)


@exceptions_router.get("", response_model=list[ShipmentExceptionResponse])
def list_exceptions(
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    status_filter: ExceptionStatus | None = Query(default=None, alias="status"),
    shipment_id: UUID | None = Query(default=None),
    _: User = Depends(require_roles(*_DISPATCH_ROLES)),
    organization_id: UUID = Depends(get_current_organization_id),
    db: Session = Depends(get_db),
) -> list[ShipmentExceptionResponse]:
    exceptions = service.list_exceptions(
        db,
        organization_id=organization_id,
        skip=skip,
        limit=limit,
        status_filter=status_filter,
        shipment_id=shipment_id,
    )
    return [ShipmentExceptionResponse.model_validate(ex) for ex in exceptions]


@exceptions_router.get("/{exception_id}", response_model=ShipmentExceptionResponse)
def get_exception(
    exception_id: UUID,
    _: User = Depends(require_roles(*_DISPATCH_ROLES)),
    organization_id: UUID = Depends(get_current_organization_id),
    db: Session = Depends(get_db),
) -> ShipmentExceptionResponse:
    try:
        exc_row = service.get_exception_by_id(
            db,
            organization_id=organization_id,
            exception_id=exception_id,
        )
    except service.ShipmentNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return ShipmentExceptionResponse.model_validate(exc_row)


@exceptions_router.post(
    "/{exception_id}/resolve",
    response_model=ShipmentExceptionResponse,
)
def resolve_exception(
    exception_id: UUID,
    payload: ExceptionResolveRequest,
    current_user: User = Depends(require_roles(*_DISPATCH_ROLES)),
    organization_id: UUID = Depends(get_current_organization_id),
    db: Session = Depends(get_db),
) -> ShipmentExceptionResponse:
    try:
        exc_row = service.resolve_exception(
            db,
            organization_id=organization_id,
            actor_user_id=current_user.id,
            exception_id=exception_id,
            resolution_notes=payload.resolution_notes,
        )
    except service.ShipmentNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except service.ShipmentConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return ShipmentExceptionResponse.model_validate(exc_row)
