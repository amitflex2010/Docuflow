# Sprint 9: Invoice Matching and Exceptions Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans. Steps use checkbox syntax.

**Goal:** A confirmed invoice is matched against what was ordered, received and accepted; every difference becomes an exception someone resolves.

**Architecture:** A pure engine (`processing/matching.py`) takes plain dicts and returns differences. `services/matching.py` gathers the facts, re-matches **a whole order at a time** with the order row locked, and stores snapshots and exceptions. AI only describes a stored result.

**Tech Stack:** FastAPI, SQLAlchemy 2, Alembic, PostgreSQL 17 RLS, Celery, React + TS.

**Spec:** `DocuFlow_AI_Updated_Source_to_Pay_Implementation_Plan.md` "Sprint 9", §4.8. Design approved in chat 2026-12-19.

## Global Constraints

- Never open or commit `.env`. Tests never call OpenAI. **At most two paid calls** in the live check, all kinds together. LangGraph skipped.
- No new top-level folders; one file per feature per folder; one migration per task.
- New tenant tables: `tenant_id`, forced RLS, grants to `docuflow_app` only, composite `(tenant_id, id)` FKs, a cross-tenant test.
- Modes: `order`, `receipt` (default), `inspection`. Defaults: quantity 0%, price 0%, amount Rs 1. Per item category: mode, quantity %, price %.
- Branch `sprint9`; push and open PR, do not merge.

## Rulings made in planning

- **Agreed price** is from the latest order version the supplier accepted, not `sent_version`.
- **Price** is compared net: order `unit_price × (1 − discount_pct/100)`, invoice `(qty × unit_price − discount) / qty`. Only an overcharge is a difference. A header discount is not spread over lines.
- **Quantity ceiling:** `order` mode: ordered. `receipt`: received − rejected. `inspection`: accepted. `over_invoiced` means above max(ordered, ceiling), so an extra delivery a manager kept can be paid.
- **Cumulative:** invoices of an order are matched in `reviewed_at` order; only matched ones claim quantity and freight; tolerance applies to the running total.
- **Supplier:** compare GSTINs when both the invoice and the supplier record have one; otherwise names (letters and digits only, one containing the other).
- **Missing PO** stays a review block (Sprint 8), so it never reaches matching.
- **Acceptance** of a difference holds only while its fingerprint (type, line, every compared value) is unchanged.
- **A policy change** applies from the next match; "Match again" applies it now.
- **Locks:** order first, then document, everywhere.
- **Warehouse and QC** (no `purchase_orders.read`) see only quantity and unit exceptions assigned to their team: no prices, no invoice file.

## Review Focus

1. A receipt posted while an invoice on the same order is confirmed: no deadlock, both reflected (Task 3).
2. Two 50-unit invoices pass and a third is over, with a non-zero tolerance not multiplied (Task 2).
3. A discounted order line against an invoice showing the net price: no rate variance (Task 2).
4. A receipt reversed after an invoice matched: it returns to exception, and the supplier no longer sees "accepted" (Tasks 3, 5).
5. A warehouse user opening the queue sees no money anywhere in the response (Task 4).

---

### Task 1: Matching policy

**Files:** Create `database/migrations/versions/0036_match_policy.py`, `backend/app/services/match_policy.py`; modify `models/tables.py`, `schemas/settings.py`, `api/settings.py`, `tests/conftest.py`. Test `tests/integration/test_match_policy.py`.

**Interfaces — Produces:**
- Table `match_policies(tenant_id PK, version int, mode text, quantity_pct numeric(6,3), price_pct numeric(6,3), amount numeric(12,2), categories jsonb)`.
- `match_policy.read(context) -> dict` (keys `version, mode, quantity_pct, price_pct, amount, categories:[{category_id, mode, quantity_pct, price_pct}]`; defaults with `version` 0 when no row); `update(context, values) -> dict` (version + 1, audited `settings.match_policy_changed`).
- `GET /api/v1/settings/match-policy` (`members.read`), `PUT` (`settings.manage`).

- [ ] Tests: `test_defaults_before_anything_is_saved`; `test_saving_bumps_the_version_and_is_audited`; `test_a_category_must_be_ours_and_listed_once` (422); `test_percentages_outside_0_to_100_are_refused`; `test_only_an_admin_changes_it` (403); `test_policy_stays_inside_the_organization`.
- [ ] RED, implement, GREEN, commit.

### Task 2: The engine

**Files:** Create `backend/app/processing/matching.py`. Test `tests/integration/test_matching_engine.py`.

**Interfaces — Produces:**
- `pair(items, lines) -> list[dict]`: each `{order_line: int|None, freight: bool}`. Keeps a chosen `order_line`/`is_freight`; else freight if the description says freight or transport; else the only order line; else the single best word overlap ≥ 0.5.
- `match(invoice, items, *, lines, supplier, order_cancelled, duplicates, claimed, claimed_freight, freight, amount_tolerance) -> list[dict]`.
  `lines`: `{line_no: {description, unit, price (net), tax_rate, ordered, received, accepted, rejected, mode, quantity_pct, price_pct}}`. Each difference: `{key, type, line, message, acceptable, team, fingerprint}`.
  Types: `supplier_mismatch, order_cancelled, no_lines, unpaired_line, incomplete_line, unit_mismatch` (not acceptable); `duplicate, over_invoiced, quantity_variance, missing_qc, rate_variance, tax_variance, freight_variance, total_variance` (acceptable).
  Teams: quantity/over → warehouse; missing_qc → qc; rate/tax/freight/total → purchase; rest → accounts.
  `total_variance` only when there is no other difference: invoice total above Σ qty × agreed price × (1 + tax) + freight billed, by more than the amount tolerance.
- `claims(items, pairs) -> tuple[dict[int, Decimal], Decimal]`: quantity per order line, and freight.

- [ ] Tests (ordered 100 throughout): `test_100_received_95_accepted_100_invoiced_in_inspection_mode` → `missing_qc`; `test_rejected_goods_are_not_payable_in_receipt_mode` → `quantity_variance`; `test_pending_inspection_does_not_block_receipt_mode` → none; `test_95_accepted_95_invoiced_matches`; `test_order_mode_needs_no_receipt`; `test_claims_reduce_what_is_left_and_tolerance_is_not_repeated` (qty 1%: claimed 50 + 51 passes, claimed 101 + 1 fails); `test_beyond_the_order_is_over_invoiced`; `test_kept_extra_delivery_can_be_billed`; `test_price_tolerance_boundary`; `test_discounted_order_price_matches_net_price`; `test_cheaper_is_fine`; `test_tax_rate_differs`; `test_freight_over_the_order_freight`; `test_unexplained_total`; `test_supplier_by_gstin_then_name`; `test_unpaired_unit_and_incomplete_lines_cannot_be_accepted`; `test_fingerprint_changes_with_the_figures`; `test_pairing_suggestions`.
- [ ] RED, implement, GREEN, commit.

### Task 3: Matching stored, and re-run when the facts change

**Files:** Create `0037_matching.py`, `backend/app/services/matching.py`; modify `services/invoice_review.py`, `receipts.py`, `inspections.py`, `purchase_orders.py` (send, cancel, close), `schemas/documents.py`, `api/documents.py`, `models/tables.py`, `conftest.py`. Test `tests/integration/test_matching.py`.

**Interfaces — Produces:**
- `invoice_items.order_line int`, `invoice_items.is_freight boolean not null default false` (both in `ITEM_FIELDS`, so corrections are recorded; changing the order clears `order_line`).
- `documents.match_status text check in ('matched','exception')`.
- `match_results(id, tenant_id, document_id, order_id, status 'matched'|'exception'|'approved', policy_version, input_hash, snapshot jsonb, created_at)` — app SELECT, INSERT only. A row is added only when `input_hash` or status changes.
- `match_exceptions(id, tenant_id, document_id, key, type, line, message, acceptable, team, fingerprint, status 'open'|'accepted'|'closed', decided_by, decided_note, decided_at, created_at)`, unique `(tenant_id, document_id, key)`.
- `matching.rematch(context, order_id)`: order already locked, no commit. `matching.view(context, document) -> dict|None` (`status, mode per line, pairs, order_lines, exceptions, matched_at`).
- `POST /api/v1/documents/{id}/match` (`invoices.review`); detail gains `match`; list gains `match_status`.

- [ ] Tests: `test_confirming_with_nothing_received_raises_an_exception`; `test_receiving_the_goods_clears_it`; `test_partial_receipts_and_partial_invoices_reconcile`; `test_reversing_a_receipt_reopens_the_match`; `test_inspection_rejection_and_reversal_rematch`; `test_rejecting_an_invoice_frees_its_quantity`; `test_a_correction_returns_it_to_pending_and_unmatched`; `test_the_price_is_the_accepted_versions`; `test_a_receipt_and_a_confirm_at_once` (two threads, both succeed); `test_snapshots_keep_policy_version_and_only_grow_on_change`; `test_match_tables_stay_inside_the_organization`.
- [ ] RED, implement, GREEN, run invoice review, receipts, inspections and order tests, commit.

### Task 4: The exception queue

**Files:** Create `0038_exception_notes.py`, `backend/app/services/match_exceptions.py`, `api/exceptions.py`, `schemas/exceptions.py`; modify `core/permissions.py`, `main.py`, `middleware/body_limit.py`, `models/tables.py`, `conftest.py`. Test `tests/integration/test_match_exceptions.py`.

**Interfaces — Produces:**
- Permissions `exceptions.read` (owner, admin, accounts, purchase, warehouse, qc, finance_approver, auditor), `exceptions.act` (all of these but finance_approver and auditor), `exceptions.accept` (owner, admin, accounts_manager, purchase_manager).
- `exception_notes(id, tenant_id, exception_id, user_id, kind 'note'|'assigned'|'accepted', note, filename, content_type, size_bytes, storage_key, created_at)` — app SELECT, INSERT only.
- `GET /api/v1/exceptions` (open ones; `?all=true`), `GET /{id}`, `POST /{id}/notes` (multipart `note`, optional `file`), `GET /{id}/notes/{note_id}/file`, `POST /{id}/assign {team}`, `POST /{id}/accept {note, fingerprint}`. Accept re-matches the order; a stale fingerprint is 409.

- [ ] Tests: `test_the_queue_lists_open_differences`; `test_assigning_and_noting_are_audited_with_evidence`; `test_a_manager_accepts_and_the_invoice_is_matched`; `test_an_executive_cannot_accept` (403); `test_some_differences_cannot_be_accepted` (422); `test_an_acceptance_lapses_when_the_figures_change`; `test_accepted_quantity_counts_against_later_invoices`; `test_warehouse_sees_quantities_only` (no `rate_variance`, no price or filename anywhere); `test_money_differences_cannot_be_assigned_to_warehouse` (422); `test_exceptions_stay_inside_their_organization`.
- [ ] RED, implement, GREEN, commit.

### Task 5: What the supplier sees, and re-match on their acceptance

**Files:** Create `0039_invoice_portal_match.py`; modify `worker.py`, `core/queue.py`, `api/portal.py`, `services/matching.py`, `tests/conftest.py`. Test additions to `test_invoice_portal.py`.

**Interfaces — Produces:** `supplier_order_invoices` replaced with the same signature: `accepted` needs `review_status='reviewed' AND match_status='matched'`, else `under_review`. Task `match_order(tenant_id, order_id)`; `queue.enqueue_match(tenant_id, order_id)` after a supplier acknowledges.

- [ ] Tests: `test_accepted_only_once_matched`; `test_a_reversed_receipt_takes_accepted_back`; `test_accepting_a_new_version_rematches`. Update the Sprint 8 tests that expected `accepted` straight after confirm.
- [ ] RED, implement, GREEN, run supplier isolation tests, commit.

### Task 6: AI explanation

**Files:** Create `0040_match_explanations.py`, `backend/app/processing/match_explain.py`; modify `worker.py`, `core/queue.py`, `services/matching.py`, `api/documents.py`, `schemas/documents.py`, `models/tables.py`, `conftest.py`. Test `tests/integration/test_match_explanation.py`.

**Interfaces — Consumes:** `explain.Explanation`, `explain.verify`, latest `match_results.snapshot`. **Produces:** `POST /documents/{id}/match/explanation` (`invoices.review`, 202); `match.explanation {status, statements, error}`; one per result `input_hash`, at most 5 per invoice; supplier names and GSTINs not sent.

- [ ] Tests (fake extractor): `test_statements_cite_the_match_and_invented_figures_are_dropped`; `test_asking_twice_makes_one_call`; `test_the_limit_per_invoice`; `test_no_key_is_reported`; `test_explanations_change_nothing`.
- [ ] RED, implement, GREEN, commit.

### Task 7: Screens

**Files:** Create `frontend/web/src/pages/Exceptions.tsx`, `src/Matching.test.tsx`; modify `InvoiceReview.tsx`, `Documents.tsx`, `Dashboard.tsx`, `Settings.tsx`, `services/api.ts`, `styles.css`.

- [ ] Tests: `shows the match result and each difference`; `pairing a line and marking freight is saved`; `match again and explain call the API`; `the queue lets a manager accept with a reason and hides accept from others`; `warehouse queue shows no invoice link`; `an admin edits the matching policy`.
- [ ] RED, implement, GREEN, web suite, build, commit.

### Task 8: Documentation and verification

**Files:** Create `docs/matching.md`; modify `README.md`, `docs/invoices.md`.

- [ ] Grep README and docs for claims this sprint makes stale.
- [ ] Full backend suite (stop `api worker web` first), web tests, build.
- [ ] `docker compose up -d --build`; live check on a throwaway Smoke tenant (supplier's daily read limit set as used so invoices are typed in; at most one extraction and one explanation); Chrome walkthrough; remove all throwaway data and stored files (include `exception_notes.storage_key`).
- [ ] Commit `docs: sprint 9`. Review the branch, push, open PR, do not merge.

## Deferred

Carried, unchanged: Sprint 8 minors (PR #9), Sprint 7 (PR #8), Sprint 6 (PR #7). Sprint 10: payment terms and due dates, approvals. Sprint 12: session purge, app role writing tenants/users, sign-in rate limits, test packages in runtime image.
