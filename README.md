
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

| Component | Technology |
|---|---|
| Backend | Python / FastAPI |
| Frontend | React / TypeScript |
| Database | PostgreSQL |
| Containers | Docker |
| Orchestration | Kubernetes |
| CI/CD | GitHub Actions |

## Documentation

- [Architecture](docs/architecture.md)
- [Architecture Decisions](docs/decisions.md)
- [Development Roadmap](docs/roadmap.md)

## Project Status

Backend foundation implemented: FastAPI application, validated environment
configuration, and versioned liveness/readiness endpoints. Persistence,
authentication, and incident workflows are planned for later deliveries.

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

Health endpoints:

- `GET http://127.0.0.1:8000/api/v1/health/live` — process liveness.
- `GET http://127.0.0.1:8000/api/v1/health/ready` — readiness. It reports
  ready while the service has no external dependencies.

Run the automated tests with:

```bash
pytest
```

If startup fails with a configuration validation error, check that
`OPSDESK_APP_ENV` is set to one of the supported values. The health routes do
not expose dependency status until dependencies are added in a later delivery.

## License

To be defined.
