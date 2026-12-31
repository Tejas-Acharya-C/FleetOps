from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.modules.audit import service
from app.modules.audit.schemas import AuditLogResponse
from app.modules.auth.dependencies import get_current_organization_id, require_roles
from app.modules.auth.models import User, UserRole

audit_router = APIRouter(prefix="/api/v1/audit-logs", tags=["audit"])

_AUDIT_READ_ROLES = (UserRole.ADMIN, UserRole.DISPATCHER)


@audit_router.get("", response_model=list[AuditLogResponse])
def list_audit_logs(
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    action: str | None = Query(default=None),
    resource_type: str | None = Query(default=None),
    resource_id: UUID | None = Query(default=None),
    start_date: datetime | None = Query(default=None),
    end_date: datetime | None = Query(default=None),
    _: User = Depends(require_roles(*_AUDIT_READ_ROLES)),
    organization_id: UUID = Depends(get_current_organization_id),
    db: Session = Depends(get_db),
) -> list[AuditLogResponse]:
    try:
        entries = service.list_audit_logs(
            db,
            organization_id=organization_id,
            skip=skip,
            limit=limit,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            start_date=start_date,
            end_date=end_date,
        )
    except service.AuditValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    return [AuditLogResponse.model_validate(e) for e in entries]


@audit_router.get("/{audit_log_id}", response_model=AuditLogResponse)
def get_audit_log(
    audit_log_id: UUID,
    _: User = Depends(require_roles(*_AUDIT_READ_ROLES)),
    organization_id: UUID = Depends(get_current_organization_id),
    db: Session = Depends(get_db),
) -> AuditLogResponse:
    try:
        entry = service.get_audit_log_by_id(
            db,
            organization_id=organization_id,
            audit_log_id=audit_log_id,
        )
    except service.AuditNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    return AuditLogResponse.model_validate(entry)
