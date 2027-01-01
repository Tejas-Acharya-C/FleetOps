from datetime import datetime
from decimal import Decimal
from enum import Enum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.modules.shipments.models import ExceptionStatus, ShipmentStatus


class TrackingEventType(str, Enum):
    """Allowed driver-submitted delivery progress events."""

    PICKED_UP = "PICKED_UP"
    IN_TRANSIT = "IN_TRANSIT"
    OUT_FOR_DELIVERY = "OUT_FOR_DELIVERY"
    DELIVERED = "DELIVERED"
    DELIVERY_FAILED = "DELIVERY_FAILED"


def _normalize_reference(value: object) -> object:
    if isinstance(value, str):
        return value.strip().upper()
    return value


def _strip_text(value: object) -> object:
    if isinstance(value, str):
        return value.strip()
    return value


class ShipmentCreateRequest(BaseModel):
    """Payload to create a shipment in CREATED status."""

    customer_id: UUID
    reference_number: str = Field(min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=2000)
    origin_address: str = Field(min_length=1, max_length=500)
    destination_address: str = Field(min_length=1, max_length=500)
    weight_kg: Decimal | None = Field(
        default=None, gt=0, max_digits=10, decimal_places=2
    )

    @field_validator("origin_address", "destination_address", mode="before")
    @classmethod
    def strip_required_addresses(cls, value: object) -> object:
        return _strip_text(value)

    @field_validator("reference_number", mode="before")
    @classmethod
    def normalize_ref(cls, value: object) -> object:
        return _normalize_reference(value)


class ShipmentUpdateRequest(BaseModel):
    """Permitted editable fields on a shipment (never status, customer, or org)."""

    description: str | None = Field(default=None, max_length=2000)
    origin_address: str | None = Field(default=None, min_length=1, max_length=500)
    destination_address: str | None = Field(default=None, min_length=1, max_length=500)
    weight_kg: Decimal | None = Field(
        default=None, gt=0, max_digits=10, decimal_places=2
    )

    @field_validator("origin_address", "destination_address", mode="before")
    @classmethod
    def strip_required_addresses(cls, value: object) -> object:
        return _strip_text(value)


class DispatchRequest(BaseModel):
    """Payload to assign one driver and one vehicle to a READY_FOR_DISPATCH shipment."""

    driver_id: UUID
    vehicle_id: UUID


class ReleaseRequest(BaseModel):
    """Optional reason when releasing an active assignment."""

    reason: str | None = Field(default=None, max_length=255)


class CancelRequest(BaseModel):
    """Optional reason when cancelling a shipment."""

    reason: str | None = Field(default=None, max_length=255)


class ShipmentResponse(BaseModel):
    """Public representation of a shipment."""

    id: UUID
    organization_id: UUID
    customer_id: UUID
    reference_number: str
    description: str | None
    origin_address: str
    destination_address: str
    weight_kg: Decimal | None
    status: ShipmentStatus
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class AssignmentResponse(BaseModel):
    """Public representation of a shipment assignment."""

    id: UUID
    organization_id: UUID
    shipment_id: UUID
    driver_id: UUID
    vehicle_id: UUID
    assigned_at: datetime
    released_at: datetime | None
    release_reason: str | None

    model_config = ConfigDict(from_attributes=True)


class ShipmentEventResponse(BaseModel):
    """Public representation of an append-only shipment event."""

    id: UUID
    organization_id: UUID
    shipment_id: UUID
    event_type: str
    event_timestamp: datetime
    received_at: datetime
    performed_by_user_id: UUID
    description: str | None
    idempotency_key: str | None = None

    model_config = ConfigDict(from_attributes=True)


class TrackingSubmissionRequest(BaseModel):
    """Driver-submitted tracking progress update with required idempotency key."""

    event_type: TrackingEventType
    event_timestamp: datetime
    description: str | None = Field(default=None, max_length=500)
    idempotency_key: str = Field(min_length=1, max_length=255)

    @field_validator("event_timestamp")
    @classmethod
    def require_timezone_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("event_timestamp must be timezone-aware.")
        return value

    @field_validator("idempotency_key")
    @classmethod
    def strip_idempotency_key(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("idempotency_key cannot be blank.")
        return stripped


class ExceptionResolveRequest(BaseModel):
    """Payload to resolve an OPEN shipment exception."""

    resolution_notes: str = Field(min_length=1, max_length=1000)

    @field_validator("resolution_notes")
    @classmethod
    def strip_notes(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("resolution_notes cannot be blank.")
        return stripped


class ShipmentExceptionResponse(BaseModel):
    """Public representation of a shipment operational exception."""

    id: UUID
    organization_id: UUID
    shipment_id: UUID
    exception_type: str
    reason: str
    description: str | None
    status: ExceptionStatus
    created_at: datetime
    resolved_at: datetime | None
    resolved_by_user_id: UUID | None
    resolution_notes: str | None

    model_config = ConfigDict(from_attributes=True)
