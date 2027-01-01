# FleetOps — Architecture

## 1. Architectural Overview

FleetOps is a modular monolith built with FastAPI, synchronous SQLAlchemy 2.x, PostgreSQL 16, and a React + TypeScript SPA served behind Nginx. Domain modules (`auth`, `fleet`, `customers`, `shipments`, `audit`) share a single PostgreSQL database and coordinate through Python service calls within explicit database transactions.

A modular monolith avoids distributed transaction complexity, message brokers, and network latency between services while maintaining clean module boundaries (`models.py`, `schemas.py`, `service.py`, `router.py`).

## 2. Request Lifecycle

1. Nginx serves static frontend assets and reverse-proxies `/api/` and `/health` to the FastAPI container (`backend:8000`).
2. FastAPI validates request bodies and query parameters with Pydantic v2.
3. `get_current_user` decodes the bearer JWT, loads the `User` and `Organization` from PostgreSQL, and rejects inactive users or inactive organizations (`401`).
4. `require_roles` verifies the user's database role (`403` on mismatch).
5. `get_current_organization_id` provides the server-derived `organization_id` to the service layer.
6. The service layer executes business rules, locks rows where required, persists changes and `AuditLog` entries in one transaction, and commits or rolls back atomically.

## 3. Database Schema (10 Core Tables)

All tables use UUID primary keys and timezone-aware UTC timestamps.

1. **`organizations`**: `id`, `name`, `is_active`, `created_at`, `updated_at`.
2. **`users`**: `id`, `organization_id` (FK -> `organizations.id`), `full_name`, `email` (`UNIQUE`), `password_hash` (Argon2), `role` (`user_role` enum), `is_active`, `created_at`, `updated_at`. Composite `UNIQUE (id, organization_id)`.
3. **`drivers`**: `id`, `organization_id` (FK), `user_id` (nullable), `full_name`, `phone`, `license_number`, `license_expiry_date`, `employment_status` (`driver_employment_status`), `created_at`, `updated_at`. Composite FK `(user_id, organization_id) -> users(id, organization_id)`, `UNIQUE (organization_id, license_number)`, partial `UNIQUE (organization_id, user_id) WHERE user_id IS NOT NULL`, `UNIQUE (id, organization_id)`.
4. **`vehicles`**: `id`, `organization_id` (FK), `registration_number`, `make`, `model`, `year`, `capacity_kg` (`NUMERIC(10,2)` > 0), `operational_status` (`vehicle_operational_status`), `created_at`, `updated_at`. `UNIQUE (organization_id, registration_number)`, `UNIQUE (id, organization_id)`.
5. **`customers`**: `id`, `organization_id` (FK), `company_name`, `contact_person`, `email`, `phone`, `address_line`, `city`, `state`, `postal_code`, `country`, `is_active`, `created_at`, `updated_at`. `UNIQUE (id, organization_id)`.
6. **`shipments`**: `id`, `organization_id` (FK), `customer_id`, `reference_number`, `description`, `origin_address`, `destination_address`, `weight_kg` (`NUMERIC(10,2)` > 0), `status` (`shipment_status`), `created_at`, `updated_at`. Composite FK `(customer_id, organization_id) -> customers(id, organization_id)`, `UNIQUE (organization_id, reference_number)`, `UNIQUE (id, organization_id)`.
7. **`assignments`**: `id`, `organization_id` (FK), `shipment_id`, `driver_id`, `vehicle_id`, `assigned_at`, `released_at`, `release_reason`. Composite FKs to `shipments`, `drivers`, and `vehicles`; `UNIQUE (id, organization_id)`; three partial unique indexes (`WHERE released_at IS NULL`) on `(shipment_id)`, `(driver_id)`, and `(vehicle_id)`.
8. **`shipment_events`**: `id`, `organization_id` (FK), `shipment_id`, `event_type`, `event_timestamp`, `received_at`, `performed_by_user_id`, `description`, `idempotency_key`, `payload_hash`. Composite FKs to `shipments` and `users`; partial `UNIQUE (organization_id, shipment_id, idempotency_key) WHERE idempotency_key IS NOT NULL`.
9. **`exceptions`**: `id`, `organization_id` (FK), `shipment_id`, `exception_type`, `reason`, `description`, `status` (`exception_status`: `OPEN`, `RESOLVED`), `created_at`, `resolved_at`, `resolved_by_user_id`, `resolution_notes`. Composite FKs to `shipments` and `users`.
10. **`audit_logs`**: `id`, `organization_id` (FK), `actor_user_id`, `action`, `resource_type`, `resource_id`, `occurred_at`, `metadata` (`JSONB`). Composite FK `(actor_user_id, organization_id) -> users(id, organization_id)`.

## 4. Entity Relationship Diagram

```mermaid
erDiagram
    organizations ||--o{ users : has
    organizations ||--o{ drivers : employs
    organizations ||--o{ vehicles : owns
    organizations ||--o{ customers : serves
    organizations ||--o{ shipments : manages
    organizations ||--o{ assignments : tracks
    organizations ||--o{ shipment_events : records
    organizations ||--o{ exceptions : logs
    organizations ||--o{ audit_logs : audits

    users ||--o| drivers : "optional login"
    customers ||--o{ shipments : places
    shipments ||--o{ assignments : "assigned via"
    drivers ||--o{ assignments : "assigned to"
    vehicles ||--o{ assignments : "used in"
    shipments ||--o{ shipment_events : "progresses via"
    shipments ||--o{ exceptions : "encounters"
    users ||--o{ shipment_events : performs
    users ||--o{ exceptions : resolves
    users ||--o{ audit_logs : acts
```

## 5. Key Engineering Decisions

- **Server-Derived Tenant Context:** JWTs carry only `sub`, `iat`, and `exp`. Reloading `User` + `Organization` on every request ensures deactivated users or organizations lose access immediately and prevents client-supplied `organization_id` or `role` tampering. Composite foreign keys prevent cross-organization links at the database level.
- **Transactional Dispatch & Concurrency Control:** `dispatch_shipment` locks `Shipment`, `Driver`, `Vehicle`, and linked `User` rows in consistent order using `SELECT ... FOR UPDATE`, validates eligibility and capacity, inserts the `Assignment`, updates `shipments.status`, records `ShipmentEvent` and `AuditLog`, and commits atomically. Partial unique indexes (`WHERE released_at IS NULL`) act as the final database-level guard against concurrent double-booking.
- **Tracking Idempotency:** `submit_tracking_event` locks the `Shipment`, `Driver`, and active `Assignment` (if present), verifies actor ownership (`existing_event.performed_by_user_id == current_user.id`) on replay, and compares a deterministic SHA-256 hash of `(shipment_id, event_type, event_timestamp_utc, normalized_description)`. Terminal events (`DELIVERED`, `DELIVERY_FAILED`) can be replayed by the completing driver when no new assignment exists; other drivers or reassigned shipments receive `403`. Concurrent duplicate inserts recover cleanly from `IntegrityError`.
- **Transactional Audit Logging:** `record_audit_log` adds `AuditLog` entries to the active SQLAlchemy session without committing, guaranteeing that rolled-back mutations never leave orphan audit records. `_sanitize_metadata` recursively strips sensitive keys across nested dictionaries and lists.
- **Deployment Topology:** `docker-compose.yml` binds PostgreSQL to `127.0.0.1` only, runs FastAPI as a non-root user (`fleetops`), and exposes only the Nginx `frontend` container (`8080:80`).
