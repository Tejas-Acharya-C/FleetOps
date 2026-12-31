import uuid
from datetime import datetime
from decimal import Decimal
from enum import Enum

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.modules.auth.models import utc_now


class ShipmentStatus(str, Enum):
    """Lifecycle status of a shipment."""

    CREATED = "CREATED"
    READY_FOR_DISPATCH = "READY_FOR_DISPATCH"
    ASSIGNED = "ASSIGNED"
    PICKED_UP = "PICKED_UP"
    IN_TRANSIT = "IN_TRANSIT"
    OUT_FOR_DELIVERY = "OUT_FOR_DELIVERY"
    DELIVERED = "DELIVERED"
    DELIVERY_FAILED = "DELIVERY_FAILED"
    CANCELLED = "CANCELLED"


class ExceptionStatus(str, Enum):
    """Resolution status of a shipment exception."""

    OPEN = "OPEN"
    RESOLVED = "RESOLVED"


class Shipment(Base):
    """Core shipment record owned by an organization and linked to a customer."""

    __tablename__ = "shipments"
    __table_args__ = (
        ForeignKeyConstraint(
            ["customer_id", "organization_id"],
            ["customers.id", "customers.organization_id"],
            name="fk_shipments_customer_id_organization_id",
            ondelete="RESTRICT",
        ),
        UniqueConstraint(
            "organization_id",
            "reference_number",
            name="uq_shipments_organization_reference_number",
        ),
        UniqueConstraint(
            "id",
            "organization_id",
            name="uq_shipments_id_organization_id",
        ),
        CheckConstraint(
            "weight_kg IS NULL OR weight_kg > 0",
            name="ck_shipments_weight_kg_positive",
        ),
        Index("ix_shipments_organization_id_status", "organization_id", "status"),
        Index("ix_shipments_organization_id_customer_id", "organization_id", "customer_id"),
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
    customer_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        nullable=False,
    )
    reference_number: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    origin_address: Mapped[str] = mapped_column(String(500), nullable=False)
    destination_address: Mapped[str] = mapped_column(String(500), nullable=False)
    weight_kg: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    status: Mapped[ShipmentStatus] = mapped_column(
        SAEnum(ShipmentStatus, name="shipment_status"),
        nullable=False,
        default=ShipmentStatus.CREATED,
        server_default=text("'CREATED'"),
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


class Assignment(Base):
    """Links one shipment to one driver and one vehicle while preserving history."""

    __tablename__ = "assignments"
    __table_args__ = (
        ForeignKeyConstraint(
            ["shipment_id", "organization_id"],
            ["shipments.id", "shipments.organization_id"],
            name="fk_assignments_shipment_id_organization_id",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["driver_id", "organization_id"],
            ["drivers.id", "drivers.organization_id"],
            name="fk_assignments_driver_id_organization_id",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["vehicle_id", "organization_id"],
            ["vehicles.id", "vehicles.organization_id"],
            name="fk_assignments_vehicle_id_organization_id",
            ondelete="RESTRICT",
        ),
        UniqueConstraint(
            "id",
            "organization_id",
            name="uq_assignments_id_organization_id",
        ),
        Index("ix_assignments_organization_id_shipment_id", "organization_id", "shipment_id"),
        Index(
            "uq_assignments_active_shipment",
            "shipment_id",
            unique=True,
            postgresql_where=text("released_at IS NULL"),
        ),
        Index(
            "uq_assignments_active_driver",
            "driver_id",
            unique=True,
            postgresql_where=text("released_at IS NULL"),
        ),
        Index(
            "uq_assignments_active_vehicle",
            "vehicle_id",
            unique=True,
            postgresql_where=text("released_at IS NULL"),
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
    shipment_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        nullable=False,
    )
    driver_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        nullable=False,
    )
    vehicle_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        nullable=False,
    )
    assigned_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        server_default=text("CURRENT_TIMESTAMP"),
    )
    released_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    release_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)


class ShipmentEvent(Base):
    """Append-only operational and lifecycle event log for a shipment."""

    __tablename__ = "shipment_events"
    __table_args__ = (
        ForeignKeyConstraint(
            ["shipment_id", "organization_id"],
            ["shipments.id", "shipments.organization_id"],
            name="fk_shipment_events_shipment_id_organization_id",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["performed_by_user_id", "organization_id"],
            ["users.id", "users.organization_id"],
            name="fk_shipment_events_user_id_organization_id",
            ondelete="RESTRICT",
        ),
        Index(
            "ix_shipment_events_org_shipment_received",
            "organization_id",
            "shipment_id",
            "received_at",
        ),
        Index(
            "uq_shipment_events_org_shipment_idempotency_key",
            "organization_id",
            "shipment_id",
            "idempotency_key",
            unique=True,
            postgresql_where=text("idempotency_key IS NOT NULL"),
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
    shipment_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        nullable=False,
    )
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    event_timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        server_default=text("CURRENT_TIMESTAMP"),
    )
    performed_by_user_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        nullable=False,
    )
    description: Mapped[str | None] = mapped_column(String(500), nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    payload_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)


class ShipmentException(Base):
    """Operational exception (such as a failed delivery attempt) for a shipment."""

    __tablename__ = "exceptions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["shipment_id", "organization_id"],
            ["shipments.id", "shipments.organization_id"],
            name="fk_exceptions_shipment_id_organization_id",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["resolved_by_user_id", "organization_id"],
            ["users.id", "users.organization_id"],
            name="fk_exceptions_resolved_by_user_id_organization_id",
            ondelete="RESTRICT",
        ),
        Index("ix_exceptions_org_status", "organization_id", "status"),
        Index("ix_exceptions_org_shipment_id", "organization_id", "shipment_id"),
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
    shipment_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        nullable=False,
    )
    exception_type: Mapped[str] = mapped_column(String(64), nullable=False)
    reason: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    status: Mapped[ExceptionStatus] = mapped_column(
        SAEnum(ExceptionStatus, name="exception_status"),
        nullable=False,
        default=ExceptionStatus.OPEN,
        server_default=text("'OPEN'"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        server_default=text("CURRENT_TIMESTAMP"),
    )
    resolved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    resolved_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        nullable=True,
    )
    resolution_notes: Mapped[str | None] = mapped_column(String(1000), nullable=True)
