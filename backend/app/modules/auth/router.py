from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import create_access_token
from app.modules.audit.service import record_audit_log
from app.modules.auth import service
from app.modules.auth.dependencies import (
    get_current_organization_id,
    get_current_user,
    require_roles,
)
from app.modules.auth.models import User, UserRole
from app.modules.auth.schemas import (
    LoginRequest,
    TokenResponse,
    UserCreateRequest,
    UserResponse,
)

auth_router = APIRouter(prefix="/api/v1/auth", tags=["auth"])
users_router = APIRouter(prefix="/api/v1/users", tags=["users"])


@auth_router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> TokenResponse:
    """Authenticate user with email and password and return a JWT access token."""
    user = service.authenticate_user(db, email=payload.email, password=payload.password)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    token = create_access_token(subject=user.id)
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
    return TokenResponse(access_token=token)


@auth_router.get("/me", response_model=UserResponse)
def get_me(current_user: User = Depends(get_current_user)) -> UserResponse:
    """Return the currently authenticated user's profile and role."""
    return UserResponse.model_validate(current_user)


@users_router.post(
    "",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_user(
    payload: UserCreateRequest,
    current_user: User = Depends(require_roles(UserRole.ADMIN)),
    organization_id: UUID = Depends(get_current_organization_id),
    db: Session = Depends(get_db),
) -> UserResponse:
    """Create a user in the authenticated ADMIN's organization."""
    try:
        user = service.create_user(
            db,
            organization_id=organization_id,
            actor_user_id=current_user.id,
            payload=payload,
        )
    except service.DuplicateEmailError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    return UserResponse.model_validate(user)


@users_router.get("", response_model=list[UserResponse])
def list_users(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    _: User = Depends(require_roles(UserRole.ADMIN)),
    organization_id: UUID = Depends(get_current_organization_id),
    db: Session = Depends(get_db),
) -> list[UserResponse]:
    """List users belonging to the authenticated ADMIN's organization."""
    users = service.list_users(
        db,
        organization_id=organization_id,
        limit=limit,
        offset=offset,
    )
    return [UserResponse.model_validate(u) for u in users]


@users_router.get("/{user_id}", response_model=UserResponse)
def get_user(
    user_id: UUID,
    _: User = Depends(require_roles(UserRole.ADMIN)),
    organization_id: UUID = Depends(get_current_organization_id),
    db: Session = Depends(get_db),
) -> UserResponse:
    """Retrieve a user by UUID within the authenticated ADMIN's organization."""
    try:
        user = service.get_user_by_id(
            db,
            organization_id=organization_id,
            user_id=user_id,
        )
    except service.UserNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    return UserResponse.model_validate(user)


@users_router.patch("/{user_id}/deactivate", response_model=UserResponse)
def deactivate_user(
    user_id: UUID,
    current_user: User = Depends(require_roles(UserRole.ADMIN)),
    organization_id: UUID = Depends(get_current_organization_id),
    db: Session = Depends(get_db),
) -> UserResponse:
    """Deactivate a user within the authenticated ADMIN's organization."""
    try:
        user = service.deactivate_user(
            db,
            organization_id=organization_id,
            target_user_id=user_id,
            acting_user_id=current_user.id,
        )
    except service.SelfDeactivationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except service.UserNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    return UserResponse.model_validate(user)
