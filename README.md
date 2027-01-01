# FleetOps

FleetOps is a multi-organization logistics and fleet operations platform for small and medium-sized logistics companies. It centralizes driver, vehicle, customer, shipment, dispatch, delivery tracking, exception, and audit workflows in a single deployable modular monolith while isolating each organization's data in PostgreSQL.

## Features

- **Authentication and Access Control:** Email/password login with Argon2 password hashing (`argon2-cffi`), signed JWT access tokens (`PyJWT`), and role-based permissions for `ADMIN`, `DISPATCHER`, and `DRIVER`.
- **Multi-Organization Data Isolation:** Server-derived `organization_id` on every operational query, reinforced by composite foreign keys across tenant-owned tables.
- **Fleet and Customer Management:** Organization-scoped CRUD and soft deactivation for drivers, vehicles, and customers, keeping driver employment status and vehicle operational status separate from dispatch availability.
- **Shipments and Dispatch:** Lifecycle management (`CREATED` to `DELIVERED`, plus `DELIVERY_FAILED` and `CANCELLED`), atomic driver/vehicle assignment using `SELECT ... FOR UPDATE` and PostgreSQL partial unique indexes, and preserved assignment history.
- **Tracking and Delivery Operations:** Driver-submitted tracking milestones with separate `event_timestamp` and server `received_at`, SHA-256 payload-normalized idempotency, delayed-event handling without status regression, failed-delivery exception creation and resolution, and explicit shipment retry.
- **Audit History:** Transactional, append-only `audit_logs` across authentication and operational mutations with recursive metadata sanitization and filterable read endpoints.

## Technology Stack

- **Backend:** Python 3.11+, FastAPI, Pydantic / Pydantic Settings, SQLAlchemy 2.x (synchronous), Alembic, `psycopg` 3, `argon2-cffi`, `PyJWT`
- **Database:** PostgreSQL 16
- **Frontend:** React 18, TypeScript, Vite, React Router
- **Testing:** Pytest, HTTPX, Vitest, React Testing Library
- **Deployment:** Docker, Docker Compose, Nginx

## Architecture

FleetOps is structured as a modular monolith (`auth`, `fleet`, `customers`, `shipments`, `audit`) backed by a single PostgreSQL database. In production, Nginx serves the built React SPA, handles client-side route fallback, and reverse-proxies `/api/` and `/health` to the FastAPI container on the internal Docker network.

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the database schema, ER diagram, and system design, and [docs/WORKFLOWS.md](docs/WORKFLOWS.md) for operational rules and state transitions.

## Project Structure

```text
FleetOps/
├── backend/
│   ├── alembic/              # Versioned PostgreSQL migrations
│   ├── app/
│   │   ├── core/             # Settings, SQLAlchemy engine/session, security
│   │   ├── modules/          # auth, fleet, customers, shipments, audit
│   │   └── main.py           # FastAPI app factory and /health endpoint
│   ├── tests/                # Pytest integration, concurrency, and RBAC suites
│   ├── Dockerfile
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── api/              # Typed HTTP client and endpoint modules
│   │   ├── app/              # App shell and role-guarded React Router routes
│   │   ├── components/       # Shared layout, status badge, and pagination components
│   │   ├── features/         # Role-based operational screens
│   │   └── test/             # Vitest + React Testing Library tests
│   ├── Dockerfile
│   ├── nginx.conf
│   └── package.json
├── docs/
│   ├── PROJECT_PLAN.md
│   ├── ARCHITECTURE.md
│   └── WORKFLOWS.md
├── docker-compose.yml
└── .env.example
```

## Getting Started

### Prerequisites

- Docker and Docker Compose
- Python 3.11+ and Node.js 22+ (required only for running tests or local non-Docker development)

### 1. Configure Environment Variables

Copy `.env.example` to `.env` at the repository root and replace placeholder secrets before running in any shared environment:

```bash
cp .env.example .env
```

Key variables in `.env.example`:
- `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_PORT`
- `DATABASE_URL`, `TEST_DATABASE_URL`
- `JWT_SECRET_KEY`, `JWT_ALGORITHM`, `JWT_ACCESS_TOKEN_EXPIRE_MINUTES`
- `BOOTSTRAP_ORG_NAME`, `BOOTSTRAP_ADMIN_EMAIL`, `BOOTSTRAP_ADMIN_PASSWORD`
- `FRONTEND_PORT`

### 2. Build and Start with Docker Compose

```bash
docker compose up -d --build --wait
```

Services:
- `postgres`: PostgreSQL 16 bound to `127.0.0.1:${POSTGRES_PORT:-5432}` with persistent volume `postgres_data`
- `backend`: FastAPI + Uvicorn on internal port `8000`
- `frontend`: Nginx serving the React SPA on `http://localhost:${FRONTEND_PORT:-8080}` and proxying `/api/` and `/health` to `backend`

Public production deployments should place TLS/HTTPS termination in front of Nginx.

### 3. Run Database Migrations and Bootstrap

Migrations are run explicitly rather than on container startup:

```bash
docker compose exec backend alembic upgrade head
docker compose exec backend python -m app.modules.auth.bootstrap
```

The bootstrap command creates the initial organization and `ADMIN` account in one transaction and exits without modifying data if already completed.

### 4. Operational Commands

```bash
# View logs
docker compose logs -f

# Stop services (preserves postgres_data volume)
docker compose down

# Back up and restore PostgreSQL
docker compose exec -T postgres pg_dump -U fleetops fleetops > fleetops_backup.sql
docker compose exec -T postgres psql -U fleetops -d fleetops < fleetops_backup.sql
```

## Running Without Docker

If PostgreSQL is running locally (configured in `.env`), you can run the backend and frontend dev servers directly:

```bash
# Backend (from repo root)
python -m venv .venv
.\.venv\Scripts\Activate.ps1   # macOS/Linux: source .venv/bin/activate
pip install -r backend/requirements.txt
cd backend
alembic upgrade head
python -m app.modules.auth.bootstrap
uvicorn app.main:app --reload
```

```bash
# Frontend (in a second terminal)
cd frontend
npm install
npm run dev
```

Vite proxies `/api` and `/health` to `http://127.0.0.1:8000` on port `5173`.

## Testing

**Backend (Pytest against dedicated `fleetops_test` PostgreSQL database):**

```bash
cd backend
python -m pytest -v
```

**Frontend (TypeScript, Vitest, and production build):**

```bash
cd frontend
npm run typecheck
npm test
npm run build
```

## API Documentation

- **Docker Compose deployment (`http://localhost:8080`):** Nginx serves the React SPA and reverse-proxies `/api/` and `/health` to the internal `backend:8000` container (`GET http://localhost:8080/health`). Backend port `8000` and Swagger UI (`/docs`) are intentionally not exposed publicly by Docker Compose.
- **Local backend development (`uvicorn app.main:app --reload`):** FastAPI Swagger UI is available at `http://localhost:8000/docs`.
- **Production configuration:** When `APP_ENV` is not `development`/`test`, `JWT_SECRET_KEY` must be set to a strong non-default secret of at least 32 characters (startup fails otherwise).

## Engineering Decisions

- **Organization Isolation:** Authenticated requests derive `organization_id` and `role` from PostgreSQL via `get_current_user`; client-supplied organization IDs are ignored, cross-organization lookups return `404`, and composite foreign keys enforce tenant boundaries at the database level.
- **Dispatch Transactions and Concurrency:** Dispatch locks `Shipment`, `Driver`, `Vehicle`, and linked `User` rows in consistent order (`SELECT ... FOR UPDATE`) and relies on PostgreSQL partial unique indexes (`WHERE released_at IS NULL`) to guarantee at most one active assignment per shipment, driver, and vehicle.
- **Tracking Idempotency:** Driver tracking requests require an `idempotency_key` hashed alongside normalized `(shipment_id, event_type, event_timestamp_utc, description)` using SHA-256 and enforced by a partial unique index on `shipment_events`. Terminal events (`DELIVERED`, `DELIVERY_FAILED`) can be safely replayed by the completing driver when no new assignment exists; the frontend preserves the pending key and timestamp across network-error retries.
- **Separated Histories:** Current shipment status (`shipments.status`), operational event timeline (`shipment_events`), driver/vehicle assignment history (`assignments`), and security/mutation accountability (`audit_logs`) are stored in separate tables.

## Current Limitations

- Dashboard summary metrics aggregate up to the latest 100 records per resource rather than using a dedicated server-side count endpoint.
- Audit log metadata is rendered inline in the audit table rather than via a separate detail view calling `GET /api/v1/audit-logs/{audit_log_id}`.
- `email-validator` rejects special-use TLDs such as `.local` and `.test` on user and login emails; use standard domains (or `.example` for templates).
- Automated browser end-to-end tests and load tests have not been run; frontend behavior is verified via Vitest (`jsdom` with mocked `fetch`) and Nginx HTTP checks.
