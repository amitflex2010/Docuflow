# DocuFlow AI

Invoice and business-document processing for SMEs. The product plan is in
`DocuFlow_AI_90_Day_Business_and_Technical_Plan.md`; implementation plans are
in `docs/superpowers/plans/`.

## Start

Needs Docker with Compose.

    cp .env.example .env
    docker compose up -d --build

Open http://localhost:5190 and create an organization.

| Service        | Address                 |
| -------------- | ----------------------- |
| Web app        | http://localhost:5190   |
| API            | http://localhost:8010   |
| API docs       | http://localhost:8010/docs |
| PostgreSQL     | localhost:5440          |
| Redis          | localhost:6390          |
| Object storage | http://localhost:9010   |

All ports are bound to this machine only. `.env.example` holds development
passwords; change them, and set `COOKIE_SECURE=true`, anywhere else.

## Test

    docker compose run --rm api pytest -q
    docker compose run --rm --no-deps web npm test

Backend tests use the `docuflow_test` database and leave development data alone.

After changing `backend/requirements.txt` or `frontend/web/package.json`,
rebuild with `docker compose build` (for web packages also run
`docker compose down` and `docker volume rm docuflow_web-modules`).

## Layout

    backend/app          FastAPI application
    database/migrations  Alembic migrations (run as the owner role)
    frontend/web         React + TypeScript app
    infrastructure       Dockerfiles and database setup
    tests                Backend tests

## Tenant isolation

- The organization comes from the server-side session, never from the request.
- The application connects as `docuflow_app`, which cannot bypass row-level security.
- Every new tenant-owned table needs `tenant_id`, forced row-level security,
  grants, and a cross-tenant test.

## Not built yet

Document upload, OCR, extraction, validation, review, export, automation, MCP
and billing. Invitations and password recovery need email and are deferred, so
each account currently sees only organizations it created. API rate limiting
(including on sign-in) is not in place; do not expose this to the internet.

Object storage is VersityGW. The plan suggested MinIO, whose images are no
longer published; any S3-compatible service works.
