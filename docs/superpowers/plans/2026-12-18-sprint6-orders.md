# Sprint 6: Purchase Order Lifecycle Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** An approved award becomes one purchase order per winning supplier, the supplier receives it as a PDF through the portal and accepts, rejects or asks for a change, and every revision is kept.

**Architecture:** Extend `backend/app` in place, one file per feature. A purchase order is a header with numbered versions; a version that has been sent never changes. Order approval reuses `approval_instances` and `approval_tasks` with `object_type = 'purchase_order'`. The supplier role reads only sent versions of its own orders and answers through one database function.

**Tech Stack:** As before. No new dependencies (`reportlab` writes the PDF, `pypdfium2` reads it back in tests).

**Spec:** `DocuFlow_AI_Updated_Source_to_Pay_Implementation_Plan.md`, Sprint 6 (line 1304), sections 4.6, 7.4, 7.7, 8.4, 9.3, 10.

## Global Constraints

- No new top-level folders. Branch: `sprint6`. Stage files **by name**. Never `docker compose down -v`. Never touch `.env`, the user's account, the organization "test" or other Docker projects. Tests never call OpenAI.
- All addresses under `/api/v1`.
- Every new tenant table: `tenant_id`, forced RLS, grants, composite `(tenant_id, id)` foreign keys, cross-tenant test; `test_every_tenant_table_has_forced_row_security` stays green. Supplier-role grants are column-level and the `EXPECTED` dict in `test_supplier_isolation.py` is updated.
- One migration per task that needs one, from 0022. Money and quantities `numeric(18,4)`, amounts rounded half-up to 2 decimals, INR only.
- A sent or superseded order version and its lines are never changed. An approved award is never updated (its trigger stays).
- Every path that changes an order locks the `purchase_orders` row first; creating from an award locks the RFQ row first.
- Logs and events never contain email addresses or order values. Auditors read, never write.

## Review Focus

- "Create orders" clicked twice, or by two people at once: one order per award and supplier.
- A split award: each order carries its own lines and its supplier's freight once, and the orders add up to the award total.
- One supplier reaching another's order or PDF, or its own unsent revision: not found.
- A supplier accepting while the buyer cancels or revises, or accepting a superseded version: one outcome, the other refused with a message.
- Descriptions, names or addresses with non-Latin text: the PDF is still produced and the order can be sent.

## Decisions (rulings made in advance)

- **Approval:** an order that matches its award (quantities, prices, discounts, tax, freight, payment and delivery terms) is approved on submit, because a second person already approved the award. Anything different, or a quote whose validity has passed, needs a second person. A policy setting can require approval for every order.
- **One order per winning supplier** per award.
- **Delivery address** starts from the organization address and may be edited on a draft; an empty one blocks submit with a message pointing to Settings. GSTINs are printed when present.
- **PDF** shows one GST figure per line (no CGST/SGST/IGST split, which the spec does not ask for) and writes "INR". Scripts the built-in PDF font cannot draw appear as "?".
- **Quantities:** ordered and acknowledged are recorded now. Received and invoiced arrive with the sprints that write them (7 and 9).
- **Requisition `ORDERED` status** is not set yet: one requisition can have several RFQs covering different lines. Revisit with goods receipts.
- **Supplier routes** stay under `/api/v1/portal/`, not the spec's `/supplier/`.
- **Receipt gate:** `purchase_orders.receivable(order)` is true only for `acknowledged`. Sprint 7 must use it.

## State machine

`draft → approval_pending → approved → sent → acknowledged → closed`
Other states: `change_requested`, `rejected_by_supplier`, `cancelled`, `revision_pending` (a new version is being drafted or approved after one was sent). `returned` or `rejected` approval puts the version back to `draft`.

---

### Task 1: Walkthrough and Sprint 5 pick-ups

**Files:**
- Modify: `frontend/web/src/pages/Dashboard.tsx`, `frontend/web/src/pages/Settings.tsx`, `backend/app/services/comparison.py`, `backend/app/services/quote_review.py`, `backend/app/services/awards.py`, `backend/app/api/settings.py`
- Test: `frontend/web/src/App.test.tsx` (or the file that renders the dashboard), `tests/integration/test_comparison.py`, `tests/integration/test_awards.py`

- [ ] **Step 1: Write failing tests.** A purchase manager's first screen is Requisitions, with no Documents tab and no error; role checkboxes carry class `check`; `freight` is `"500.00"` in the comparison and the buyer's quote view; a second policy save that collides on the version number gets 409 "Someone else saved these settings. Reload and try again."
- [ ] **Step 2: Run; expect FAIL.**
- [ ] **Step 3: Implement.** Documents needs `documents.read`; the default view is the first tab listed.
- [ ] **Step 4: Run both suites; expect green.**
- [ ] **Step 5: Commit** `fix: landing screen, role checkboxes, freight decimals and policy save race`.

### Task 2: Orders from an award

**Files:**
- Create: `database/migrations/versions/0022_purchase_orders.py`, `backend/app/services/purchase_orders.py`, `backend/app/schemas/purchase_orders.py`, `backend/app/api/purchase_orders.py`, `tests/integration/test_purchase_orders.py`
- Modify: `backend/app/models/tables.py`, `backend/app/core/permissions.py`, `backend/app/main.py`, `tests/conftest.py`

**Interfaces:**
- Permissions: `purchase_orders.read` (owner, admin, purchase_manager, purchase_executive, finance_approver, warehouse_executive, accounts_executive, accounts_manager, auditor); `purchase_orders.manage` (owner, admin, purchase_manager, purchase_executive); `purchase_orders.approve` (owner, admin, purchase_manager, finance_approver).
- Tables: `purchase_orders(id, tenant_id, number, rfq_id, award_id, supplier_id, status, current_version, sent_version, acknowledged_version, created_by, created_at)`, unique `(award_id, supplier_id)` among orders not cancelled; `purchase_order_versions(id, tenant_id, order_id, version_no, status draft|approval_pending|approved|sent|superseded, delivery_address, delivery_terms, payment_terms, expected_delivery, notes, freight, net_total, tax_total, total, change_reason, edit_version, pdf_storage_key, sent_at, created_at)`; `purchase_order_lines(id, tenant_id, version_id, line_no, rfq_line_no, description, specification, quantity, unit_code, unit_price, discount_pct, tax_rate, amount)`.
- `purchase_orders.from_award(context, award_id) -> list[dict]`; `view(context, order_id) -> dict`; `update_draft(context, order_id, values, edit_version)`; `receivable(order) -> bool`.
- Routes: `POST /purchase-orders/from-award/{award_id}` (manage), `GET /purchase-orders?status=&supplier_id=&page=`, `GET /purchase-orders/{id}`, `PUT /purchase-orders/{id}/draft` (manage).

- [ ] **Step 1: Write failing tests:** only an approved award; a split award gives two orders numbered `PO-2026-27-0001/2`, their totals summing to the award total and every line equal to its award line; each has its own freight and the quote's terms; `expected_delivery` = today + the quote's delivery days; calling again, and two concurrent calls, return the same orders; a stale `edit_version` gets 409; quantity and price must be positive; recomputed totals follow `quote_math` rounding; auditor reads, requester gets 403; cross-tenant 404.
- [ ] **Step 2: Run; expect FAIL.**
- [ ] **Step 3: Implement.** Copy from the award lines and the pinned quote version; number with `org_settings.next_number(db, tenant_id, "purchase_order")`.
- [ ] **Step 4: Run new tests and the whole suite; expect green.**
- [ ] **Step 5: Commit** `feat: purchase orders from an approved award`.

### Task 3: Order approval

**Files:**
- Create: `database/migrations/versions/0023_order_approval.py` (only if a column or grant is needed), `tests/integration/test_po_approval.py`
- Modify: `backend/app/services/purchase_orders.py`, `backend/app/services/approvals.py`, `backend/app/schemas/approvals.py`, `backend/app/api/purchase_orders.py`, `backend/app/api/settings.py`

**Interfaces:**
- `purchase_orders.differences(context, order) -> list[str]` (what differs from the award, in words); `submit(context, order_id)`; `inbox(context)`; `decide(context, task, instance, action, reason)`.
- `approvals.decide` and `approvals.inbox` dispatch on `object_type` (today anything that is not a requisition goes to awards).
- Policy `GET/PUT /settings/order-policy` (`settings.manage`): `{approve_every_order: false}`, versioned in `approval_policies`. The task needs `purchase_orders.approve`, or `awards.approve_high` when the total exceeds the award policy's threshold.
- `POST /purchase-orders/{id}/submit` (manage).

- [ ] **Step 1: Write failing tests:** an unchanged order is approved on submit with an audit row and no task; each kind of change, and an expired quote validity, creates a task listing the differences; the submitter cannot approve; nobody else able to approve → 409 with a message; approve, return and reject (reason required) move the version as in the state machine; an empty delivery address blocks submit; inbox items carry `object_type`, `object_id`, `order_id`; requisition and award approval tests still pass.
- [ ] **Step 2: Run; expect FAIL.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run new tests and the whole suite; expect green.**
- [ ] **Step 5: Commit** `feat: purchase order approval`.

### Task 4: PDF and sending

**Files:**
- Create: `backend/app/services/po_pdf.py`, `backend/app/services/po_mail.py`, `backend/app/services/po_portal.py`, `database/migrations/versions/0024_order_portal.py`, `tests/integration/test_po_send.py`
- Modify: `backend/app/services/purchase_orders.py`, `backend/app/api/purchase_orders.py`, `backend/app/api/portal.py`, `backend/app/schemas/portal.py`, `tests/integration/test_supplier_isolation.py`

**Interfaces:**
- `po_pdf.build(order: dict) -> bytes`, pure.
- `send(context, storage, order_id) -> delivery`: needs an `approved` version and an active supplier; stores the PDF, marks the version `sent`, the previous sent one `superseded`; email after commit.
- A trigger refuses any change to a sent or superseded version (except `sent → superseded`) and to its lines.
- Supplier role: column-level SELECT on its own orders and their `sent`/`superseded` versions and lines.
- `POST /purchase-orders/{id}/send` (manage), `GET /purchase-orders/{id}/pdf?version=` (read) → signed link; `GET /portal/orders`, `GET /portal/orders/{id}`, `GET /portal/orders/{id}/pdf`.

- [ ] **Step 1: Write failing tests:** the PDF's extracted text holds the number, version, both parties, delivery address, every line and the total; a Devanagari description still builds; only approved orders send, once; a storage failure leaves the order approved with no stored object; the app role cannot alter a sent version; supplier A sees its order, supplier B gets 404 for order and PDF; drafts and pending versions never appear in the portal; the email goes to the invited contact and holds no other supplier's data.
- [ ] **Step 2: Run; expect FAIL.**
- [ ] **Step 3: Implement** with the storage-then-discard pattern of `rfq_attachments.add`.
- [ ] **Step 4: Run new tests and the whole suite; expect green.**
- [ ] **Step 5: Commit** `feat: purchase order PDF and sending to the supplier`.

### Task 5: Supplier answer

**Files:**
- Create: `database/migrations/versions/0025_order_responses.py`, `tests/integration/test_po_response.py`
- Modify: `backend/app/services/po_portal.py`, `backend/app/services/po_mail.py`, `backend/app/api/portal.py`, `backend/app/models/tables.py`, `tests/conftest.py`, `tests/integration/test_supplier_isolation.py`

**Interfaces:**
- Table `po_acknowledgements(id, tenant_id, order_id, version_no, decision accepted|rejected|change_requested, note, supplier_user_id, created_at)`.
- Database function `respond_to_purchase_order(p_order uuid, p_version int, p_decision text, p_note text)`, SECURITY DEFINER, locks the order row, following `submit_quote_version`.
- `POST /portal/orders/{id}/acknowledge {version_no, decision, note}`. The buyer's order view lists the answers and the buyer is emailed.

- [ ] **Step 1: Write failing tests:** accept → `acknowledged`, `acknowledged_version` set; reject → `rejected_by_supplier` and change → `change_requested`, both needing a note; a superseded, cancelled or already-answered version is refused with a message; another supplier's order 404; the supplier role cannot insert an acknowledgement or update an order directly; a concurrent cancel and accept give one result; `receivable` is true only after accept.
- [ ] **Step 2: Run; expect FAIL.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run new tests and the whole suite; expect green.**
- [ ] **Step 5: Commit** `feat: supplier answers to purchase orders`.

### Task 6: Revision, cancellation and closure

**Files:**
- Create: `tests/integration/test_po_changes.py`
- Modify: `backend/app/services/purchase_orders.py`, `backend/app/services/po_mail.py`, `backend/app/api/purchase_orders.py`

**Interfaces:**
- `revise(context, order_id, reason)`: from `sent`, `acknowledged`, `change_requested` or `rejected_by_supplier`, copies the sent version into draft `n+1`; status `revision_pending`. `discard_revision` restores the previous status.
- `cancel(context, order_id, reason)`, `close(context, order_id, reason)`: an order never sent needs `purchase_orders.manage`; a sent one needs `purchase_orders.approve`. Close only from `acknowledged`.
- Routes `POST /purchase-orders/{id}/revisions`, `DELETE /purchase-orders/{id}/revisions`, `/cancel`, `/close`.

- [ ] **Step 1: Write failing tests:** earlier versions and their approvals stay readable after a revision; while `revision_pending` the supplier sees the last sent version and cannot answer it; sending version 2 supersedes version 1 and clears the acknowledgement; cancel notifies the supplier and blocks submit, send, revise and answer; a cancelled order allows a new one from the award; reasons are required; permissions as above.
- [ ] **Step 2: Run; expect FAIL.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run new tests and the whole suite; expect green.**
- [ ] **Step 5: Commit** `feat: purchase order revision, cancellation and closure`.

### Task 7: Waiting for an answer

**Files:**
- Create: `database/migrations/versions/0026_order_reminders.py`
- Modify: `backend/app/services/po_mail.py`, `backend/app/worker.py`
- Test: `tests/integration/test_po_send.py`

**Interfaces:** column `purchase_order_versions.reminded_at`; function `po_due_reminders(interval)` (SECURITY DEFINER, like `rfq_due_reminders`); `po_mail.send_reminders(after=timedelta(days=2)) -> int`, run hourly by beat.

- [ ] **Step 1: Write failing tests:** one reminder for a version sent over two days ago with no answer; none for answered, cancelled, superseded or recent ones; two sweeps send one; across two tenants each gets its own.
- [ ] **Step 2: Run; expect FAIL.**
- [ ] **Step 3: Implement** by claiming before sending, as `rfq_mail.send_reminders` does.
- [ ] **Step 4: Run new tests and the whole suite; expect green.**
- [ ] **Step 5: Commit** `feat: reminder for unanswered purchase orders`.

### Task 8: Web screens

**Files:**
- Create: `frontend/web/src/pages/PurchaseOrders.tsx`, `frontend/web/src/pages/PortalOrders.tsx`, `frontend/web/src/Orders.test.tsx`
- Modify: `frontend/web/src/pages/Dashboard.tsx`, `frontend/web/src/pages/RfqComparison.tsx`, `frontend/web/src/pages/Approvals.tsx`, `frontend/web/src/pages/Settings.tsx`, `frontend/web/src/pages/Portal.tsx`, `frontend/web/src/services/api.ts`, `frontend/web/src/styles.css`

- [ ] **Step 1: Write failing tests:** "Create purchase orders" on an approved award; list with status filter and "waiting for the supplier"; detail with lines, differences from the award, version history, PDF link and the supplier's answers; draft edit, submit, send, revise, cancel, close, each shown only when allowed; approval inbox shows an order with its differences; the portal lists orders and offers accept, reject and request change with a note; auditor sees no action buttons.
- [ ] **Step 2: Run; expect FAIL.**
- [ ] **Step 3: Implement.** Wide tables scroll inside their own box.
- [ ] **Step 4: Run web tests and `npm run build`; expect green.**
- [ ] **Step 5: Commit** `feat: sprint 6 screens`.

### Task 9: Documentation and live check

**Files:**
- Create: `docs/po-states.md`
- Modify: `README.md`, `docs/award-states.md`

- [ ] **Step 1: Write the docs:** states, who may do what, when approval is needed, what the supplier sees, the reminder, and the PDF's limits.
- [ ] **Step 2: Live check with throwaway accounts:** award split between two suppliers; create, submit and send; one accepts, one asks for a change; revise, approve as a second person, send; download both PDFs; Chrome walkthrough of order screens and portal. Afterwards delete the stored PDF objects **before** their rows, then the rows, Mailpit messages and throttle keys.
- [ ] **Step 3: Run both suites and the build; expect green.**
- [ ] **Step 4: Commit** `docs: sprint 6`.

---

## Deferred

Goods receipts, delivery schedules, received quantities (Sprint 7). Invoiced quantities and three-way matching (Sprint 9). Multi-step approvals (Sprint 10). CGST/SGST/IGST split and Indic-script PDFs. Requisition `ORDERED` status. From Sprint 5: a user-account removal would be blocked by the approved-award trigger; cited manual scores are labelled "score manual 1"; AI notes on an awarded RFQ can show "out of date"; downgrading past 0018 or 0020 fails on a database with data. Sprint 12 items unchanged.
