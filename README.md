
# OpsDesk

**IT Operations and Service Management Platform**

OpsDesk is a platform designed to manage IT operations,
support requests, incidents, and infrastructure assets.

## Project Goals

- Centralize IT support operations.
- Manage incidents and service requests.
- Track IT assets.
- Provide operational metrics and dashboards.
- Build a scalable and maintainable application.

## Technology Stack

| Component | Technology | Status |
|---|---|---|
| Backend | Python / FastAPI | Implemented |
| Database and migrations | PostgreSQL / SQLAlchemy / Alembic | Implemented |
| Frontend | React / TypeScript | Planned |
| Containers | Docker | Planned |
| Orchestration | Kubernetes | Planned |
| CI/CD | GitHub Actions | Planned |

## Documentation

- [Architecture](docs/architecture.md)
- [Architecture Decisions](docs/decisions.md)
- [Development Roadmap](docs/roadmap.md)

## Project Status

Backend foundation implemented: FastAPI application, validated environment configuration, PostgreSQL connectivity, SQLAlchemy session management, and Alembic migration infrastructure. The initial Users/Auth schema, login, refresh rotation, logout, persisted role checks, and controlled first-administrator provisioning are implemented. Incident workflows remain planned.

## Backend local development

Requirements: Python 3.11 or newer.

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'
cp .env.example .env
uvicorn app.main:create_app --factory --reload
```

The application reads `OPSDESK_APP_ENV` from the environment or `.env` and
accepts `development`, `test`, or `production`. Configuration is validated
when the application starts. `.env` is local configuration and must not be
committed; `.env.example` contains only fictitious defaults.

JWT configuration requires `OPSDESK_JWT_SECRET`, `OPSDESK_JWT_ISSUER`, and
`OPSDESK_JWT_AUDIENCE`. Generate a local 256-bit secret with:

```bash
python -c 'import secrets; print(secrets.token_urlsafe(32))'
```

Put the generated value in your untracked `.env`. The algorithm is restricted
to HS256, and access tokens last 15 minutes by default. See
[architecture](docs/architecture.md) for claims, validation, and limitations.

PostgreSQL is configured with `OPSDESK_DATABASE_URL`, using the
`postgresql+psycopg://` scheme. `OPSDESK_DB_POOL_RECYCLE` sets the SQLAlchemy
connection lifetime in seconds (default: `1800`); set it below the database or
proxy connection lifetime when that limit is known. The pool uses 5 persistent
connections, up to 5 overflow connections, a 30-second timeout, and pre-ping.
The pool is per application process, so account for each worker and replica.

Migrations are an explicit operator action and do not run when the API starts:

```bash
alembic upgrade head
alembic current
```

The initial Alembic revision is intentionally empty and records a version
baseline. Migration `0002_users_auth` creates the initial `users`,
`auth_sessions`, and `auth_refresh_tokens` tables. Argon2id password hashing
and isolated access JWT issuance/validation are implemented. Login, refresh,
logout, persisted role authorization dependencies, and controlled first-admin
provisioning are available. The API has no administrative business endpoint
yet, so the RBAC dependency is ready for the first real privileged operation.

To provision the first administrator, apply migrations and invoke the explicit
operator command from an activated environment:

```bash
alembic upgrade head
opsdesk-admin provision-first-admin
```

The command prompts for name and normalized email; password input is hidden and
confirmed interactively, never accepted as a command-line option. It uses the
validated `.env` database settings, Argon2id, and a PostgreSQL transaction-scoped
advisory lock. It only runs while the `users` table is empty, never promotes an
existing account, and refuses to run after any account has been created.

Health endpoints:

- `GET http://127.0.0.1:8000/api/v1/health/live` — process liveness.
- `GET http://127.0.0.1:8000/api/v1/health/ready` — readiness. It checks
  PostgreSQL availability by running `SELECT 1`.

Run the automated tests with:

```bash
pytest
```

PostgreSQL integration tests run only when
`OPSDESK_TEST_DATABASE_URL` points to a dedicated, empty PostgreSQL database
using the same `postgresql+psycopg://` driver. They apply the migration, check
readiness against the database, and downgrade to `base`; Alembic retains its
internal `alembic_version` table with no revision recorded. Never point this
variable at a database with data you need to retain.

If startup fails with a configuration validation error, check that
`OPSDESK_APP_ENV` and `OPSDESK_DATABASE_URL` are set to valid values.
Liveness does not contact PostgreSQL; readiness runs `SELECT 1` and responds
with HTTP 503 and a generic status if PostgreSQL is unavailable.

## License

To be defined.
