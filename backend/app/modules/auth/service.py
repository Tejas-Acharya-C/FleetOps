from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.core.security import hash_password, verify_password
from app.modules.audit.service import record_audit_log
from app.modules.auth.models import User
from app.modules.auth.schemas import UserCreateRequest
from app.modules.fleet.models import Driver
from app.modules.shipments.models import Assignment


class DuplicateEmailError(Exception):
    """Raised when attempting to create a user with an already-registered email."""


class UserNotFoundError(Exception):
    """Raised when a user does not exist within the caller's organization."""


class SelfDeactivationError(Exception):
    """Raised when an ADMIN attempts to deactivate their own account."""


class UserConflictError(Exception):
    """Raised when deactivating a user conflicts with an active assignment."""


def normalize_email(email: str) -> str:
    """Normalize an email address to lowercase trimmed form."""
    return email.strip().lower()


def authenticate_user(db: Session, email: str, password: str) -> User | None:
    """Verify credentials and active user/organization status."""
    normalized = normalize_email(email)
    stmt = (
        select(User)
        .options(joinedload(User.organization))
        .where(User.email == normalized)
    )
    user = db.scalar(stmt)
    if user is None:
        return None
    if not verify_password(password, user.password_hash):
        return None
    if not user.is_active or user.organization is None or not user.organization.is_active:
        return None
    return user


def record_login_success(db: Session, user: User) -> None:
    """Record a LOGIN_SUCCESS audit log entry and commit."""
    record_audit_log(
        db,
        organization_id=user.organization_id,
        actor_user_id=user.id,
        action="LOGIN_SUCCESS",
        resource_type="USER",
        resource_id=user.id,
        metadata={"role": user.role.value},
    )
    db.commit()


def create_user(
    db: Session,
    organization_id: UUID,
    actor_user_id: UUID,
    payload: UserCreateRequest,
) -> User:
    """Create a new user inside the given organization."""
    normalized = normalize_email(payload.email)

    existing = db.scalar(select(User.id).where(User.email == normalized))
    if existing is not None:
        raise DuplicateEmailError("A user with this email already exists.")

    user = User(
        organization_id=organization_id,
        full_name=payload.full_name.strip(),
        email=normalized,
        password_hash=hash_password(payload.password),
        role=payload.role,
        is_active=True,
    )
    db.add(user)
    try:
        db.flush()
        record_audit_log(
            db,
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            action="USER_CREATED",
            resource_type="USER",
            resource_id=user.id,
            metadata={"role": user.role.value},
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise DuplicateEmailError("A user with this email already exists.") from exc
    db.refresh(user)
    return user


def list_users(
    db: Session,
    organization_id: UUID,
    limit: int = 50,
    offset: int = 0,
) -> list[User]:
    """List users belonging strictly to the given organization."""
    stmt = (
        select(User)
        .where(User.organization_id == organization_id)
        .order_by(User.created_at.asc())
        .limit(limit)
        .offset(offset)
    )
    return list(db.scalars(stmt).all())


def get_user_by_id(
    db: Session,
    organization_id: UUID,
    user_id: UUID,
) -> User:
    """Retrieve a user by ID strictly within the given organization."""
    stmt = select(User).where(
        User.id == user_id,
        User.organization_id == organization_id,
    )
    user = db.scalar(stmt)
    if user is None:
        raise UserNotFoundError("User not found.")
    return user


def deactivate_user(
    db: Session,
    organization_id: UUID,
    target_user_id: UUID,
    acting_user_id: UUID,
) -> User:
    """Deactivate a user within the given organization without deleting the record."""
    if target_user_id == acting_user_id:
        raise SelfDeactivationError("Administrators cannot deactivate their own account.")

    user = db.scalar(
        select(User)
        .where(
            User.id == target_user_id,
            User.organization_id == organization_id,
        )
        .with_for_update()
    )
    if user is None:
        raise UserNotFoundError("User not found.")

    active_assignment_id = db.scalar(
        select(Assignment.id)
        .join(
            Driver,
            (Driver.id == Assignment.driver_id)
            & (Driver.organization_id == Assignment.organization_id),
        )
        .where(
            Driver.organization_id == organization_id,
            Driver.user_id == user.id,
            Assignment.released_at.is_(None),
        )
    )
    if active_assignment_id is not None:
        raise UserConflictError(
            "Cannot deactivate user while their linked driver profile has an active assignment."
        )

    user.is_active = False
    record_audit_log(
        db,
        organization_id=organization_id,
        actor_user_id=acting_user_id,
        action="USER_DEACTIVATED",
        resource_type="USER",
        resource_id=user.id,
    )
    db.commit()
    db.refresh(user)
    return user
