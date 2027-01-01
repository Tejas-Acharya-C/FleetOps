from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.modules.auth.dependencies import get_current_organization_id, require_roles
from app.modules.auth.models import User, UserRole
from app.modules.fleet import service
from app.modules.fleet.models import DriverEmploymentStatus, VehicleOperationalStatus
from app.modules.fleet.schemas import (
    DriverCreateRequest,
    DriverResponse,
    DriverUpdateRequest,
    LinkableDriverUserResponse,
    VehicleCreateRequest,
    VehicleResponse,
    VehicleUpdateRequest,
)

drivers_router = APIRouter(prefix="/api/v1/drivers", tags=["drivers"])
vehicles_router = APIRouter(prefix="/api/v1/vehicles", tags=["vehicles"])

_FLEET_ROLES = (UserRole.ADMIN, UserRole.DISPATCHER)


@drivers_router.post(
    "",
    response_model=DriverResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_driver(
    payload: DriverCreateRequest,
    current_user: User = Depends(require_roles(*_FLEET_ROLES)),
    organization_id: UUID = Depends(get_current_organization_id),
    db: Session = Depends(get_db),
) -> DriverResponse:
    if payload.user_id is not None and current_user.role != UserRole.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only administrators can link user accounts to driver profiles.",
        )
    try:
        driver = service.create_driver(
            db,
            organization_id=organization_id,
            actor_user_id=current_user.id,
            payload=payload,
        )
    except service.FleetNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except service.FleetConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return DriverResponse.model_validate(driver)


@drivers_router.get("", response_model=list[DriverResponse])
def list_drivers(
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    employment_status: DriverEmploymentStatus | None = Query(default=None),
    _: User = Depends(require_roles(*_FLEET_ROLES)),
    organization_id: UUID = Depends(get_current_organization_id),
    db: Session = Depends(get_db),
) -> list[DriverResponse]:
    drivers = service.list_drivers(
        db,
        organization_id=organization_id,
        skip=skip,
        limit=limit,
        employment_status=employment_status,
    )
    return [DriverResponse.model_validate(d) for d in drivers]


@drivers_router.get(
    "/linkable-users",
    response_model=list[LinkableDriverUserResponse],
)
def list_linkable_driver_users(
    driver_id: UUID | None = Query(default=None),
    _: User = Depends(require_roles(UserRole.ADMIN)),
    organization_id: UUID = Depends(get_current_organization_id),
    db: Session = Depends(get_db),
) -> list[LinkableDriverUserResponse]:
    try:
        users = service.list_linkable_driver_users(
            db,
            organization_id=organization_id,
            driver_id=driver_id,
        )
    except service.FleetNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return [LinkableDriverUserResponse.model_validate(user) for user in users]


@drivers_router.get("/{driver_id}", response_model=DriverResponse)
def get_driver(
    driver_id: UUID,
    _: User = Depends(require_roles(*_FLEET_ROLES)),
    organization_id: UUID = Depends(get_current_organization_id),
    db: Session = Depends(get_db),
) -> DriverResponse:
    try:
        driver = service.get_driver_by_id(db, organization_id=organization_id, driver_id=driver_id)
    except service.FleetNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return DriverResponse.model_validate(driver)


@drivers_router.patch("/{driver_id}", response_model=DriverResponse)
def update_driver(
    driver_id: UUID,
    payload: DriverUpdateRequest,
    current_user: User = Depends(require_roles(*_FLEET_ROLES)),
    organization_id: UUID = Depends(get_current_organization_id),
    db: Session = Depends(get_db),
) -> DriverResponse:
    if "user_id" in payload.model_fields_set and current_user.role != UserRole.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only administrators can modify the user account linked to a driver profile.",
        )
    try:
        driver = service.update_driver(
            db,
            organization_id=organization_id,
            actor_user_id=current_user.id,
            driver_id=driver_id,
            payload=payload,
        )
    except service.FleetNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except service.FleetConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return DriverResponse.model_validate(driver)


@drivers_router.delete("/{driver_id}", response_model=DriverResponse)
def deactivate_driver(
    driver_id: UUID,
    current_user: User = Depends(require_roles(*_FLEET_ROLES)),
    organization_id: UUID = Depends(get_current_organization_id),
    db: Session = Depends(get_db),
) -> DriverResponse:
    try:
        driver = service.deactivate_driver(
            db,
            organization_id=organization_id,
            actor_user_id=current_user.id,
            driver_id=driver_id,
        )
    except service.FleetNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except service.FleetConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return DriverResponse.model_validate(driver)


@vehicles_router.post(
    "",
    response_model=VehicleResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_vehicle(
    payload: VehicleCreateRequest,
    current_user: User = Depends(require_roles(*_FLEET_ROLES)),
    organization_id: UUID = Depends(get_current_organization_id),
    db: Session = Depends(get_db),
) -> VehicleResponse:
    try:
        vehicle = service.create_vehicle(
            db,
            organization_id=organization_id,
            actor_user_id=current_user.id,
            payload=payload,
        )
    except service.FleetConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return VehicleResponse.model_validate(vehicle)


@vehicles_router.get("", response_model=list[VehicleResponse])
def list_vehicles(
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    operational_status: VehicleOperationalStatus | None = Query(default=None),
    _: User = Depends(require_roles(*_FLEET_ROLES)),
    organization_id: UUID = Depends(get_current_organization_id),
    db: Session = Depends(get_db),
) -> list[VehicleResponse]:
    vehicles = service.list_vehicles(
        db,
        organization_id=organization_id,
        skip=skip,
        limit=limit,
        operational_status=operational_status,
    )
    return [VehicleResponse.model_validate(v) for v in vehicles]


@vehicles_router.get("/{vehicle_id}", response_model=VehicleResponse)
def get_vehicle(
    vehicle_id: UUID,
    _: User = Depends(require_roles(*_FLEET_ROLES)),
    organization_id: UUID = Depends(get_current_organization_id),
    db: Session = Depends(get_db),
) -> VehicleResponse:
    try:
        vehicle = service.get_vehicle_by_id(
            db,
            organization_id=organization_id,
            vehicle_id=vehicle_id,
        )
    except service.FleetNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except service.FleetConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return VehicleResponse.model_validate(vehicle)


@vehicles_router.patch("/{vehicle_id}", response_model=VehicleResponse)
def update_vehicle(
    vehicle_id: UUID,
    payload: VehicleUpdateRequest,
    current_user: User = Depends(require_roles(*_FLEET_ROLES)),
    organization_id: UUID = Depends(get_current_organization_id),
    db: Session = Depends(get_db),
) -> VehicleResponse:
    try:
        vehicle = service.update_vehicle(
            db,
            organization_id=organization_id,
            actor_user_id=current_user.id,
            vehicle_id=vehicle_id,
            payload=payload,
        )
    except service.FleetNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except service.FleetConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return VehicleResponse.model_validate(vehicle)


@vehicles_router.delete("/{vehicle_id}", response_model=VehicleResponse)
def deactivate_vehicle(
    vehicle_id: UUID,
    current_user: User = Depends(require_roles(*_FLEET_ROLES)),
    organization_id: UUID = Depends(get_current_organization_id),
    db: Session = Depends(get_db),
) -> VehicleResponse:
    try:
        vehicle = service.deactivate_vehicle(
            db,
            organization_id=organization_id,
            actor_user_id=current_user.id,
            vehicle_id=vehicle_id,
        )
    except service.FleetNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except service.FleetConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return VehicleResponse.model_validate(vehicle)
