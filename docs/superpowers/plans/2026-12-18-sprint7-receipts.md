# Sprint 7: Delivery, Goods Receipt and Quality Inspection Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Record what the supplier says is coming, what the warehouse receives and what quality accepts, against a purchase order.

**Architecture:** Extends the Sprint 6 order code. Receipts and inspections are append-only records under forced row security; balances are **summed from posted rows while the order row is locked**, never stored as counters. An order line is identified across versions by `(order_id, rfq_line_no)`.

**Tech Stack:** FastAPI, SQLAlchemy 2 (sync), PostgreSQL 17 RLS, Alembic, Celery, React 19, Vitest, Docker Compose project `docuflow`.

**Spec:** `DocuFlow_AI_Updated_Source_to_Pay_Implementation_Plan.md` (§4.7, §8.5, Sprint 7)

## Global Constraints
- Branch `sprint7`. No new top-level folders; one file per feature per existing folder; one migration per task that needs one.
- Every new tenant table: `tenant_id`, forced RLS, grants, composite `(tenant_id, id)` foreign keys, a cross-tenant test. `test_every_tenant_table_has_forced_row_security` stays green. Add new tables to `tests/conftest.py` `TABLES`.
- The supplier role never writes a business row directly: `SECURITY DEFINER` functions only. Update `EXPECTED` and function privileges in `tests/integration/test_supplier_isolation.py`.
- Posted records are never edited: reverse with a reason and enter again; every change writes `AuditLog`.
- Lock order: approval task, then order row, then receipt/inspection rows.
- Responses under `/api/v1/receipts` and `/api/v1/inspections` carry **no** price, tax, discount or total.
- Tests: `docker compose run --rm test`; web `docker compose run --rm --no-deps web npm test` and `npm run build`. Never run them concurrently. Never `docker compose down -v`; never read `.env`.
- Commits end `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`.

## Permissions (Task 1 adds all of them)
- `receipts.read`: owner, admin, purchase_manager, purchase_executive, warehouse_executive, qc_executive, accounts_executive, accounts_manager, auditor
- `receipts.record`: owner, admin, warehouse_executive
- `receipts.override`: owner, admin, purchase_manager
- `inspections.record`: owner, admin, qc_executive
- `warehouse_executive` **loses** `purchase_orders.read` (it shows prices).

## Review Focus
1. Two receipts posted at the same moment that together exceed the balance: one is refused.
2. A revision after a part receipt: cannot go below what arrived or drop that line; balances carry to the new version.
3. Fractional quantities (0.125 KG) add up exactly to "fully received".
4. Another supplier or organization sees no notice, receipt quantity or file.
5. Reversing a receipt that has a posted inspection is refused.

---

### Task 1: Permissions and delivery schedule

**Files:** Create `database/migrations/versions/0028_deliveries.py`, `backend/app/services/deliveries.py`, `backend/app/schemas/deliveries.py`, `tests/integration/test_deliveries.py`. Modify `core/permissions.py`, `models/tables.py`, `api/purchase_orders.py`, `tests/conftest.py`.

**Interfaces — Produces:** table `po_delivery_schedules(order_id, rfq_line_no, due_date, quantity)`; `deliveries.schedule(context, order_id) -> list[dict]`; `deliveries.replace_schedule(context, order_id, rows) -> list[dict]`; `GET/PUT /api/v1/purchase-orders/{id}/schedule`.

- [ ] Failing tests: `test_a_schedule_splits_a_line_over_dates` (two rows of one line totalling the ordered quantity are saved and read back); `test_a_schedule_cannot_exceed_the_ordered_quantity` (422); `test_a_schedule_is_only_for_a_sent_order` (409 on draft); `test_schedules_stay_inside_their_organization` (404); `test_warehouse_no_longer_reads_priced_orders` (403 on `GET /purchase-orders`).
- [ ] Run, watch them fail, implement, run `test_deliveries.py test_permissions.py test_purchase_orders.py` green. Commit `feat: delivery schedule and receiving permissions`.

### Task 2: Supplier dispatch notice

**Files:** Create `0029_dispatch_notices.py`. Modify `services/deliveries.py`, `services/po_portal.py`, `api/portal.py`, `schemas/portal.py`, `models/tables.py`; test `test_deliveries.py`, `test_supplier_isolation.py`.

**Interfaces — Produces:** tables `delivery_notices(id, order_id, challan_number, dispatched_on, expected_on, transporter, notes, supplier_user_id, created_at)` and `delivery_notice_lines(notice_id, rfq_line_no, quantity)`; SQL `notify_dispatch(p_order uuid, p_challan text, p_dispatched date, p_expected date, p_transporter text, p_notes text, p_lines jsonb, p_user uuid) returns uuid`; `POST /api/v1/portal/orders/{id}/notices`; `notices` in the portal order detail and `GET /api/v1/purchase-orders/{id}/notices`.

- [ ] Failing tests: `test_a_supplier_sends_a_dispatch_notice_and_the_buyer_sees_it`; `test_a_notice_needs_an_accepted_order` (409); `test_a_notice_cannot_name_another_line_or_exceed_the_order` (422); `test_a_notice_needs_a_challan_and_a_positive_quantity` (422); `test_another_supplier_cannot_notify_or_read` (404).
- [ ] RED, implement, GREEN with `test_supplier_isolation.py`. Commit `feat: supplier dispatch notices`.

### Task 3: Goods receipts, posting and balances

**Files:** Create `0030_goods_receipts.py`, `services/receipts.py`, `schemas/receipts.py`, `api/receipts.py` (register in `main.py`), `tests/integration/test_receipts.py`. Modify `models/tables.py`, `services/purchase_orders.py`, `services/po_portal.py`.

**Interfaces — Produces:**
- `goods_receipts(id, order_id, number, status draft|posted|reversed|discarded, received_on, challan_number, notes, override_reason, created_by, posted_by, posted_at, reversed_by, reversed_at, reversal_reason)` and `goods_receipt_lines(receipt_id, rfq_line_no, quantity > 0)`; triggers refuse any change to a posted or reversed receipt except posted→reversed.
- `purchase_orders.receipt_status` `none|partial|full` (shown as "Partly received" / "Fully received").
- `receipts.balances(context, order) -> dict[int, {"ordered", "received", "balance", "accepted", "rejected", "undecided": Decimal}]` (ordered from the sent version; the rest summed from posted rows; accepted and rejected stay zero until Task 5). The buyer order view carries them as `balances`.
- `GET /receipts/orders` also returns each order's delivery schedule and dispatch notices, without prices: the warehouse cannot read `/purchase-orders`.
- `GET /receipts/orders` (receivable, without prices), `POST /receipts`, `PUT /receipts/{id}` (draft), `POST /receipts/{id}/post {override_reason?}`, `POST /receipts/{id}/discard`, `GET /receipts?order_id=`, `GET /receipts/{id}`.
- `purchase_orders.receivable(order)`: status is `acknowledged` (unchanged).

- [ ] Failing tests: `test_a_part_receipt_then_the_rest_fill_the_order`; `test_fractions_add_up_to_fully_received`; `test_receiving_needs_an_accepted_order` (409); `test_over_receipt_needs_another_persons_override` (warehouse 403, creator-with-override 403, missing reason 422, purchase manager with reason 200); `test_two_posts_at_once_cannot_exceed_the_balance` (threads, one 409/422); `test_a_posted_receipt_cannot_be_changed` (API 409 and SQL `receipt_immutable`); `test_receipts_carry_no_prices`; `test_the_warehouse_sees_the_dispatch_notice_and_schedule` (challan number and quantities, no price); `test_a_receipt_date_cannot_be_in_the_future` (422); `test_receipts_stay_inside_their_organization`.
- [ ] RED, implement, GREEN. Commit `feat: goods receipts and order balances`.

### Task 4: Evidence files

**Files:** Create `0031_receipt_attachments.py`, `services/receipt_attachments.py`; modify `api/receipts.py`, `models/tables.py`; test `test_receipts.py`.

**Interfaces — Produces:** `receipt_attachments(receipt_id, inspection_id null, filename, content_type, size_bytes, storage_key, uploaded_by)`; `POST/GET /receipts/{id}/attachments`, `DELETE` only while the receipt is a draft. Follow `services/attachments.py` (10 per receipt, `files.ATTACHMENT_TYPES`, discard on failure).

- [ ] Failing tests: `test_a_challan_is_attached_and_downloaded`; `test_evidence_on_a_posted_receipt_cannot_be_removed` (409); `test_a_wrong_file_type_is_refused`; `test_attachments_stay_inside_their_organization`.
- [ ] RED, implement, GREEN. Commit `feat: receipt evidence files`.

### Task 5: Quality inspection

**Files:** Create `0032_inspections.py`, `services/inspections.py`, `api/inspections.py`, `tests/integration/test_inspections.py`; modify `schemas/receipts.py`, `models/tables.py`, `services/po_portal.py`, `services/receipt_attachments.py`.

**Interfaces — Produces:** `qc_inspections(id, receipt_id, status posted|reversed, notes, inspected_by, inspected_at, reversed_*)`, `qc_lines(inspection_id, rfq_line_no, inspected, accepted, rejected, pending, rejection_reason)` with `CHECK accepted + rejected + pending = inspected`; `POST /inspections {receipt_id, lines, notes}`; `GET /inspections?receipt_id=`; receipt detail gains per line `accepted, rejected, undecided` and `inspection_status awaiting|partial|complete`; SQL `supplier_order_receipts(p_order uuid) returns (rfq_line_no, received, rejected)`.

Evidence: an inspection is posted in one call; files are added afterwards with `POST /inspections/{id}/attachments` (`inspections.record`) and can never be removed.

Rule: on each line `inspected <= received - (accepted + rejected so far)`, so a held (pending) quantity can be decided by a later inspection.

- [ ] Failing tests: `test_quality_accepts_and_rejects_part_of_a_receipt`; `test_quantities_must_reconcile` (422); `test_rejected_needs_a_reason` (422); `test_a_held_quantity_is_decided_later`; `test_cannot_inspect_more_than_is_undecided` (422); `test_whoever_entered_or_posted_the_receipt_cannot_inspect_it` (403, owner too); `test_only_posted_receipts_are_inspected` (409); `test_a_posted_inspection_cannot_be_changed`; `test_the_supplier_sees_quantities_but_no_notes`; `test_inspection_moves_the_orders_accepted_and_rejected` (and reversing it, in Task 6, puts them back); `test_rejection_evidence_is_added_and_never_removed`; cross-organization 404.
- [ ] RED, implement, GREEN. Commit `feat: quality inspection`.

### Task 6: Corrections and the order lifecycle

**Files:** Modify `services/receipts.py`, `services/inspections.py`, `services/purchase_orders.py`, their APIs; test `test_receipts.py`, `test_po_changes.py`.

**Interfaces — Produces:** `POST /receipts/{id}/reverse {reason}` (`receipts.record` or `receipts.override`); `POST /inspections/{id}/reverse {reason}` (`inspections.record`).

- [ ] Failing tests: `test_reversing_a_receipt_restores_the_balance`; `test_a_receipt_with_an_inspection_cannot_be_reversed` (409); `test_an_order_with_goods_cannot_be_cancelled_only_closed` (409, then close 200); `test_a_revision_cannot_go_below_what_arrived_or_drop_the_line` (422); `test_balances_carry_to_the_accepted_revision`; `test_nothing_is_received_while_a_revision_is_open` (409); `test_an_inspection_and_a_reversal_of_one_receipt_at_once` (threads; exactly one succeeds — both lock the receipt row before reading its state).
- [ ] RED, implement, GREEN. Commit `feat: receipt corrections and order rules after receiving`.

### Task 7: Overdue delivery and QC hold emails

**Files:** Create `0033_delivery_alerts.py`; modify `services/po_mail.py`, `worker.py`, `services/purchase_orders.py` (reset on send); test `test_worker.py`, `test_deliveries.py`.

**Interfaces — Produces:** `purchase_orders.overdue_alerted_at`, `goods_receipts.qc_alerted_at` (the trigger allows this one column); sweeps `po_overdue_deliveries()`, `grn_qc_holds(interval)`; task `send_delivery_alerts` hourly.

Overdue: order `acknowledged`, not fully received, a scheduled quantity (or, with no schedule, `expected_delivery`) due before today in the organization's timezone and not yet received. QC hold: posted more than 2 days ago with undecided quantity. Mail goes to the order's creator, with no prices.

- [ ] Failing tests: `test_an_overdue_order_is_reported_once`; `test_a_received_or_future_delivery_is_not_reported`; `test_goods_waiting_for_quality_are_reported_once`; the task is registered and scheduled.
- [ ] RED, implement, GREEN. Commit `feat: delivery and quality alerts`.

### Task 8: Screens

**Files:** Create `frontend/web/src/pages/Receipts.tsx`, `frontend/web/src/Receipts.test.tsx`; modify `pages/Dashboard.tsx`, `pages/PurchaseOrders.tsx` (schedule, notices, received state), `pages/PortalOrders.tsx` (dispatch notice, received/rejected), `services/api.ts`, `styles.css` only if needed.

- [ ] Failing tests: warehouse lands on Receiving and sees no Orders tab or price; receiving sends the entered quantities and posts; an over-receipt error offers a reason box only to `receipts.override`; QC records accepted/rejected with a reason; history shows reversed records; supplier sends a notice; buyer saves a schedule.
- [ ] RED, implement, GREEN, `npm run build`. Commit `feat: sprint 7 screens`.

### Task 9: Documentation and live check

**Files:** Create `docs/receiving.md`; modify `README.md`, `docs/po-states.md`.

- [ ] Write the docs: states, who may do what, override, corrections, what the supplier sees, the alerts.
- [ ] Live check with throwaway accounts (tenant "Smoke S7"): schedule, notice, part receipt, inspection with a rejection, over-receipt override, reversal, alerts; Chrome walkthrough. Delete stored files **before** rows, then rows, Mailpit messages and throttle keys.
- [ ] Both suites and the build, one after another; commit `docs: sprint 7`.

## Deferred
Barcode scanning; stock ledger; returns and debit notes; conditional acceptance; invoice matching (Sprint 9); multi-step approvals (Sprint 10). Sprint 6 minors (PR #7). Sprint 12 items unchanged.
