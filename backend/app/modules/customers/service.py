from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.audit.service import record_audit_log
from app.modules.customers.models import Customer
from app.modules.customers.schemas import CustomerCreateRequest, CustomerUpdateRequest


class CustomerNotFoundError(Exception):
    """Raised when a customer does not exist within the caller's organization."""


def _strip_optional(value: str | None) -> str | None:
    return value.strip() if value is not None else None


def create_customer(
    db: Session,
    organization_id: UUID,
    actor_user_id: UUID,
    payload: CustomerCreateRequest,
) -> Customer:
    """Create a customer record in the given organization."""
    customer = Customer(
        organization_id=organization_id,
        company_name=payload.company_name.strip(),
        contact_person=_strip_optional(payload.contact_person),
        email=str(payload.email) if payload.email is not None else None,
        phone=_strip_optional(payload.phone),
        address_line=_strip_optional(payload.address_line),
        city=_strip_optional(payload.city),
        state=_strip_optional(payload.state),
        postal_code=_strip_optional(payload.postal_code),
        country=_strip_optional(payload.country),
        is_active=payload.is_active,
    )
    db.add(customer)
    db.flush()
    record_audit_log(
        db,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        action="CUSTOMER_CREATED",
        resource_type="CUSTOMER",
        resource_id=customer.id,
    )
    db.commit()
    db.refresh(customer)
    return customer


def list_customers(
    db: Session,
    organization_id: UUID,
    skip: int = 0,
    limit: int = 50,
    is_active: bool | None = None,
) -> list[Customer]:
    """List customers scoped to the given organization."""
    stmt = select(Customer).where(Customer.organization_id == organization_id)
    if is_active is not None:
        stmt = stmt.where(Customer.is_active == is_active)
    stmt = stmt.order_by(Customer.created_at.asc()).offset(skip).limit(limit)
    return list(db.scalars(stmt).all())


def get_customer_by_id(
    db: Session,
    organization_id: UUID,
    customer_id: UUID,
) -> Customer:
    """Retrieve a customer strictly within the given organization."""
    customer = db.scalar(
        select(Customer).where(
            Customer.id == customer_id,
            Customer.organization_id == organization_id,
        )
    )
    if customer is None:
        raise CustomerNotFoundError("Customer not found.")
    return customer


def update_customer(
    db: Session,
    organization_id: UUID,
    actor_user_id: UUID,
    customer_id: UUID,
    payload: CustomerUpdateRequest,
) -> Customer:
    """Update customer details within the given organization."""
    customer = get_customer_by_id(db, organization_id, customer_id)
    updates = payload.model_dump(exclude_unset=True)

    for field, value in updates.items():
        if value is None and field in ("company_name", "is_active"):
            continue
        if field == "email" and value is not None:
            value = str(value)
        elif isinstance(value, str):
            value = value.strip()
        setattr(customer, field, value)

    record_audit_log(
        db,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        action="CUSTOMER_UPDATED",
        resource_type="CUSTOMER",
        resource_id=customer.id,
        metadata={"updated_fields": sorted(updates.keys())},
    )
    db.commit()
    db.refresh(customer)
    return customer


def deactivate_customer(
    db: Session,
    organization_id: UUID,
    actor_user_id: UUID,
    customer_id: UUID,
) -> Customer:
    """Soft-deactivate a customer by setting is_active to False."""
    customer = get_customer_by_id(db, organization_id, customer_id)
    customer.is_active = False
    record_audit_log(
        db,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        action="CUSTOMER_DEACTIVATED",
        resource_type="CUSTOMER",
        resource_id=customer.id,
    )
    db.commit()
    db.refresh(customer)
    return customer
