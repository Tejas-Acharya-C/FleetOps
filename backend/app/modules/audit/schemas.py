from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class AuditLogResponse(BaseModel):
    """Public representation of an append-only audit log entry."""

    id: UUID
    organization_id: UUID
    actor_user_id: UUID
    action: str
    resource_type: str
    resource_id: UUID
    occurred_at: datetime
    metadata: dict[str, Any] | None = Field(default=None, validation_alias="event_metadata")

    model_config = ConfigDict(from_attributes=True, populate_by_name=True)
