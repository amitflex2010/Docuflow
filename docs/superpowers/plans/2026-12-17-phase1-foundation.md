# DocuFlow Phase 1 (Foundation) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** A local stack where a user registers an organization, signs in, and can reach only their own tenant's data.

**Architecture:** FastAPI (sync SQLAlchemy 2, psycopg 3) over PostgreSQL with row-level security, server-side sessions, a private S3-compatible bucket, Redis, and a React shell. Everything runs in Docker Compose; backend tests run inside the backend container.

**Tech Stack:** Python 3.13 (container), FastAPI, SQLAlchemy 2, Alembic, argon2-cffi, boto3, pytest, PostgreSQL 17, Redis 7, MinIO, React + TypeScript + Vite, Vitest.

**Spec:** `DocuFlow_AI_90_Day_Business_and_Technical_Plan.md` (sections 3, 4, 9 Sprint 1, 10, 14)

## Global Constraints

- Tenant identity comes from the server-side session, never from a request body, query or header.
- The application database role is not superuser, not BYPASSRLS and not a table owner; tenant tables use FORCE ROW LEVEL SECURITY.
- Database context is transaction-local: `set_config(name, value, true)`, names `app.tenant_id` and `app.user_id`.
- Object keys: `documents/<tenant-uuid>/<year>/<month>/<document-uuid>.<ext>`; bucket private; signed URLs live 300 seconds.
- Compose project name `docuflow`; published ports bound to 127.0.0.1: Postgres 5440, Redis 6390, API 8010, MinIO 9010/9011, web 5190. Never stop or prune other projects' containers.
- Secrets come from `.env` (ignored); `.env.example` is committed.
- Roles: `owner`, `admin`, `accountant`, `approver`.
- Commit messages end with `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`.

## Review Focus

- Same email in different case or with spaces: one account (Task 3).
- Expired or logged-out cookie: 401, nothing returned (Task 4).
- State-changing request from a foreign Origin: 403 (Task 4).
- Pooled connection reused after tenant A: no tenant A context left (Task 5).
- Membership removed while signed in: access stops on the next request (Task 5).

---

### Task 1: Compose stack and database roles

**Files:**
- Create: `docker-compose.yml`, `.env.example`, `.dockerignore`, `infrastructure/docker/api.Dockerfile`, `infrastructure/docker/postgres-init.sh`, `backend/requirements.txt`, `backend/app/__init__.py`, `backend/app/core/config.py`, `pytest.ini`
- Test: `tests/integration/test_db_roles.py`

**Interfaces:**
- Produces: services `db`, `redis`, `storage`, `api` (repo mounted at `/srv`, `PYTHONPATH=/srv/backend`). `app.core.config.settings` with `database_url` (app role), `owner_database_url`, `redis_url`, `s3_endpoint`, `s3_public_endpoint`, `s3_access_key`, `s3_secret_key`, `s3_bucket`, `allowed_origins: list[str]`, `cookie_secure: bool`, `session_hours: int = 12`. Databases `docuflow` and `docuflow_test`, roles `docuflow_owner` and `docuflow_app`. Test command: `docker compose run --rm api pytest -q`.

- [ ] **Step 1: Write the failing test**

```python
from sqlalchemy import create_engine, text
from app.core.config import settings

def test_app_role_cannot_bypass_rls():
    with create_engine(settings.database_url).connect() as c:
        row = c.execute(text("select current_user, rolsuper, rolbypassrls from pg_roles where rolname = current_user")).one()
    assert tuple(row) == ("docuflow_app", False, False)
```

- [ ] **Step 2:** Add compose, Dockerfile, config and requirements but no init script. Run `docker compose run --rm api pytest -q`. Expected: FAIL, role `docuflow_app` does not exist.
- [ ] **Step 3:** Write `postgres-init.sh` creating both roles and databases from env passwords (owner owns both databases; grant CONNECT and schema USAGE to the app role).
- [ ] **Step 4:** Recreate the docuflow database volume, run the test command. Expected: 1 passed.
- [ ] **Step 5:** Commit `chore: compose stack and database roles`.

### Task 2: Schema, migrations and row-level security

**Files:**
- Create: `alembic.ini`, `database/migrations/env.py`, `database/migrations/script.py.mako`, `database/migrations/versions/0001_foundation.py`, `backend/app/models/tables.py`, `backend/app/core/db.py`, `tests/conftest.py`
- Test: `tests/integration/test_schema.py`

**Interfaces:**
- Consumes: `settings` from Task 1.
- Produces: models `Tenant(id, name, created_at)`, `User(id, email, password_hash, full_name, created_at)`, `TenantUser(tenant_id, user_id, role, created_at)`, `Session(token_hash, user_id, active_tenant_id, created_at, expires_at)` (class `AuthSession`), `AuditLog(id, tenant_id, user_id, action, detail, created_at)`. `app.core.db.SessionLocal`, `get_db() -> Iterator[Session]`, `set_context(db, *, user_id: UUID | None = None, tenant_id: UUID | None = None) -> None`. Fixtures `migrated` (session-wide, test database) and autouse truncation.
- Policies: `tenant_users` SELECT allows matching tenant or own user; INSERT/UPDATE/DELETE require matching tenant. `audit_logs` requires matching tenant; app role gets SELECT and INSERT only. Empty settings are treated as null.

- [ ] **Step 1: Write failing tests**: `test_upgrade_from_clean_database` (downgrade base, upgrade head, the five tables exist); `test_rls_is_forced` (`relrowsecurity and relforcerowsecurity` true for `tenant_users`, `audit_logs`); `test_other_tenant_rows_invisible` (seed tenants A and B; context A selects 0 rows of B in both tables); `test_no_context_sees_nothing`; `test_cannot_insert_into_other_tenant` (context A inserting a B row raises `ProgrammingError`); `test_own_memberships_listable_by_user`; `test_audit_log_is_append_only` (UPDATE raises).
- [ ] **Step 2:** Run tests. Expected: FAIL, modules missing.
- [ ] **Step 3:** Implement models, `db.py`, and the hand-written migration with policies and grants.
- [ ] **Step 4:** Run tests. Expected: all pass.
- [ ] **Step 5:** Commit `feat: foundation schema with row-level security`.

### Task 3: Registration

**Files:**
- Create: `backend/app/main.py`, `backend/app/api/auth.py`, `backend/app/schemas/auth.py`, `backend/app/services/accounts.py`, `backend/app/core/security.py`
- Test: `tests/integration/test_registration.py`

**Interfaces:**
- Produces: `hash_password(str) -> str`, `verify_password(hash: str, password: str) -> bool`, `create_organization(db, user_id: UUID, name: str) -> Tenant` (adds owner membership and audit row), `register(db, email, password, full_name, organization_name) -> tuple[User, Tenant]`, `POST /api/auth/register` returning 201 `{user_id, tenant_id}` and the session cookie (Task 4). `app.main.app`.

- [ ] **Step 1: Write failing tests**: `test_register_creates_user_and_organization` (201, membership role `owner`, password stored as argon2 hash); `test_duplicate_email_ignores_case_and_spaces` (` A@X.com ` after `a@x.com` gives 409); `test_short_password_rejected` (9 characters gives 422); `test_blank_organization_rejected` (422).
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement; password 10-128 characters; email trimmed and lower-cased; unique violation maps to 409.
- [ ] **Step 4:** Run. Expected: all pass.
- [ ] **Step 5:** Commit `feat: organization registration`.

### Task 4: Login, sessions and origin check

**Files:**
- Create: `backend/app/services/sessions.py`, `backend/app/api/deps.py`, `backend/app/middleware/origin.py`
- Modify: `backend/app/api/auth.py`, `backend/app/main.py`
- Test: `tests/integration/test_auth.py`

**Interfaces:**
- Produces: `create_session(db, user_id, tenant_id) -> str` (raw token; only SHA-256 stored), `POST /api/auth/login`, `POST /api/auth/logout` (204), `GET /api/auth/me` returning `{user: {id, email, full_name}, active_tenant_id, organizations: [{id, name, role}]}`, cookie `docuflow_session` (HttpOnly, SameSite=Lax, Secure from settings), dependency `current_session(...) -> AuthSession` (401).

- [ ] **Step 1: Write failing tests**: `test_login_then_me`; `test_wrong_password_and_unknown_email_look_identical` (both 401, same body); `test_logout_invalidates_the_cookie` (replaying old token gives 401); `test_expired_session_is_401`; `test_foreign_origin_is_403` (POST with `Origin: http://evil.example`); `test_allowed_origin_passes`.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement; origin check applies to POST/PUT/PATCH/DELETE when an Origin header is present; verify against a dummy hash for unknown emails.
- [ ] **Step 4:** Run. Expected: all pass.
- [ ] **Step 5:** Commit `feat: server-side sessions`.

### Task 5: Tenant context, roles and cross-tenant tests

**Files:**
- Create: `backend/app/api/tenancy.py`, `backend/app/repositories/members.py`
- Modify: `backend/app/api/deps.py`, `backend/app/main.py`
- Test: `tests/integration/test_tenancy.py`

**Interfaces:**
- Produces: `TenantContext(db, user_id: UUID, tenant_id: UUID, role: str)`, dependency `tenant_context() -> TenantContext` (re-checks membership every request, else 403), `require_role(*roles) -> Depends` (403). `GET /api/members`, `GET /api/members/{user_id}` (404 outside the active tenant), `GET /api/audit-logs` (owner, admin), `POST /api/organizations {name}` (201), `PUT /api/session/tenant {tenant_id}` (204; 404 if not a member).

- [ ] **Step 1: Write failing tests**: `test_member_of_other_tenant_is_404`; `test_listing_never_includes_other_tenant`; `test_cannot_switch_to_foreign_tenant` (404); `test_tenant_header_and_query_are_ignored`; `test_accountant_cannot_read_audit_log` (403); `test_removed_member_loses_access_on_next_request`; `test_switching_organization_changes_scope`; `test_context_does_not_survive_the_transaction` (same pooled connection, after commit `current_setting('app.tenant_id', true)` is empty).
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement; every repository query filters by `tenant_id` in addition to RLS.
- [ ] **Step 4:** Run. Expected: all pass.
- [ ] **Step 5:** Commit `feat: tenant-scoped API and roles`.

### Task 6: Private document storage

**Files:**
- Create: `backend/app/services/storage.py`
- Test: `tests/integration/test_storage.py`

**Interfaces:**
- Produces: `Storage.ensure_bucket()`, `Storage.put(tenant_id: UUID, document_id: UUID, data: bytes, content_type: str, extension: str, when: datetime) -> str`, `Storage.signed_url(tenant_id: UUID, key: str) -> str`, `Storage.healthy() -> bool`, `get_storage() -> Storage`, `ForeignKeyError`.

- [ ] **Step 1: Write failing tests**: `test_key_layout`; `test_signed_url_downloads_the_file`; `test_unsigned_url_is_refused` (403); `test_signing_another_tenants_key_raises` including `documents/<A>/../<B>/x.pdf`; `test_signed_url_expires_in_300_seconds`; `test_extension_outside_allow_list_raises` (only `pdf`, `png`, `jpg`).
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement with boto3, SigV4, separate internal and public endpoints.
- [ ] **Step 4:** Run. Expected: all pass.
- [ ] **Step 5:** Commit `feat: private document storage`.

### Task 7: Health and structured logging

**Files:**
- Create: `backend/app/api/health.py`, `backend/app/core/logging.py`, `backend/app/middleware/request_log.py`
- Modify: `backend/app/main.py`
- Test: `tests/integration/test_health.py`

**Interfaces:**
- Produces: `GET /health/live` `{status: "ok"}`; `GET /health/ready` `{database, redis, storage}` booleans, 503 if any is false; JSON log line per request with `request_id, method, path, status, duration_ms`; `X-Request-ID` response header (server-generated).

- [ ] **Step 1: Write failing tests**: `test_live`; `test_ready_all_up`; `test_ready_reports_down_dependency` (override storage to unhealthy, 503); `test_request_log_has_no_secrets` (log line parses as JSON; password and cookie values absent).
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement with stdlib `logging`; bucket is ensured at startup.
- [ ] **Step 4:** Run. Expected: all pass.
- [ ] **Step 5:** Commit `feat: health checks and request logs`.

### Task 8: React shell

**Files:**
- Create: `frontend/web/` (`package.json`, `vite.config.ts`, `tsconfig.json`, `index.html`, `src/main.tsx`, `src/App.tsx`, `src/services/api.ts`, `src/pages/{Login,Register,Dashboard}.tsx`, `src/styles.css`), `infrastructure/docker/web.Dockerfile`
- Modify: `docker-compose.yml`
- Test: `frontend/web/src/App.test.tsx`

**Interfaces:**
- Consumes: the auth, organization and session endpoints above.
- Produces: service `web` on 5190, proxying `/api` to `api:8000`. Test command: `docker compose run --rm --no-deps web npm test`.

- [ ] **Step 1: Write failing tests**: signed-out visitor sees the sign-in form; registering shows the dashboard with the organization name; a 401 login shows "Email or password is incorrect."; choosing another organization calls `PUT /api/session/tenant`.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement. No router library and no UI kit.
- [ ] **Step 4:** Run tests, then `docker compose run --rm --no-deps web npm run build`. Expected: all pass, build succeeds.
- [ ] **Step 5:** Commit `feat: web app shell`.

### Task 9: One-command start, README and discovery notes

**Files:**
- Create: `README.md`, `docs/customer-discovery.md`
- Modify: `docker-compose.yml` (one-shot `migrate` service that `api` waits for)

- [ ] **Step 1:** Add `migrate`; write README (setup, start, test, ports, layout, what is not built yet) and a discovery template with the spec's section 13 questions.
- [ ] **Step 2:** Run `docker compose down -v` (docuflow only), then `docker compose up -d --build`. Expected: `migrate` exits 0; `db`, `redis`, `storage`, `api`, `web` running.
- [ ] **Step 3:** Through `http://localhost:5190/api`: register, call `me`, log out. Expected: 201, 200, 204. `http://localhost:8010/health/ready` is 200.
- [ ] **Step 4:** Run both test commands. Expected: all pass.
- [ ] **Step 5:** Commit `docs: local setup`.

## Deferred to later phases

Password recovery and invitations (need email, Phase 5), API rate limits (Phase 6), Celery worker (Phase 2), the other spec tables (with the phase that uses them).
