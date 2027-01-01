# FleetOps — Project Plan

## 1. Product Overview

FleetOps is a multi-organization logistics and fleet operations platform built as a modular monolith. Multiple logistics companies share one application instance and PostgreSQL database while keeping operational records isolated per organization.

## 2. Intended Users and Roles

| Role | Responsibilities |
| --- | --- |
| `ADMIN` | Manage organization users, manage fleet and customers, create/assign/cancel/retry shipments, resolve exceptions, and view audit logs. |
| `DISPATCHER` | Manage drivers, vehicles, and customers; create, update, dispatch, release, cancel, and retry shipments; resolve exceptions; and view audit logs. |
| `DRIVER` | View actively assigned shipments, submit chronological tracking updates, complete deliveries, and report failed deliveries. |

## 3. Core Operational Problems Addressed

- Preventing double-booking of drivers, vehicles, and shipments under concurrent dispatch requests.
- Keeping driver employment status and vehicle operational status separate from active assignment availability.
- Preserving complete assignment, shipment event, exception, and audit histories instead of overwriting state.
- Preventing duplicate or out-of-order driver tracking submissions from corrupting shipment state.
- Enforcing strict multi-organization data isolation at both the service and PostgreSQL constraint levels.

## 4. MVP Functional Scope

### Implemented in MVP
- JWT authentication (`POST /api/v1/auth/login`, `GET /api/v1/auth/me`) with Argon2 password hashing and explicit CLI bootstrap (`python -m app.modules.auth.bootstrap`).
- `ADMIN` user management (`/api/v1/users`).
- Fleet (`drivers`, `vehicles`) and `customers` CRUD with soft deactivation.
- Shipment lifecycle management, transactional dispatch, assignment release, cancellation, and assignment/event history (`/api/v1/shipments`).
- Idempotent driver tracking, delayed-event handling, delivery completion, failed delivery exception creation/resolution (`/api/v1/exceptions`), and explicit retry (`/retry`).
- Transactional append-only audit logging (`/api/v1/audit-logs`) with metadata sanitization.
- React + TypeScript + Vite operational frontend and Docker Compose + Nginx deployment.

### Explicit Exclusions
- Redis, RabbitMQ, Kafka, Celery, WebSockets, or background workers.
- Microservices, Kubernetes, or distributed locks.
- PostgreSQL Row-Level Security (RLS).
- Public self-registration, customer login portals, or refresh-token tables.
- External GPS/telematics integrations or map rendering.

## 5. Technology Stack

- **Backend:** Python, FastAPI, Pydantic, SQLAlchemy 2.x (synchronous), Alembic, `psycopg` 3, `argon2-cffi`, `PyJWT`
- **Database:** PostgreSQL 16
- **Frontend:** React, TypeScript, Vite, React Router
- **Testing:** Pytest, HTTPX, Vitest, React Testing Library
- **Deployment:** Docker, Docker Compose, Nginx

## 6. Implementation Phases

### Phase 0 — Project Blueprint *(Complete)*
Defined product scope, fixed technology stack, 10-table relational model, shipment lifecycle, and 7-phase roadmap.

### Phase 1 — Backend Foundation *(Complete)*
Configured FastAPI app factory, Pydantic Settings, synchronous SQLAlchemy 2.x engine/session/Base, Alembic migrations, Docker Compose PostgreSQL service, and `GET /health` database connectivity check.

### Phase 2 — Authentication and Multi-Organization Isolation *(Complete)*
Implemented `organizations` and `users` models, Argon2 password hashing, JWT login, `get_current_user` and `require_roles` dependencies, server-derived `organization_id`, idempotent CLI bootstrap, and `ADMIN` user management.

### Phase 3 — Fleet and Customer Management *(Complete)*
Implemented `drivers`, `vehicles`, and `customers` models, composite FK from `drivers` to `users`, normalized license/registration uniqueness, capacity/year validation, and soft deactivation.

### Phase 4 — Shipments and Dispatch *(Complete)*
Implemented `shipments`, `assignments`, and `shipment_events` models, lifecycle transitions, atomic dispatch with `SELECT ... FOR UPDATE` row locking and PostgreSQL partial unique indexes (`WHERE released_at IS NULL`), assignment release/history, and concurrency tests.

### Phase 5 — Tracking and Delivery Operations *(Complete)*
Extended `shipment_events` with `idempotency_key` and `payload_hash`, added `exceptions` table, implemented idempotent driver tracking, delayed historical event handling, delivery completion, failed delivery, exception resolution, and explicit retry.

### Phase 6 — Audit, Testing and Backend Hardening *(Complete)*
Added `audit_logs` table, transactional `record_audit_log` across authentication and operational mutations, recursive metadata sanitization, append-only `/api/v1/audit-logs` API, global `SQLAlchemyError` 500 handler, and full regression test coverage.

### Phase 7 — Frontend and Deployment *(Complete)*
Added `GET /api/v1/auth/me`, built the React + TypeScript SPA under `frontend/`, configured multi-stage Dockerfiles and Nginx reverse proxy in `docker-compose.yml`, and verified the full stack.

## 7. Implementation Refinements

The seven-phase roadmap and ten-table schema were delivered without scope expansion. During hardening and release verification, the following refinements were added:

- **Active-assignment protection:** Drivers, vehicles, and linked driver user accounts with an active assignment (`released_at IS NULL`) cannot be deactivated or have `user_id` unlinked/replaced (`409`) until the assignment is released or completed.
- **Driver-account linking controls:** `user_id` linking and unlinking are restricted to `ADMIN` (`403` for `DISPATCHER`), supported by `GET /api/v1/drivers/linkable-users`.
- **Dispatch & update invariants:** `dispatch_shipment` also locks the linked `User` row (`Shipment → Driver → Vehicle → User`) and verifies active `DRIVER` status; `PATCH /api/v1/shipments/{id}` blocks clearing `weight_kg` and checks vehicle capacity while `ASSIGNED`.
- **Terminal tracking replay:** `submit_tracking_event` permits safe idempotent replay of `DELIVERED` and `DELIVERY_FAILED` by the completing driver when no new assignment exists, while rejecting other drivers or reassigned shipments (`403`).
- **Error classification & config hardening:** `create_shipment` translates only `uq_shipments_organization_reference_number` `IntegrityError` violations to `409`; non-dev environments reject default/short JWT secrets on startup.
- **Frontend reliability:** Added `ExceptionsPage` lookup for referenced shipments beyond the initial 100, per-row in-flight action disabling, shared `PaginationControls`, and explicit labeling of the dashboard's latest-100-record summaries.
