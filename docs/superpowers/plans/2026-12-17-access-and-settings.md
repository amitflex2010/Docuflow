# DocuFlow Access and Settings (Source-to-Pay Sprint 1 gaps) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Versioned API, several roles per person checked as permissions, email with password recovery and invitations, and organization settings with document numbering.

**Architecture:** Extend the existing backend in place: one new file per feature in `api/`, `services/`, `schemas/`. Role permissions are defined in code; a person's roles are an array on `tenant_users`. One migration, `0003_access.py`.

**Tech Stack:** Phase 1 and 2 stack plus Mailpit (local mail catcher) and Python `smtplib`.

**Spec:** `DocuFlow_AI_Updated_Source_to_Pay_Implementation_Plan.md` (sections 3, 4.1, 6.2, 13 Sprint 1)

## Global Constraints

- No new top-level folders and no per-feature folders. Existing folders only.
- Every address is under `/api/v1`, except `/health`.
- Server-side checks use permissions (`require("documents.upload")`), never role names.
- Roles: `owner, admin, requester, department_head, purchase_executive, purchase_manager, warehouse_executive, qc_executive, accounts_executive, accounts_manager, finance_approver, authorized_payer, auditor`.
- Existing roles map: `owner→owner, admin→admin, accountant→accounts_executive, approver→finance_approver`. Existing accounts keep their access.
- Tokens (reset, invitation) are random, stored only as SHA-256 hashes, single use. Reset lasts 1 hour, invitation 7 days.
- Emails are sent after the response and never fail a request. Password-reset responses are identical for known and unknown emails.
- Changes to roles and settings write an audit entry with before and after values.
- Stage files by name when committing. `DocuFlow_AI_Updated_Source_to_Pay_Implementation_Plan.md` stays untracked. Never run `docker compose down -v`; the development database holds the user's data.
- Stack ports: Mailpit web 8030 (127.0.0.1). Test command: `docker compose run --rm test`.

## Review Focus

- Removing or demoting the last owner: refused (Task 2).
- An admin granting themselves or others `owner`: refused (Task 2, 4).
- Reusing, expiring or guessing an invitation or reset link (Tasks 3, 4).
- A signed-in user accepting an invitation addressed to another email (Task 4).
- Two requests asking for the next document number at once (Task 5).

---

### Task 1: Versioned API

**Files:** Modify `backend/app/main.py`, `api/auth.py`, `api/tenancy.py`, `api/documents.py`, `middleware/body_limit.py`, `frontend/web/src/services/api.ts`, `README.md`, all tests (`/api/` to `/api/v1/`). Test `tests/integration/test_versioning.py`.

- [ ] Failing test: `test_only_versioned_addresses_exist` (`GET /api/v1/auth/me` is 401; `GET /api/auth/me` is 404; `GET /health/live` is 200).
- [ ] Run FAIL; change prefixes, the body-limit path and the web client; update test strings; run PASS (all). Commit `refactor: version the API under /api/v1`.

### Task 2: Roles and permissions

**Files:** Create `backend/app/core/permissions.py`, `database/migrations/versions/0003_access.py`, `backend/app/services/members.py`. Modify `models/tables.py` (`TenantUser.roles`), `api/deps.py`, `api/tenancy.py`, `api/documents.py`, `api/auth.py`, `repositories/members.py`, `services/accounts.py`, `schemas/*`, tests that set a role. Test `tests/integration/test_permissions.py`, `test_roles_migration.py`.

**Interfaces:** `PERMISSIONS: frozenset[str]` = `members.read, members.manage, audit.read, settings.manage, documents.read, documents.upload, documents.retry`; `SYSTEM_ROLES: dict[str, set[str]]`; `permissions_for(roles) -> frozenset[str]` (ignores unknown roles); `TenantContext(db, user_id, tenant_id, roles: tuple[str, ...], permissions: frozenset[str])`; `require(permission) -> Depends`; `PUT /api/v1/members/{user_id}/roles {roles}` 200; `DELETE /api/v1/members/{user_id}` 204; `/auth/me` returns `organizations[].roles` and `permissions` for the active organization. Owner has all permissions; admin all except nothing less; `accounts_executive` and `accounts_manager`: members.read, documents.*; `finance_approver`, `auditor`: members.read, documents.read (auditor also audit.read); other roles: members.read for now.

- [ ] Failing tests: every role's permissions are known; accounts_executive uploads but cannot read the audit log; auditor reads documents but cannot upload; two roles combine; changing roles audits before and after; sole owner cannot be demoted or removed (409); admin cannot grant or remove `owner` (403); unknown role 422; `members.manage` required; migration test (downgrade to `0002`, insert the four old roles, upgrade, assert mapping above).
- [ ] Run FAIL; implement; run PASS (all). Commit `feat: roles and permissions`.

### Task 3: Email and password recovery

**Files:** Create `backend/app/services/email.py`, `backend/app/services/tokens.py`, `schemas/recovery.py`. Modify `0003_access.py` (`email_tokens`), `models/tables.py`, `core/config.py`, `api/auth.py`, `docker-compose.yml` (`mailpit`, SMTP settings), `.env.example`, `tests/conftest.py`. Test `tests/integration/test_password_reset.py`.

**Interfaces:** settings `smtp_host`, `smtp_port: int = 1025`, `mail_from`, `app_url`; `get_mailer() -> Mailer` with `send(to: str, subject: str, body: str) -> None` (SMTP; errors logged); table `email_tokens(token_hash pk, purpose, email, user_id, tenant_id, roles text[], expires_at, used_at)`, no row-level security, reached only by token; `tokens.issue(db, purpose, email, ttl, **extra) -> str`, `tokens.consume(db, token, purpose) -> EmailToken | None`; fixture `mailbox` (list of sent messages). `POST /api/v1/auth/password-reset {email}` 202; `POST /api/v1/auth/password-reset/confirm {token, password}` 204 or 400.

- [ ] Failing tests: known email gets one message with a working link; unknown email gets none and the same 202 body; confirm sets the new password, old one stops working, all sessions of that user end; link works once; expired link 400; stored token is a hash; weak password 422; failing mailer still returns 202.
- [ ] Run FAIL; implement; run PASS. Commit `feat: email and password recovery`.

### Task 4: Invitations

**Files:** Create `backend/app/services/invitations.py`, `schemas/invitations.py`. Modify `api/tenancy.py`, `services/accounts.py`. Test `tests/integration/test_invitations.py`.

**Interfaces:** `POST /api/v1/invitations {email, roles}` 201 (`members.manage`); `POST /api/v1/invitations/lookup {token}` returns `{email, organization, account_exists}`; `POST /api/v1/invitations/accept {token, full_name?, password?}` 204 and sets the session cookie.

- [ ] Failing tests: invite sends a message with a link; new person accepts with name and password and is signed in with the invited roles; existing account must be signed in as that same email (401 not signed in, 403 other user); used and expired tokens refused; already a member 409; admin cannot invite as owner; accountant cannot invite; audit entry written.
- [ ] Run FAIL; implement; run PASS. Commit `feat: invitations`.

### Task 5: Organization settings and numbering

**Files:** Create `backend/app/services/settings.py`, `backend/app/schemas/settings.py`, `backend/app/api/settings.py`. Modify `0003_access.py` (tenant columns, `number_sequences`), `models/tables.py`, `main.py`. Test `tests/integration/test_settings.py`.

**Interfaces:** tenant columns `gstin, address, timezone (default Asia/Kolkata), financial_year_start_month (default 4)`; `GET/PUT /api/v1/settings` (read: `members.read`, write: `settings.manage`); `next_number(db, tenant_id, series: str, today: date | None = None) -> str` such as `PR-2026-27-0001`; series `requisition=PR, rfq=RFQ, purchase_order=PO, goods_receipt=GRN`; start month 1 gives label `2026`.

- [ ] Failing tests: defaults; valid update audited with before and after; invalid timezone, GSTIN format and month 422; numbers are sequential per series; 31 March and 1 April fall in different years; two threads get different numbers; a rolled-back request does not use a number; tenants number independently.
- [ ] Run FAIL; implement (single `INSERT ... ON CONFLICT DO UPDATE ... RETURNING`); run PASS. Commit `feat: organization settings and numbering`.

### Task 6: Web screens

**Files:** Create `frontend/web/src/pages/ResetPassword.tsx`, `AcceptInvite.tsx`, `Settings.tsx`. Modify `App.tsx`, `pages/Login.tsx`, `pages/Dashboard.tsx`, `services/api.ts`, tests.

- [ ] Failing tests: login page offers "Forgot password?" and shows the neutral confirmation; a reset link sets a new password; an invitation link for a new person posts name and password; Settings lists members with roles, sends an invitation and saves organization details; Settings and Upload appear only with the matching permission.
- [ ] Run FAIL; implement (public pages chosen by `location.pathname`, no router library); run tests and `npm run build`. Commit `feat: recovery, invitation and settings screens`.

### Task 7: Documentation and live check

- [ ] README: Mailpit address, roles and permissions, numbering, settings.
- [ ] With the stack running: request a reset for a made-up address, read the message through Mailpit's API, invite a made-up person and accept. Expected: each step works and the user's own account is unchanged.
- [ ] Run both suites. Commit `docs: access and settings`.

## Deferred

Supplier logins, requisitions, approvals, notification queue (next plan, Sprint 2); custom per-organization roles and approval policies (Sprint 10); sign-in rate limits (Sprint 12).
