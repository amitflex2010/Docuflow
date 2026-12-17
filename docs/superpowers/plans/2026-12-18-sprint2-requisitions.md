# Sprint 2: Suppliers, Items and Requisitions Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** A requester raises a requisition with several lines and attachments, the right manager approves, rejects or returns it, and an approved requisition is ready for RFQ (Sprint 3).

**Architecture:** Extend `backend/app` in place, one file per feature in `api/`, `services/`, `schemas/`. One migration per task. Every new table has `tenant_id`, forced row-level security, grants, composite foreign keys and a cross-tenant test. Approvals are built generally (policy, instance, task, action) with only the requisition policy configured, so Sprint 10 extends them.

**Tech Stack:** As before. Attachments reuse the existing storage and file checks.

**Spec:** `DocuFlow_AI_Updated_Source_to_Pay_Implementation_Plan.md`, Sprint 2 (line 1133) and section 7.3.

## Global Constraints

- No new top-level folders. Branch: `sprint2`. Stage files by name; the Source-to-Pay spec stays untracked. Never `docker compose down -v`.
- All addresses under `/api/v1`. Permission checks via `require("...")`, never role names.
- New permissions: `masters.read, masters.manage, suppliers.read, suppliers.manage, requisitions.create, requisitions.read_all, requisitions.approve, approvals.read`. Role grants: owner and admin all; `requester`: masters.read, suppliers.read, requisitions.create; `department_head`: those plus requisitions.approve, approvals.read; `purchase_executive` and `purchase_manager`: masters.*, suppliers.*, requisitions.create, requisitions.read_all (manager also requisitions.approve, approvals.read); `auditor`: masters.read, suppliers.read, requisitions.read_all; `accounts_*`, `finance_approver`: masters.read, suppliers.read.
- Requisition states: `draft -> submitted -> approved | rejected | returned`; `returned -> submitted` after edit; `draft | returned -> cancelled`. Only `draft` and `returned` are editable. Numbers (`next_number("requisition")`) are taken at submit, so abandoned drafts leave no gaps.
- Visibility: a person sees their own requisitions; `requisitions.read_all` sees every one; a department head sees their department's. Only the requester edits a requisition. Nobody approves their own requisition, whatever their roles.
- Approver rule (policy version 1): the requisition's department head; if there is none, or the head is the requester, any other person holding `requisitions.approve`. Reject and return need a reason.
- Every state change and every master-data change writes an audit entry. Money values are `Numeric(18,2)`, quantities `Numeric(18,4)` and greater than zero.
- Supplier status: `pending -> active <-> on_hold`, `active | on_hold -> blocked`, `blocked -> active`, any `-> archived` (final). Only `active` suppliers are selectable later.
- Attachments: PDF, PNG, JPEG, and `.xlsx` (never `.xlsm`), up to 10 MB, 10 per requisition; they are stored but not processed.

## Review Focus

- Self-approval through a second role or by being the department head (Task 6).
- Another department's requisition read, edited or approved by a person without the right (Tasks 4, 6).
- Editing after submit, approving twice, or two approvers acting at once (Task 6).
- A line pointing at another organization's item, unit or department (Tasks 2, 4).
- Zero, negative or absurdly large quantities; a requisition with no lines submitted (Task 4).
- An attachment from another organization fetched by id (Task 5).

---

### Task 1: Pick up deferred access items

**Files:** Modify `backend/app/repositories/members.py`, `services/members.py`, `services/invitations.py`, `api/invitations.py`, `api/auth.py`, `services/tokens.py`. Test `tests/integration/test_review_findings.py` (append).

- [ ] Failing tests: (d) after a commit, reading a row protected by row-level security in the same session still works (the tenant and user context are kept in `session.info` and re-applied by an `after_begin` listener; `tenant_context` still sets only the tenant); (e) failed email sends no longer log the recipient address; (a) an existing person accepting an invitation has the new organization as their active one; (b) more than 3 reset links requested for one address within an hour send no further email but answer identically; more than 10 invitations to one address per day answer 429; (c) `set_roles` and `remove_member` take the owner locks before the member lock (assert call order with a spy).
- [ ] Implement: `set_context` stores ids in `session.info` and `core/db.py` re-applies them on each new transaction (then the manual `set_context` calls after commit in `api/tenancy.py` and `services/settings.py` can go); log only that a send failed; accept sets `session.active_tenant_id`; count unused unexpired tokens per `(purpose, email)` in `tokens.recent(db, purpose, email, since)`; lock owners first, in `user_id` order.
- [ ] Commit `fix: pick up deferred access items`.

### Task 2: Item, unit, department and cost-centre masters

**Files:** Create `database/migrations/versions/0006_masters.py`, `services/masters.py`, `schemas/masters.py`, `api/masters.py`; modify `models/tables.py`, `core/permissions.py`, `main.py`, `tests/conftest.py` (`TABLES`). Tests `test_masters.py`.

**Also:** one guard test, `test_every_tenant_table_has_forced_row_security`, finds every table with a `tenant_id` column in `information_schema` and asserts forced row-level security, with `email_tokens` the only exception. Department heads and members use composite keys to `tenant_users` (`departments`: `FOREIGN KEY (tenant_id, head_user_id) REFERENCES tenant_users (tenant_id, user_id) ON DELETE SET NULL (head_user_id)`; `department_members` the same with `ON DELETE CASCADE`), so removing a member clears their headship. `core/permissions.py` gains `roles_granting(permission) -> list[str]` (unit-tested) for queries such as `roles && ARRAY[...]`.

**Interfaces:** tables `units(code, name)`, `item_categories(name)`, `items(code, name, description, category_id, unit_id, active)`, `departments(name, head_user_id, active)`, `department_members(department_id, user_id)`, `cost_centres(code, name, active)`; unique `(tenant_id, code)` where a code exists; composite foreign keys `(tenant_id, x_id)`. Endpoints, all under `/api/v1`: `GET/POST /units`, `/item-categories`, `/items`, `/departments`, `/cost-centres`; `PUT /{id}`; `PUT /departments/{id}/members {user_ids}` (members must belong to the organization). Read needs `masters.read`; writes `masters.manage`.

- [ ] Failing tests: create and list each; duplicate code 409; item with another organization's unit refused; department head must be a member; other organization cannot see rows (row-level security, per table); read-only roles refused writes; each write audited.
- [ ] Implement; run suite; commit `feat: item, unit, department and cost-centre masters`.

### Task 3: Supplier master

**Files:** Create `0007_suppliers.py`, `services/suppliers.py`, `schemas/suppliers.py`, `api/suppliers.py`; modify `models/tables.py`, `main.py`, `conftest.py`. Tests `test_suppliers.py`.

**Interfaces:** `suppliers(code, name, gstin, pan, address, payment_terms, status, status_reason)`, `supplier_contacts(supplier_id, name, email, phone, is_primary)` (at most one primary), `supplier_categories(supplier_id, category_id)`. `GET/POST /suppliers`, `GET/PUT /suppliers/{id}`, `POST /suppliers/{id}/status {status, reason}`, `PUT /suppliers/{id}/contacts`, `PUT /suppliers/{id}/categories`. GSTIN validated with the settings pattern; same GSTIN twice in one organization 409.

- [ ] Failing tests: lifecycle table above (every allowed and a refused transition, reason required for `on_hold`, `blocked`, `archived`); one primary contact; GSTIN format and uniqueness; category mapping; isolation; permissions; audit.
- [ ] Implement; run suite; commit `feat: supplier master`.

### Task 4: Requisitions

**Files:** Create `0008_requisitions.py`, `services/requisitions.py`, `schemas/requisitions.py`, `api/requisitions.py`; modify `models/tables.py`, `main.py`, `conftest.py`. Tests `test_requisitions.py`.

**Interfaces:** `purchase_requisitions(number, title, requester_id, department_id, cost_centre_id, needed_by, priority, justification, status, submitted_at, version)`, `purchase_requisition_lines(line_no, item_id, description, quantity, unit_id, estimated_unit_price, specification)`. `POST /requisitions` (draft), `GET /requisitions` (scoped as above), `GET/PUT /requisitions/{id}` (PUT replaces header and lines, needs the current `version`, else 409), `POST /requisitions/{id}/submit`, `POST /requisitions/{id}/cancel`. The requester must belong to the chosen department.

- [ ] Failing tests: create with several lines; quantity `0`, negative and above `1e9` rejected; unit required; line with an item defaults its description and unit; no lines blocks submit; past `needed_by` blocks submit; cross-organization item, unit, department or cost centre refused; draft has no number, submit assigns `PR-…`; edit refused after submit, allowed after return; stale `version` 409; visibility (own, department head, read_all, stranger 404); another person cannot edit; audit per transition.
- [ ] Implement; run suite; commit `feat: purchase requisitions`.

### Task 5: Requisition attachments

**Files:** Create `0009_requisition_attachments.py`, `services/attachments.py`; modify `api/requisitions.py`, `services/files.py` (allow `.xlsx`, refuse `.xlsm`), `models/tables.py`. Tests `test_attachments.py`.

**Also:** `middleware/body_limit.py` allows the large limit for `/api/v1/documents` and `/api/v1/requisitions/{id}/attachments`, and only when a session cookie is present (picks up the deferred signed-out large-upload item); test with a multi-MB file through `TestClient`. `files.py` takes the allowed types as a parameter: `/documents` keeps refusing `.xlsx`. A workbook is accepted only if it is a zip containing `xl/workbook.xml` and no `vbaProject.bin`; a macro file renamed to `.xlsx` is refused.

**Interfaces:** `requisition_attachments(requisition_id, filename, content_type, size_bytes, storage_key, uploaded_by)`; `POST /requisitions/{id}/attachments`, `GET /requisitions/{id}/attachments`, `GET /requisitions/{id}/attachments/{aid}/file` (signed link), `DELETE` while editable.

- [ ] Failing tests: upload and list; `.xlsm` and over-size and 11th file refused; link works only for someone who may see the requisition; another organization's id 404; delete refused after submit; a file whose bytes do not match its extension refused.
- [ ] Implement; run suite; commit `feat: requisition attachments`.

### Task 6: Approvals

**Files:** Create `0010_approvals.py`, `services/approvals.py`, `schemas/approvals.py`, `api/approvals.py`; modify `services/requisitions.py` (submit starts approval), `models/tables.py`, `main.py`, `conftest.py`. Tests `test_approvals.py`.

**Also:** `UNIQUE (tenant_id, object_type, version)` and lazy seeding with `ON CONFLICT DO NOTHING` then select (test two concurrent first submits). At decision time the decider must still hold `requisitions.approve`; a department head without it counts as "no head" for routing. Inbox and fallback queries use `roles_granting`. Comments check the person can see the parent requisition first (a stranger posting gets 404).

**Interfaces:** `approval_policies(object_type, version, steps jsonb, active)` (v1 seeded per organization lazily, not by migration), `approval_instances(object_type, object_id, policy_version, status)`, `approval_tasks(instance_id, step_no, assignee_user_id, assignee_permission, status, decided_by, decided_at, reason)`, `comments(object_type, object_id, user_id, body)`. `GET /approvals/inbox`, `POST /approvals/tasks/{id}/approve|reject|return {reason}`, `GET/POST /requisitions/{id}/comments`. Approve moves the requisition to `approved`, reject to `rejected`, return to `returned` (requester edits and resubmits, which opens a new instance).

- [ ] Failing tests: department head receives the task; no head or head is the requester falls back to another holder of `requisitions.approve`; requester never sees or can act on their own task, even holding an approver role plus the task being open to their permission; non-assignee 403; reject and return need a reason; decided task cannot be decided again; two simultaneous approvals leave one winner; each outcome sets the requisition state and audits; comments visible to requester and approvers only; stranger 404; approved requisition is listed as eligible for RFQ.
- [ ] Implement with `SELECT ... FOR UPDATE` on the task; run suite; commit `feat: requisition approvals`.

### Task 7: Web screens

**Files:** Create `pages/Requisitions.tsx`, `pages/RequisitionForm.tsx`, `pages/Approvals.tsx`, `pages/Masters.tsx`; modify `Dashboard.tsx`, `services/api.ts`, tests `Requisitions.test.tsx`.

- [ ] Failing tests: list and create with two lines; submit; inbox shows a task and approving it clears it; reject without a reason is blocked in the form; screens appear only with the matching permission; masters screen creates a supplier and an item.
- [ ] Also: the People list on Settings can change and remove roles (API exists; picks up that deferred item). Failing test first.
- [ ] Implement (tabs in `Dashboard`, no router library); run web tests and build; commit `feat: sprint 2 screens`.

### Task 8: Documentation and live check

- [ ] README: roles table update, requisition flow, state diagram in `docs/requisition-states.md`.
- [ ] Live: two throwaway accounts, requester submits, head approves through the API, attachment round trip; remove the throwaway rows by name afterwards.
- [ ] Both suites and build; commit `docs: sprint 2`.

## Deferred

Budget checks, multi-stage and configurable approvals (Sprint 10), AI suggestions, supplier portal login (Sprint 3), email notifications for approvals (event queue, Sprint 3). Scheduled: document list error persisting, duplicate uploads, NUL in names (Sprint 3); orphaned file after failed DB write, dead worker retry delay (Sprint 4, when the document engine is reused); expired session purge, app role writing tenants/users, rate limits on sign-in, test packages in the runtime image (Sprint 12 hardening).
