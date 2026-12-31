from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.modules.auth.dependencies import get_current_organization_id, require_roles
from app.modules.auth.models import User, UserRole
from app.modules.customers import service
from app.modules.customers.schemas import (
    CustomerCreateRequest,
    CustomerResponse,
    CustomerUpdateRequest,
)

customers_router = APIRouter(prefix="/api/v1/customers", tags=["customers"])

_CUSTOMER_ROLES = (UserRole.ADMIN, UserRole.DISPATCHER)


@customers_router.post(
    "",
    response_model=CustomerResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_customer(
    payload: CustomerCreateRequest,
    current_user: User = Depends(require_roles(*_CUSTOMER_ROLES)),
    organization_id: UUID = Depends(get_current_organization_id),
    db: Session = Depends(get_db),
) -> CustomerResponse:
    customer = service.create_customer(
        db,
        organization_id=organization_id,
        actor_user_id=current_user.id,
        payload=payload,
    )
    return CustomerResponse.model_validate(customer)


@customers_router.get("", response_model=list[CustomerResponse])
def list_customers(
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    is_active: bool | None = Query(default=None),
    _: User = Depends(require_roles(*_CUSTOMER_ROLES)),
    organization_id: UUID = Depends(get_current_organization_id),
    db: Session = Depends(get_db),
) -> list[CustomerResponse]:
    customers = service.list_customers(
        db,
        organization_id=organization_id,
        skip=skip,
        limit=limit,
        is_active=is_active,
    )
    return [CustomerResponse.model_validate(c) for c in customers]


@customers_router.get("/{customer_id}", response_model=CustomerResponse)
def get_customer(
    customer_id: UUID,
    _: User = Depends(require_roles(*_CUSTOMER_ROLES)),
    organization_id: UUID = Depends(get_current_organization_id),
    db: Session = Depends(get_db),
) -> CustomerResponse:
    try:
        customer = service.get_customer_by_id(
            db,
            organization_id=organization_id,
            customer_id=customer_id,
        )
    except service.CustomerNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return CustomerResponse.model_validate(customer)


@customers_router.patch("/{customer_id}", response_model=CustomerResponse)
def update_customer(
    customer_id: UUID,
    payload: CustomerUpdateRequest,
    current_user: User = Depends(require_roles(*_CUSTOMER_ROLES)),
    organization_id: UUID = Depends(get_current_organization_id),
    db: Session = Depends(get_db),
) -> CustomerResponse:
    try:
        customer = service.update_customer(
            db,
            organization_id=organization_id,
            actor_user_id=current_user.id,
            customer_id=customer_id,
            payload=payload,
        )
    except service.CustomerNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return CustomerResponse.model_validate(customer)


@customers_router.delete("/{customer_id}", response_model=CustomerResponse)
def deactivate_customer(
    customer_id: UUID,
    current_user: User = Depends(require_roles(*_CUSTOMER_ROLES)),
    organization_id: UUID = Depends(get_current_organization_id),
    db: Session = Depends(get_db),
) -> CustomerResponse:
    try:
        customer = service.deactivate_customer(
            db,
            organization_id=organization_id,
            actor_user_id=current_user.id,
            customer_id=customer_id,
        )
    except service.CustomerNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return CustomerResponse.model_validate(customer)
