from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.core.security import hash_password, verify_password
from app.modules.audit.service import record_audit_log
from app.modules.auth.models import User
from app.modules.auth.schemas import UserCreateRequest


class DuplicateEmailError(Exception):
    """Raised when attempting to create a user with an already-registered email."""


class UserNotFoundError(Exception):
    """Raised when a user does not exist within the caller's organization."""


class SelfDeactivationError(Exception):
    """Raised when an ADMIN attempts to deactivate their own account."""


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

    user = get_user_by_id(db, organization_id=organization_id, user_id=target_user_id)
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
