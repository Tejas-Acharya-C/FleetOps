import uuid
from datetime import date, datetime
from decimal import Decimal
from enum import Enum

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.modules.auth.models import utc_now


class DriverEmploymentStatus(str, Enum):
    """Employment relationship status (distinct from dispatch availability)."""

    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"
    ON_LEAVE = "ON_LEAVE"
    TERMINATED = "TERMINATED"


class VehicleOperationalStatus(str, Enum):
    """Physical/operational readiness status (distinct from dispatch availability)."""

    ACTIVE = "ACTIVE"
    MAINTENANCE = "MAINTENANCE"
    OUT_OF_SERVICE = "OUT_OF_SERVICE"


class Driver(Base):
    """Driver employment and licensing profile owned by an organization."""

    __tablename__ = "drivers"
    __table_args__ = (
        ForeignKeyConstraint(
            ["user_id", "organization_id"],
            ["users.id", "users.organization_id"],
            name="fk_drivers_user_id_organization_id",
            ondelete="RESTRICT",
        ),
        UniqueConstraint(
            "organization_id",
            "license_number",
            name="uq_drivers_organization_license_number",
        ),
        UniqueConstraint(
            "id",
            "organization_id",
            name="uq_drivers_id_organization_id",
        ),
        Index("ix_drivers_organization_id", "organization_id"),
        Index(
            "uq_drivers_organization_user_id",
            "organization_id",
            "user_id",
            unique=True,
            postgresql_where=text("user_id IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        nullable=True,
    )
    full_name: Mapped[str] = mapped_column(String(255), nullable=False)
    phone: Mapped[str | None] = mapped_column(String(50), nullable=True)
    license_number: Mapped[str] = mapped_column(String(100), nullable=False)
    license_expiry_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    employment_status: Mapped[DriverEmploymentStatus] = mapped_column(
        SAEnum(DriverEmploymentStatus, name="driver_employment_status"),
        nullable=False,
        default=DriverEmploymentStatus.ACTIVE,
        server_default=text("'ACTIVE'"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        server_default=text("CURRENT_TIMESTAMP"),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
        server_default=text("CURRENT_TIMESTAMP"),
    )


class Vehicle(Base):
    """Fleet vehicle owned by an organization."""

    __tablename__ = "vehicles"
    __table_args__ = (
        UniqueConstraint(
            "organization_id",
            "registration_number",
            name="uq_vehicles_organization_registration",
        ),
        UniqueConstraint(
            "id",
            "organization_id",
            name="uq_vehicles_id_organization_id",
        ),
        CheckConstraint(
            "capacity_kg IS NULL OR capacity_kg > 0",
            name="ck_vehicles_capacity_kg_positive",
        ),
        Index("ix_vehicles_organization_id", "organization_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    registration_number: Mapped[str] = mapped_column(String(64), nullable=False)
    make: Mapped[str | None] = mapped_column(String(100), nullable=True)
    model: Mapped[str | None] = mapped_column(String(100), nullable=True)
    year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    capacity_kg: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    operational_status: Mapped[VehicleOperationalStatus] = mapped_column(
        SAEnum(VehicleOperationalStatus, name="vehicle_operational_status"),
        nullable=False,
        default=VehicleOperationalStatus.ACTIVE,
        server_default=text("'ACTIVE'"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        server_default=text("CURRENT_TIMESTAMP"),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
        server_default=text("CURRENT_TIMESTAMP"),
    )
