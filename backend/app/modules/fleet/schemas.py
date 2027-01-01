from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.modules.fleet.models import DriverEmploymentStatus, VehicleOperationalStatus


def _normalize_code(value: object) -> object:
    if isinstance(value, str):
        return value.strip().upper()
    return value


def _strip_text(value: object) -> object:
    if isinstance(value, str):
        return value.strip()
    return value


def _validate_vehicle_year(value: int | None) -> int | None:
    if value is not None:
        current_year = datetime.now(UTC).year
        if value < 1950 or value > current_year:
            raise ValueError(f"Year must be between 1950 and {current_year}.")
    return value


class DriverCreateRequest(BaseModel):
    """Payload to create a driver within the authenticated organization."""

    full_name: str = Field(min_length=1, max_length=255)
    phone: str | None = Field(default=None, max_length=50)
    license_number: str = Field(min_length=1, max_length=100)
    license_expiry_date: date | None = None
    user_id: UUID | None = None
    employment_status: DriverEmploymentStatus = DriverEmploymentStatus.ACTIVE

    @field_validator("full_name", mode="before")
    @classmethod
    def strip_full_name(cls, value: object) -> object:
        return _strip_text(value)

    @field_validator("license_number", mode="before")
    @classmethod
    def normalize_license(cls, value: object) -> object:
        return _normalize_code(value)


class DriverUpdateRequest(BaseModel):
    """Payload to update a driver profile. Employment status changes must be explicit."""

    full_name: str | None = Field(default=None, min_length=1, max_length=255)
    phone: str | None = Field(default=None, max_length=50)
    license_number: str | None = Field(default=None, min_length=1, max_length=100)
    license_expiry_date: date | None = None
    user_id: UUID | None = None
    employment_status: DriverEmploymentStatus | None = None

    @field_validator("full_name", mode="before")
    @classmethod
    def strip_full_name(cls, value: object) -> object:
        return _strip_text(value)

    @field_validator("license_number", mode="before")
    @classmethod
    def normalize_license(cls, value: object) -> object:
        return _normalize_code(value)


class LinkableDriverUserResponse(BaseModel):
    """Minimal user representation for ADMIN driver-account linking."""

    id: UUID
    full_name: str
    email: str
    is_active: bool

    model_config = ConfigDict(from_attributes=True)


class DriverResponse(BaseModel):
    """Public representation of a driver."""

    id: UUID
    organization_id: UUID
    user_id: UUID | None
    full_name: str
    phone: str | None
    license_number: str
    license_expiry_date: date | None
    employment_status: DriverEmploymentStatus
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class VehicleCreateRequest(BaseModel):
    """Payload to create a vehicle within the authenticated organization."""

    registration_number: str = Field(min_length=1, max_length=64)
    make: str | None = Field(default=None, max_length=100)
    model: str | None = Field(default=None, max_length=100)
    year: int | None = None
    capacity_kg: Decimal | None = Field(
        default=None, gt=0, max_digits=10, decimal_places=2
    )
    operational_status: VehicleOperationalStatus = VehicleOperationalStatus.ACTIVE

    @field_validator("registration_number", mode="before")
    @classmethod
    def normalize_registration(cls, value: object) -> object:
        return _normalize_code(value)

    @field_validator("year")
    @classmethod
    def validate_year(cls, value: int | None) -> int | None:
        return _validate_vehicle_year(value)


class VehicleUpdateRequest(BaseModel):
    """Payload to update a vehicle within the authenticated organization."""

    registration_number: str | None = Field(default=None, min_length=1, max_length=64)
    make: str | None = Field(default=None, max_length=100)
    model: str | None = Field(default=None, max_length=100)
    year: int | None = None
    capacity_kg: Decimal | None = Field(
        default=None, gt=0, max_digits=10, decimal_places=2
    )
    operational_status: VehicleOperationalStatus | None = None

    @field_validator("registration_number", mode="before")
    @classmethod
    def normalize_registration(cls, value: object) -> object:
        return _normalize_code(value)

    @field_validator("year")
    @classmethod
    def validate_year(cls, value: int | None) -> int | None:
        return _validate_vehicle_year(value)


class VehicleResponse(BaseModel):
    """Public representation of a vehicle."""

    id: UUID
    organization_id: UUID
    registration_number: str
    make: str | None
    model: str | None
    year: int | None
    capacity_kg: Decimal | None
    operational_status: VehicleOperationalStatus
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)
