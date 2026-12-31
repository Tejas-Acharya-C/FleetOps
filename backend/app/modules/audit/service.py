from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.audit.models import AuditLog

_SENSITIVE_KEY_FRAGMENTS = (
    "password",
    "secret",
    "token",
    "authorization",
    "api_key",
    "credential",
)


class AuditNotFoundError(Exception):
    """Raised when an audit log does not exist in the caller's organization."""


class AuditValidationError(Exception):
    """Raised when audit query parameters (e.g. date range) are invalid."""


def _sanitize_value(value: Any) -> Any:
    if isinstance(value, dict):
        return _sanitize_metadata(value)
    if isinstance(value, list):
        return [_sanitize_value(item) for item in value]
    if isinstance(value, UUID):
        return str(value)
    return value


def _sanitize_metadata(data: dict[str, Any] | None) -> dict[str, Any] | None:
    if data is None:
        return None
    sanitized: dict[str, Any] = {}
    for key, value in data.items():
        lower_key = str(key).lower()
        if any(frag in lower_key for frag in _SENSITIVE_KEY_FRAGMENTS):
            continue
        sanitized[key] = _sanitize_value(value)
    return sanitized


def record_audit_log(
    db: Session,
    *,
    organization_id: UUID,
    actor_user_id: UUID,
    action: str,
    resource_type: str,
    resource_id: UUID,
    metadata: dict[str, Any] | None = None,
) -> AuditLog:
    """Add an audit log entry to the current SQLAlchemy session without committing.

    The caller's business transaction is responsible for committing or rolling back.
    """
    entry = AuditLog(
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        event_metadata=_sanitize_metadata(metadata),
    )
    db.add(entry)
    return entry


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None or dt.utcoffset() is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def list_audit_logs(
    db: Session,
    *,
    organization_id: UUID,
    skip: int = 0,
    limit: int = 50,
    action: str | None = None,
    resource_type: str | None = None,
    resource_id: UUID | None = None,
    start_date: datetime | None = None,
    end_date: datetime | None = None,
) -> list[AuditLog]:
    """List audit logs scoped to the organization, ordered newest-first."""
    utc_start = _ensure_utc(start_date) if start_date is not None else None
    utc_end = _ensure_utc(end_date) if end_date is not None else None

    if utc_start is not None and utc_end is not None and utc_start > utc_end:
        raise AuditValidationError("start_date cannot be after end_date.")

    stmt = select(AuditLog).where(AuditLog.organization_id == organization_id)

    if action:
        stmt = stmt.where(AuditLog.action == action.strip().upper())
    if resource_type:
        stmt = stmt.where(AuditLog.resource_type == resource_type.strip().upper())
    if resource_id is not None:
        stmt = stmt.where(AuditLog.resource_id == resource_id)
    if utc_start is not None:
        stmt = stmt.where(AuditLog.occurred_at >= utc_start)
    if utc_end is not None:
        stmt = stmt.where(AuditLog.occurred_at <= utc_end)

    stmt = (
        stmt.order_by(AuditLog.occurred_at.desc(), AuditLog.id.desc())
        .offset(skip)
        .limit(limit)
    )
    return list(db.scalars(stmt).all())


def get_audit_log_by_id(
    db: Session,
    *,
    organization_id: UUID,
    audit_log_id: UUID,
) -> AuditLog:
    """Retrieve a single audit log strictly within the caller's organization."""
    entry = db.scalar(
        select(AuditLog).where(
            AuditLog.id == audit_log_id,
            AuditLog.organization_id == organization_id,
        )
    )
    if entry is None:
        raise AuditNotFoundError("Audit log not found.")
    return entry
