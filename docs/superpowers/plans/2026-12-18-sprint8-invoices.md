# Sprint 8: Invoice ingestion and AI extraction

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans. Steps use checkbox (`- [ ]`) syntax.

**Goal:** A supplier or the accounts team submits an invoice; it is read, checked, shown beside the original, corrected and then confirmed or rejected. Matching is Sprint 9.

**Architecture:** Extend the existing `documents` → `invoices` pipeline; no second invoice family. Submission and review state live on `documents` (it exists before, and even without, a successful reading). Checks are pure functions computed on read. Supplier access goes only through SECURITY DEFINER functions.

**Tech Stack:** FastAPI, SQLAlchemy, Alembic, PostgreSQL RLS, Celery, React/Vitest. No new dependencies.

**Spec:** `DocuFlow_AI_Updated_Source_to_Pay_Implementation_Plan.md`, "Sprint 8" and §8.6.

## Approved design (user said yes, 2026-12-18)
- Extend the existing pipeline (the alternative, a separate supplier pipeline, was declined).
- Suppliers upload against an order in the portal; accounts may also upload paper/email invoices and pick the order in review.
- Orders the supplier accepted can be invoiced, including closed ones.
- Same supplier + invoice number is flagged, never dropped. The same file to the same order does not create a second record.
- What the AI read is kept unchanged; corrections record before, after, who.
- Daily per-supplier reading limit. GSTIN is format/checksum only. LangGraph not used. Stop before matching.

## Global Constraints
- Never read `.env`; tests never call OpenAI; only the worker gets `OPENAI_API_KEY`.
- One migration per task; head is 0033. Every new tenant table: `tenant_id`, forced RLS, grants, composite FK, cross-tenant test.
- New NOT NULL columns have defaults (the dev database holds one document and one invoice).
- Supplier role gains no table or column grants: `EXPECTED` in `test_supplier_isolation.py` stays unchanged.
- Portal files: `files.sniff` default types (PDF, PNG, JPEG), never `ATTACHMENT_TYPES`.
- Daily limit: throttle `"invoice-read"`, key `"{tenant}:{supplier}"`, 20 per 24 h. Over it the invoice is still accepted.
- Money tolerance for every arithmetic check: `Decimal("1.00")`. A check runs only when its inputs are present.
- Review states: `pending` → `reviewed` | `rejected`. Every invoice starts `pending`. Rejected is final.
- Sprint 7 and earlier deferred items are carried forward unchanged (none concern invoices).

## Review Focus
1. Double click / resend of the same file → one record, the extra stored object discarded (Task 4).
2. Indian number and date writing: `₹ 1,18,000.00`, `2,950/-`, `05/03/2026` = 5 March (Task 1).
3. Two reviewers saving at once → second gets 409 (Task 3).
4. Reading failed or over the limit → accounts can type it in; a later retry cannot overwrite it (Tasks 2, 3).
5. Correcting the invoice number or rejecting the other copy changes the duplicate flag at once (Task 3).

---

### Task 1: Value normalising and checks (pure)

**Files:** Modify `backend/app/processing/schema.py`. Create `backend/app/processing/invoice_checks.py`, `tests/integration/test_invoice_checks.py`.

**Interfaces — Produces:**
- `to_decimal`, `to_date` (widened); `to_currency(str|None)->str|None`; `to_unit(str|None)->str|None`; `to_gstin(str|None)->str|None`; `to_document_type(str|None)->str|None` (`invoice`, `credit_note`, `other`).
- `invoice_checks.gstin_ok(str)->bool`, `number_key(str|None)->str` (upper-case, only A-Z0-9),
  `check(invoice: dict|None, items: list[dict], *, order_number: str|None, master_gstin: str|None, duplicates: list[str], today: date) -> list[dict]` with `{"code","message","blocking"}`.

- [ ] **Step 1: Tests first.** Assert:
  - `to_decimal("₹ 1,18,000.00")==Decimal("118000.00")`, `"Rs. 2,950/-"`→2950, `"INR 10"`→10, `"abc"`→None.
  - `to_date` for `2026-03-05`, `05/03/2026`, `05-03-2026`, `05.03.2026`, `5 Mar 2026`, `05-Mar-2026` → 2026-03-05; `2026/13/01`, `31/02/2026` → None.
  - `to_currency`: `₹`, `Rs`, `Rs.`, `inr` → `INR`; `usd`→`USD`. `to_unit`: `nos`,`Pcs`→`NOS`; `kgs`→`KG`; `Mtr`→`M`; `ltr`→`L`; `tonne`→`MT`; `roll`→`ROLL`. `to_gstin(" 27aapfu0939f1zv ")=="27AAPFU0939F1ZV"`.
  - `gstin_ok("27AAPFU0939F1ZV")` true; `…ZW` false; `"27AAPFU0939F1Z"` false.
  - `number_key("inv/2041-A ")=="INV2041A"`.
  - A consistent invoice (10 × 250, taxable 2500, CGST 225, SGST 225, total 2950) with matching order and GSTINs gives `[]`.
  - Each code fires alone by breaking one thing. Blocking: `no_invoice` (invoice None), `no_order`, `missing_invoice_number`, `missing_invoice_date`, `missing_supplier_name`, `missing_total`, `not_an_invoice` (type `credit_note` or `other`). Non-blocking: `missing_taxable_amount`, `no_lines`, `line_amount`, `lines_total`, `header_total`, `tax_split` (IGST with CGST, or CGST≠SGST), `tax_amount`, `gstin_invalid`, `buyer_gstin_invalid`, `gstin_mismatch`, `po_mismatch`, `currency_not_inr`, `date_in_future`, `possible_duplicate`.
  - `line_amount` accepts a tax-inclusive line total (2950 at 18%); `header_total` accepts round-off and a header discount taken off; a difference of 1.00 passes and 1.01 fails.
- [ ] **Step 2:** `docker compose run --rm test pytest tests/integration/test_invoice_checks.py -q` → FAIL (import).
- [ ] **Step 3:** Implement. GSTIN: the settings pattern `^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$`, then over the first 14 characters (base 36) multiply alternately by 1, 2; add `p//36 + p%36`; check = `(36 - total % 36) % 36`.
- [ ] **Step 4:** Same command → PASS; `test_pipeline.py` still passes.
- [ ] **Step 5:** Commit `feat: invoice value normalising and arithmetic checks`.

### Task 2: Schema and extraction

**Files:** Create `database/migrations/versions/0034_invoice_review.py`, `tests/integration/test_invoice_schema.py`. Modify `models/tables.py`, `processing/schema.py` (`InvoiceData.document_type: str | None`, no default), `processing/extractor.py` (`PROMPT_VERSION="2"`, instruction: `document_type is "invoice", "credit_note" or "other".`), `processing/pipeline.py`, `services/documents.py`, `tests/integration/test_pipeline.py`.

**Produces:**
- `documents`: `source` (`internal`|`portal`, default internal), `supplier_id`, `order_id` (composite FKs), `supplier_user_id` (→`supplier_users` ON DELETE SET NULL), `sha256`, `review_status` (default `pending`), `review_note`, `reviewed_by` (→users SET NULL), `reviewed_at`, `edit_version` (default 1). `invoices.document_type`.
- Unique index `documents (tenant_id, order_id, sha256) WHERE source='portal' AND review_status <> 'rejected'`.
- Table `invoice_changes(id, tenant_id, document_id, field text, before jsonb, after jsonb, user_id, created_at)`; app role SELECT, INSERT only.
- `REVOKE UPDATE ON extractions FROM docuflow_app`.
- Backfill `sha256` from `audit_logs` `document.uploaded`; lift `FORCE ROW LEVEL SECURITY` on `documents` and `audit_logs` for that statement only and restore it.

- [ ] **Step 1: Tests first.** `test_upload_records_the_file_hash`; `test_the_original_reading_cannot_be_updated` (app UPDATE on extractions raises); `test_changes_are_append_only_and_tenant_bound`; `test_upgrade_backfills_hashes` (downgrade to 0033, insert document + audit row, upgrade, hash present, RLS forced again); in pipeline: stored values are normalised (`unit` `NOS`, `currency` `INR`, `document_type` `invoice`), prompt version `"2"`, and `test_a_reading_never_overwrites_an_entered_invoice` (invoice exists → job `succeeded`, values unchanged).
- [ ] **Step 2:** Run those files → FAIL.
- [ ] **Step 3:** Implement. `documents.retry` raises `NotRetryable` when an invoice exists or `review_status != 'pending'`.
- [ ] **Step 4:** Run `test_invoice_schema.py test_pipeline.py test_documents_api.py test_upload.py test_extractor.py test_schema.py test_db_roles.py` → PASS.
- [ ] **Step 5:** Commit `feat: invoice review columns, correction history, normalised readings`.

### Task 3: Review service and API

**Files:** Create `services/invoice_review.py`, `tests/integration/test_invoice_review.py`. Modify `api/documents.py`, `schemas/documents.py`, `services/documents.py`, `core/permissions.py` (`invoices.review` for owner, admin, accounts_executive, accounts_manager), `core/config.py`, `docker-compose.yml` (app env), `.env.example`.

**Produces:**
- `GET /api/v1/documents/orders` → `[{id, number, supplier_name}]`: orders with an `accepted` row in `po_acknowledgements` and status not `cancelled`. Declared before `/{document_id}`.
- List rows add `source, review_status, supplier_name, order_number, possible_duplicate`.
- Detail adds `review{status,note,edit_version,order_id,order_number,supplier_name,source}`, `checks[]`, `original` (from `extractions.raw.fields`, or null), `changes[{field,before,after,by,at}]`, `reading{model,prompt_version,duration_ms,input_tokens,output_tokens,cost_usd}`; `invoice.document_type`.
- `PUT /{id}/invoice` body `{edit_version, order_id, <every InvoiceOut field>, items[]}`; `POST /{id}/confirm {edit_version, note}`; `POST /{id}/reject {edit_version, reason}`. All need `invoices.review`.
- Settings `openai_input_usd_per_mtok: str = ""`, `openai_output_usd_per_mtok: str = ""`; cost is null unless both rates and both token counts exist.

Rules: lock the document row; stale `edit_version` → 409; queued/processing → 409; rejected → 409. A save with no invoice (status failed/waiting) creates one. A portal document's order cannot change (422). Linking sets `supplier_id` from the order. Saving a `reviewed` invoice returns it to `pending`. Each changed field writes one `invoice_changes` row (`items` and `order` as single fields). Confirm: any blocking check → 422; other checks without a note → 422. Reject needs a reason. Each action writes an audit log entry.

Duplicates (computed on read): other documents with an invoice, not rejected, same `number_key`, and same party — same `supplier_id`, else same supplier GSTIN, else same normalised name; never when both have different `supplier_id`.

- [ ] **Step 1: Tests first**, one per rule above, plus: original unchanged after correction; history shows before/after and person; duplicate appears for the same number on two different orders, disappears when one is corrected or rejected; not across suppliers or tenants; manual entry on a failed document; retry then refused; auditor reads but gets 403 on all three writes; other tenant gets 404 on all three writes and cannot link another tenant's order (422); cost with and without rates.
- [ ] **Step 2:** `pytest tests/integration/test_invoice_review.py -q` → FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** That file plus `test_documents_api.py test_permissions.py` → PASS.
- [ ] **Step 5:** Commit `feat: review, correct, confirm and reject invoices`.

### Task 4: Supplier submission

**Files:** Create `database/migrations/versions/0035_invoice_portal.py`, `services/invoice_portal.py`, `tests/integration/test_invoice_portal.py`. Modify `api/portal.py`, the portal order schema, `services/po_portal.py` (detail adds `invoices`, `can_invoice`), `middleware/body_limit.py`, `test_supplier_isolation.py`.

**Produces (functions, execute for `docuflow_supplier` only):**
- `supplier_can_invoice(order uuid) returns boolean`: own sent order, not cancelled, has an accepted answer.
- `submit_invoice(order, document, job, filename, content_type, extension, size, storage_key, sha256, read boolean, supplier_user) returns uuid`: locks the order; errors `order_not_found`, `invoice_not_allowed`, `invoice_limit` (50 not-rejected per order); returns the existing document id for a repeat; inserts document (`queued`, or `waiting` with error `Not read automatically: the daily limit was reached.`), job only if `read`, audit `document.uploaded` with null user and the hash.
- `supplier_order_invoices(order) returns (id, filename, submitted_at, state, invoice_number, total, reason)`: portal documents only; state `received` (queued/processing), `under_review`, `accepted`, `rejected`; number and total only when accepted; reason only when rejected.
- `POST /api/v1/portal/orders/{id}/invoices` multipart `file` → 201 order detail. 404 / 409 / 422.

Enqueue only after commit and only for a new, read document; discard the stored object on a repeat or any failure.

- [ ] **Step 1: Tests first:** submit links tenant, supplier, order, uploader, and queues; the same file twice → one document, one job, one stored object; after rejection the same file makes a new one; invoiceable per order state (not yet accepted 409, acknowledged ok, closed ok, being revised ok, revised and resent but unanswered ok, rejected_by_supplier never accepted 409, cancelled 409); 21st read of the day is stored `waiting` and accounts' retry queues it; bad type and oversize refused; another supplier's order 404; supplier sees no number/total before review, sees the rejection reason, never raw output or errors; `EXPECTED` unchanged and the three functions are supplier-only; an internal upload of the same file is rejected as already uploaded.
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run `test_invoice_portal.py test_supplier_isolation.py test_po_response.py test_dispatch*.py test_deliveries.py` (those that exist) → PASS.
- [ ] **Step 5:** Commit `feat: suppliers submit invoices against their orders`.

### Task 5: Review screen

**Files:** Create `frontend/web/src/pages/InvoiceReview.tsx`, `frontend/web/src/InvoiceReview.test.tsx`. Modify `pages/Documents.tsx`, `services/api.ts`, `App.tsx`, the stylesheet.

Original on the left (`<iframe>` for PDF, `<img>` for PNG/JPEG, source set once per selected document so the 4-minute link refresh does not reload it); on the right the checks, the form (header fields, document type, order picker for internal uploads, editable lines with add/remove), Save, Confirm with note, Reject with reason, history, reading metrics. Read-only without `invoices.review` or when rejected.

- [ ] **Step 1: Tests:** checks are listed; saving sends `edit_version` and the edited value; confirm sends the note; a 409 message is shown; no write controls without the permission; the preview `src` does not change when the link refreshes; the list marks a possible duplicate.
- [ ] **Step 2:** `docker compose run --rm --no-deps web npm test` → FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Tests and `npm run build` → PASS.
- [ ] **Step 5:** Commit `feat: side-by-side invoice review screen`.

### Task 6: Portal invoice upload

**Files:** Modify `pages/PortalOrders.tsx`, `services/api.ts`, `Portal*.test.tsx`.

- [ ] **Step 1: Tests:** upload form only when `can_invoice`; upload posts the file and lists it; state labels `Received`, `Being checked`, `Accepted`, `Rejected: <reason>`; the server's refusal is shown.
- [ ] **Steps 2–4:** RED, implement, tests and build PASS.
- [ ] **Step 5:** Commit `feat: upload an invoice from the supplier portal`.

### Task 7: Documentation and verification

**Files:** Create `docs/invoices.md` (states, checks, duplicate rule, limits, cost settings). Modify `README.md` ("Not built yet").

- [ ] Full backend suite (stop `api worker web` first, bring them back), web tests, build.
- [ ] `docker compose up -d --build`; live check on a throwaway Smoke tenant with **at most two** paid extractions; remove all throwaway data and verify only the user's account and "test" remain.
- [ ] Chrome walkthrough: supplier uploads, accounts reviews side by side (confirm the inline preview renders), auditor read-only.
- [ ] Commit `docs: sprint 8`. Self-review the branch, push `sprint8`, open the PR, do not merge.
