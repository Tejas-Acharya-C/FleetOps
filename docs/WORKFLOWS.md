# FleetOps — Operational Workflows

## 1. Authentication & Bootstrap

- **Bootstrap:** `python -m app.modules.auth.bootstrap` reads `BOOTSTRAP_ORG_NAME`, `BOOTSTRAP_ADMIN_EMAIL`, and `BOOTSTRAP_ADMIN_PASSWORD`, creating the initial `Organization` and `ADMIN` `User` in one transaction. Re-running is idempotent and does not overwrite existing credentials.
- **Login (`POST /api/v1/auth/login`):** Normalizes email, verifies Argon2 password hash, checks `user.is_active` and `organization.is_active`, records `LOGIN_SUCCESS` in `audit_logs`, and returns a bearer JWT. Invalid credentials or inactive accounts return a generic `401`.
- **Session Restoration (`GET /api/v1/auth/me`):** Returns the authenticated user's profile and role from PostgreSQL.

## 2. Role Permissions

| Operation | ADMIN | DISPATCHER | DRIVER |
| --- | --- | --- | --- |
| Manage users (`/api/v1/users`) | Yes | No | No |
| Manage drivers, vehicles, customers | Yes | Yes | No |
| Create, update, ready, assign, release, cancel, retry shipments | Yes | Yes | No |
| View shipments, assignments, events | Yes | Yes | Active assignments only |
| Submit tracking, delivery, failure (`/tracking`) | No | No | Active assignment only |
| List and resolve exceptions (`/api/v1/exceptions`) | Yes | Yes | No |
| View audit history (`/api/v1/audit-logs`) | Yes | Yes | No |

Cross-organization resource lookups return `404 Not Found`.

## 3. Fleet & Customer Rules

- **Drivers:** `employment_status` (`ACTIVE`, `ON_LEAVE`, `INACTIVE`, `TERMINATED`) is separate from dispatch availability. Only `ADMIN` can link or unlink a `DRIVER` user account (`user_id`); `DISPATCHER` requests attempting to set or change `user_id` receive `403`. Soft deactivation (`DELETE /api/v1/drivers/{id}`) sets `INACTIVE` without deactivating any linked `User`. `TERMINATED` is terminal and cannot transition back to `ACTIVE`, `INACTIVE`, or `ON_LEAVE` (`409`). Drivers, linked driver users, and vehicles with an active assignment (`released_at IS NULL`) cannot be deactivated, have their operational/employment status changed from `ACTIVE`, or have `user_id` unlinked/re-linked (`409`) until the assignment is released or completed.
- **Vehicles:** `operational_status` (`ACTIVE`, `MAINTENANCE`, `OUT_OF_SERVICE`) is separate from dispatch availability. Soft deactivation sets `OUT_OF_SERVICE`.
- **Customers:** Business records only (no login). Soft deactivation sets `is_active = False`; inactive customers cannot be used for new shipments (`409`).

## 4. Shipment Lifecycle

Normal flow:
`CREATED` → `READY_FOR_DISPATCH` → `ASSIGNED` → `PICKED_UP` → `IN_TRANSIT` → `OUT_FOR_DELIVERY` → `DELIVERED`

Alternative outcomes:
- `DELIVERY_FAILED` (from `PICKED_UP`, `IN_TRANSIT`, or `OUT_FOR_DELIVERY`)
- `CANCELLED` (from `CREATED`, `READY_FOR_DISPATCH`, or `ASSIGNED`; releases active assignment if `ASSIGNED`)

## 5. Dispatch & Release

1. `POST /api/v1/shipments/{id}/ready-for-dispatch` transitions `CREATED` → `READY_FOR_DISPATCH` and records `ShipmentEvent` + `SHIPMENT_READY_FOR_DISPATCH` `AuditLog` atomically.
2. `POST /api/v1/shipments/{id}/assign` locks `Shipment`, `Driver`, `Vehicle`, and linked `User` (`FOR UPDATE`), verifies `Driver.employment_status == ACTIVE`, non-null `Driver.user_id` linked to an active `DRIVER` user, `Vehicle.operational_status == ACTIVE`, no active assignments (`released_at IS NULL`), and `weight_kg <= capacity_kg` when both exist, then inserts `Assignment`, sets `ASSIGNED`, and logs `ShipmentEvent` + `AuditLog` atomically.
3. `PATCH /api/v1/shipments/{id}` while `ASSIGNED` rejects clearing `weight_kg` to `null` (`409`) and validates any updated `weight_kg` against the locked assigned vehicle's `capacity_kg`.
4. `POST /api/v1/shipments/{id}/release` sets `released_at` and `release_reason` on the active `Assignment` and returns the shipment to `READY_FOR_DISPATCH`. Previous assignment rows are never overwritten.

## 6. Tracking, Delivery, Exceptions & Retry

- **Tracking (`POST /api/v1/shipments/{id}/tracking`):** Only the currently assigned `DRIVER` with `Driver.employment_status == ACTIVE` may submit updates. `event_timestamp` (client UTC) and `received_at` (server UTC) are stored separately.
- **Delayed Historical Events:** `PICKED_UP` arriving while `IN_TRANSIT`, or `PICKED_UP`/`IN_TRANSIT` arriving while `OUT_FOR_DELIVERY`, is recorded in `shipment_events` without regressing `shipments.status`.
- **Idempotency:** Same `(organization_id, shipment_id, idempotency_key)` and actor + matching SHA-256 payload hash replays the original event without duplicating side effects while the driver holds the active assignment, or for a terminal event (`DELIVERED` / `DELIVERY_FAILED`) that released that driver's latest assignment when no new assignment exists. Mismatched payload returns `409`; another driver, a non-terminal post-release replay, or an old driver after shipment reassignment receives `403`.
- **Delivery Completion (`DELIVERED`):** Requires `OUT_FOR_DELIVERY`; updates status, releases active assignment (`release_reason = "DELIVERED"`), and records `ShipmentEvent` + `DELIVERY_COMPLETED` audit log atomically.
- **Failed Delivery (`DELIVERY_FAILED`):** Requires `PICKED_UP`, `IN_TRANSIT`, or `OUT_FOR_DELIVERY` and a non-empty `description`; updates status, releases active assignment (`release_reason = "DELIVERY_FAILED"`), creates an `OPEN` `ShipmentException`, and records `ShipmentEvent` + `DELIVERY_FAILED` audit log atomically.
- **Exception Resolution & Retry:** `ADMIN` or `DISPATCHER` resolves an `OPEN` exception via `POST /api/v1/exceptions/{id}/resolve` with `resolution_notes` (does not auto-retry). `POST /api/v1/shipments/{id}/retry` requires `DELIVERY_FAILED` and zero `OPEN` exceptions, returning the shipment to `READY_FOR_DISPATCH` for a new dispatch assignment.

## 7. Audit History

- `GET /api/v1/audit-logs` and `GET /api/v1/audit-logs/{id}` are append-only (`POST`/`PATCH`/`DELETE` return `405`), scoped to `organization_id`, ordered newest-first, and filterable by `action`, `resource_type`, `resource_id`, `start_date`, and `end_date`.
