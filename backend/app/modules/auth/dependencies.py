from collections.abc import Callable
from uuid import UUID

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.core.database import get_db
from app.core.security import decode_access_token
from app.modules.auth.models import User, UserRole

bearer_scheme = HTTPBearer(auto_error=False)


def _unauthorized_exception(detail: str = "Could not validate credentials.") -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    """Validate bearer JWT, load user from PostgreSQL, and verify active status."""
    if (
        credentials is None
        or credentials.scheme.lower() != "bearer"
        or not credentials.credentials
    ):
        raise _unauthorized_exception("Not authenticated.")

    try:
        payload = decode_access_token(credentials.credentials)
        user_id = UUID(str(payload["sub"]))
    except (ValueError, KeyError, TypeError):
        raise _unauthorized_exception()

    stmt = (
        select(User)
        .options(joinedload(User.organization))
        .where(User.id == user_id)
    )
    user = db.scalar(stmt)

    if (
        user is None
        or not user.is_active
        or user.organization is None
        or not user.organization.is_active
    ):
        raise _unauthorized_exception()

    return user


def get_current_organization_id(
    current_user: User = Depends(get_current_user),
) -> UUID:
    """Return the server-derived organization ID from the authenticated user."""
    return current_user.organization_id


def require_roles(*allowed_roles: UserRole) -> Callable[[User], User]:
    """Dependency factory enforcing that the authenticated user holds an allowed role."""

    def role_checker(current_user: User = Depends(get_current_user)) -> User:
        if current_user.role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient permissions for this operation.",
            )
        return current_user

    return role_checker
