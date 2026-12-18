# Sprint 4: Supplier Quotes and Quote Extraction Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** An invited supplier enters a structured quote (or uploads a quote file and confirms what the AI read from it), submits it as a frozen, timestamped version, and can revise only before the deadline or when the buyer allows it; the buyer sees submitted quotes once the RFQ is closed.

**Architecture:** Extend `backend/app` in place, one file per feature in each existing folder. Supplier writes go through the `docuflow_supplier` role, so row policies, column grants, a deadline check and an immutability trigger are enforced by the database, not by portal code. Submitting calls a SECURITY DEFINER function that freezes the version, computes totals in SQL and sets the timestamp. Quote files reuse the Phase 2 reader (PDF text, then OCR) and OpenAI extractor; the extraction flow is a few plain functions (classify, extract, normalize, validate, review), with raw model output and the normalized quote stored separately.

**Tech Stack:** As before (FastAPI, sync SQLAlchemy, Alembic, PostgreSQL forced RLS, Celery, VersityGW, React). No new dependencies.

**Spec:** `DocuFlow_AI_Updated_Source_to_Pay_Implementation_Plan.md`, Sprint 4 (line 1216), sections 4.4, 5.1, 7.7, 8.3, 9.2, 14.2.

## Global Constraints

- No new top-level folders. Branch: `sprint4`. Stage files **by name**; never `git add -u` without `git status` first. Never `docker compose down -v`. Never touch `.env` or other Docker projects. Tests never call OpenAI; only the worker container holds the key.
- All addresses under `/api/v1`. Portal routes use `portal_context` (supplier cookie) and never accept an internal session, and the reverse.
- Every new tenant table: `tenant_id`, forced RLS, grants, composite `(tenant_id, id)` foreign keys, cross-tenant test; the Sprint 2 guard `test_every_tenant_table_has_forced_row_security` stays green. Supplier-role grants are column-level, and the exact-privilege test in `test_supplier_isolation.py` is updated to the new list (it must fail on anything else).
- One migration per task (0015 onwards). Money and quantities are `numeric(18,4)`; currency is INR only for now (column `CHECK (currency = 'INR')`).
- Allowed attachment types as Sprint 2 (`ATTACHMENT_TYPES`: pdf, png, jpg, xlsx) with the same size limits; max 10 attachments per quote version; stored privately under the tenant, served only by short-lived signed links after a supplier-scoped check.
- A submitted version is immutable for every role, including the owner role: a trigger refuses UPDATE and DELETE on it and on its lines and attachments.
- Submitted timestamps come from the database (`now()`), never from the client.
- Quote-related application logs never contain email addresses or quote values.
- No new top-level permissions: buyers read quotes with `rfqs.read` and change state with `rfqs.manage`.

## Review Focus

- A supplier PUTs, submits or attaches to a quote after the deadline with no buyer permission, or after the RFQ was cancelled: refused by the database function, not just by the API.
- Two browser tabs: the same draft saved twice with the same `version`, or submitted twice at once (double click): one wins, no duplicate version, the second gets a clear 409.
- A buyer asks for the quote list before the RFQ closes: sealed (count only, no prices); after close, the latest submitted version of each supplier is shown, with older versions listed.
- Extraction: a scanned PDF with no text, an Excel file, a document that is not a quotation, totals that do not add up, items that match no RFQ line, an RFQ reference for a different RFQ: none of them silently fill the quote; each ends in a review state with an issue the supplier can read.
- A revision grant: expires; applies to one supplier only; a revision after close does not reopen the RFQ for anyone else; the earlier submitted version stays visible and unchanged.

## Deferred pick-ups scheduled to this sprint

Orphaned stored file after a failed database write (all upload paths); dead-worker retry delay (Task 1).

---

### Task 1: Deferred worker and upload items

**Files:**
- Modify: `backend/app/services/documents.py`, `backend/app/services/attachments.py`, `backend/app/services/rfq_attachments.py`, `backend/app/processing/pipeline.py`, `backend/app/worker.py`
- Test: `tests/integration/test_upload.py`, `tests/integration/test_worker.py`, `tests/integration/test_pipeline.py` (whichever exist; add a test file only if none fits)

**Interfaces:** none new.

- [ ] **Step 1: Write failing tests.** (a) For documents, requisition attachments and RFQ attachments: when the database write fails after `storage.put` (monkeypatch the commit or a repository call to raise), the stored object is deleted and the request fails cleanly; assert with a fake storage that records `put` and `delete`. (b) Dead worker: a job whose `locked_until` was set by a worker that died is picked up by `stale_jobs()` within `LOCK`, and `LOCK` equals the Celery hard time limit plus 60 seconds (read both from code), replacing the fixed 15 minutes so a dead worker costs about 11 minutes, not 15 plus a sweep.
- [ ] **Step 2: Run; expect FAIL.** `docker compose run --rm test pytest -q tests/integration/test_upload.py tests/integration/test_worker.py`.
- [ ] **Step 3: Fix.** Wrap each `put`-then-write in try/except that deletes the object and re-raises (never masks the original error; a failed delete is logged without the key). Set `LOCK = timedelta(seconds=celery_app.conf.task_time_limit + 60)` via one shared constant; keep the existing `task_time_limit < LOCK` test green. Rule in the ledger that a heartbeat was considered and rejected as larger than this sprint needs.
- [ ] **Step 4: Run the whole backend suite; expect green.**
- [ ] **Step 5: Commit** `fix: pick up deferred upload and worker items`.

### Task 2: Quote tables and database-enforced rules

**Files:**
- Create: `database/migrations/versions/0015_quotes.py`, `tests/integration/test_quote_isolation.py`
- Modify: `backend/app/models/tables.py`, `tests/conftest.py` (TABLES), `tests/integration/test_supplier_isolation.py` (exact privilege list), `tests/helpers.py` (a `seed_quote` helper)

**Interfaces:**
- Produces tables: `supplier_quotes(id, tenant_id, rfq_id, supplier_id, created_at; UNIQUE(tenant_id, rfq_id, supplier_id); FK (tenant_id, rfq_id, supplier_id) to `rfq_supplier_invitations`)`; `supplier_quote_versions(id, tenant_id, quote_id, version_no, status draft|submitted, currency, valid_until date, delivery_days int, warranty_months int, payment_terms, freight numeric, notes, edit_version int, subtotal, tax_total, grand_total, submitted_at, created_at; UNIQUE(quote_id, version_no); at most one draft per quote)`; `supplier_quote_lines(id, tenant_id, version_id, rfq_line_no, description, spec_response, quantity, unit_code, unit_price, discount_pct, tax_rate, line_delivery_days, no_bid bool, UNIQUE(version_id, rfq_line_no))`; `quote_attachments(id, tenant_id, version_id, filename, content_type, size_bytes, storage_key, uploaded_at)`; `quote_events(id, tenant_id, quote_id, version_id, kind, detail jsonb, created_at)` append-only. New columns on `rfq_supplier_invitations`: `revision_until timestamptz`, `revision_reason text`.
- Produces functions (SECURITY DEFINER, `SET search_path = public, pg_temp`): `quote_may_edit(p_rfq uuid) -> boolean` (the caller's own invitation is not declined, and either the RFQ is `published` with a future deadline, or `revision_until > now()`; reads `app.tenant_id` / `app.supplier_id`); `submit_quote_version(p_version uuid) -> timestamptz` (own draft only, `quote_may_edit`, at least one priced line, `valid_until` and `delivery_days` set, `valid_until` not in the past; computes `subtotal = sum(qty*price*(1-discount/100))`, `tax_total = sum(that*tax_rate/100)`, `grand_total = subtotal + tax_total + freight`, rounded half-up to 2 decimals per line; sets `status='submitted'`, `submitted_at=now()`, sets the invitation to `responded`, writes a `submitted` event; raises a distinct error text per refusal). Execute rights: `docuflow_supplier` only.
- Policies: app role sees its tenant's rows; supplier role sees and writes only rows of its own supplier, only while `status='draft'` and `quote_may_edit(rfq_id)`. Supplier column grants exclude `status`, `submitted_at`, `subtotal`, `tax_total`, `grand_total`, `edit_version` is granted for UPDATE so the app can bump it. Trigger `forbid_submitted_change` on versions, lines and attachments refuses UPDATE/DELETE when the version is submitted, for every role.

- [ ] **Step 1: Write failing tests** in `test_quote_isolation.py` (as the supplier role, via `set_supplier_context`): own draft insert/update works; another supplier's or tenant's rows are invisible and unwritable; `status`, `submitted_at`, totals cannot be written; submit with the function sets timestamp and `responded`, computes totals for three fixed cases (discount, tax, freight, rounding) and refuses each invalid case (no priced line, missing delivery days, past `valid_until`); after submit every UPDATE and DELETE on version, lines and attachments fails for supplier, app and owner roles; after the deadline and with no `revision_until`, insert/update/submit are refused, and allowed again when `revision_until` is in the future; a declined invitation cannot quote; a cancelled RFQ cannot be quoted; two submits of the same version: the second is refused. The exact-privilege test lists the new column grants.
- [ ] **Step 2: Run; expect FAIL.**
- [ ] **Step 3: Write migration 0015, models, helper.** Totals math lives only in the SQL function; a pure-Python mirror used for draft previews is added in Task 3 and tested against the same three cases.
- [ ] **Step 4: Run the new tests, then the whole suite; expect green.**
- [ ] **Step 5: Commit** `feat: supplier quote tables with database-enforced freezing`.

### Task 3: Supplier quote service and portal API

**Files:**
- Create: `backend/app/services/quotes.py`, `backend/app/services/quote_attachments.py`, `backend/app/services/quote_math.py`, `backend/app/schemas/quotes.py`, `tests/integration/test_quotes.py`
- Modify: `backend/app/api/portal.py` (routes), `backend/app/services/portal.py` (`accepting` per supplier now includes `revision_until`; `can_quote`), `backend/app/schemas/portal.py`

**Interfaces:**
- Consumes: Task 2 tables and functions; `PortalContext`; `files.sniff`, `Storage`.
- Produces `quote_math.line_total(qty, price, discount_pct) -> Decimal` and `quote_math.totals(lines, freight) -> Totals(subtotal, tax_total, grand_total)` (same rounding as SQL); `quotes.view(context, rfq_id)`, `quotes.save_draft(context, rfq_id, body)`, `quotes.submit(context, rfq_id)`, `quotes.revise(context, rfq_id)`, `quotes.decline(context, rfq_id)`.
- Routes under `/api/v1/portal`: `GET /rfqs/{id}/quote` (versions list with submitted ones read-only, the draft in full, `can_edit`, `can_revise`); `PUT /rfqs/{id}/quote` (create-or-replace the draft: header and lines keyed by `rfq_line_no`, body carries `edit_version` once a draft exists; 409 on a stale one; lines for RFQ line numbers that do not exist are 422; at most one line per RFQ line); `POST /rfqs/{id}/quote/revise` (new draft copied from the latest submitted version, only when `can_revise`: there is a submitted version, no open draft, and the RFQ is accepting or a grant is live); `POST /rfqs/{id}/quote/submit`; `POST /rfqs/{id}/decline`; `POST|DELETE /rfqs/{id}/quote/attachments`, `GET .../attachments/{aid}/file`.

- [ ] **Step 1: Write failing tests** (suppliers in two organizations, fake storage): draft save and reload; stale `edit_version` 409; submit freezes (a second PUT then creates nothing and returns 409 "submitted"); double submit gives one version; invalid submit messages are readable (not SQL text); after deadline PUT/submit/attach return 409 with the reason, and succeed with a live grant; revise copies lines and numbers `version_no` 2 while version 1 stays byte-identical; decline blocks quoting; supplier B cannot read, write, attach to or download supplier A's quote or file (404), nor the same RFQ number in another tenant; cookie crossing 401; attachments: type and size limits, max 10, removal deletes the stored object, upload after submit refused; quote values never appear in captured logs; totals from the API equal `quote_math` and the SQL function on the three Task 2 cases.
- [ ] **Step 2: Run; expect FAIL.**
- [ ] **Step 3: Implement.** Services run on the supplier-role session from `portal_context`; every query also filters by the context's supplier id. Map database refusals to 409 with fixed messages. Delete the stored object if the database write after upload fails (Task 1 pattern).
- [ ] **Step 4: Run the new tests, then the whole suite; expect green.**
- [ ] **Step 5: Commit** `feat: supplier quotes in the portal`.

### Task 4: Buyer view, controlled revision and clarifications

**Files:**
- Create: `database/migrations/versions/0016_clarifications.py`, `backend/app/services/quote_review.py`, `backend/app/services/clarifications.py`, `backend/app/schemas/clarifications.py`, `tests/integration/test_quote_review.py`, `tests/integration/test_clarifications.py`
- Modify: `backend/app/api/rfqs.py` (buyer routes), `backend/app/api/portal.py` (supplier clarification routes), `backend/app/models/tables.py`, `tests/integration/test_supplier_isolation.py`, `tests/conftest.py`

**Interfaces:**
- Consumes: Task 2 and 3.
- Produces table `rfq_clarifications(id, tenant_id, rfq_id, supplier_id, question, asked_at, answer, answered_by, answered_at, share_with_all bool default false)`, composite FK to the invitation; supplier role: SELECT rows of its own supplier plus rows with `share_with_all` on RFQs it is invited to (column grant excludes `supplier_id` and `answered_by`), INSERT of its own question only while the RFQ is accepting or a grant is live.
- Buyer routes (`rfqs.read` to read, `rfqs.manage` to change): `GET /rfqs/{id}/quotes` returns `{sealed: true, submitted_count}` until the RFQ is `closed`, then the latest submitted version of each supplier with totals and lines, plus its older versions; `GET /rfqs/{id}/quotes/{quote_id}/versions/{n}` (closed only; attachments as signed links); `POST /rfqs/{id}/invitations/{inv}/allow-revision {days: 1..7, reason}` (RFQ `published` or `closed`; sets `revision_until`, writes an RFQ event and audit row, emails that supplier without the address in logs; the supplier's `accepting` becomes true for that RFQ only); `GET /rfqs/{id}/clarifications`; `POST /rfqs/{id}/clarifications/{cid}/answer {answer, share_with_all}` (emails the asker; sharing does not reveal the asker).
- Supplier routes: `GET /portal/rfqs/{id}/clarifications`, `POST /portal/rfqs/{id}/clarifications {question}` (max 1000 chars, 20 per RFQ per supplier).

- [ ] **Step 1: Write failing tests:** sealed before close (count only, no prices) and open after; auditor can read after close, requester and department head get 404; allow-revision validation (days range, reason required, closed or published only, cancelled and draft refused) and expiry (grant in the past behaves as none); a grant for supplier A does not let supplier B edit; version 1 unchanged after a revision grant and submission of version 2; both versions visible to the buyer, latest marked; clarification asked, answered privately (other supplier sees nothing), answered with `share_with_all` (other supplier sees question and answer but not who asked); question limits; cross-tenant isolation for every new table; emails sent via the `mailbox` fixture with no address in events or logs.
- [ ] **Step 2: Run; expect FAIL.**
- [ ] **Step 3: Implement.** Update the exact-privilege test for the supplier role.
- [ ] **Step 4: Run new tests and the whole suite; expect green.**
- [ ] **Step 5: Commit** `feat: quote review, revision grants and clarifications`.

### Task 5: Quote file extraction

**Files:**
- Create: `database/migrations/versions/0017_quote_extractions.py`, `backend/app/processing/quote_schema.py`, `backend/app/processing/quote_normalize.py`, `backend/app/processing/quote_pipeline.py`, `tests/integration/test_quote_extraction.py`, `tests/unit/test_quote_normalize.py` (or the project's existing unit-test folder)
- Modify: `backend/app/processing/extractor.py` (generic over schema and instructions; invoice behaviour unchanged), `backend/app/core/queue.py` (`enqueue_quote_extraction`), `backend/app/worker.py` (task `extract_quote`, sweep `sweep_stale_quote_extractions`), `backend/app/api/portal.py`, `backend/app/models/tables.py`, `tests/integration/test_supplier_isolation.py`, `tests/conftest.py`

**Interfaces:**
- Produces table `quote_extractions(id, tenant_id, version_id, attachment_id UNIQUE, supplier_id, status queued|processing|extracted|needs_review|unsupported|failed|applied, attempts, locked_until, raw jsonb, normalized jsonb, issues jsonb, model, input_tokens, output_tokens, error, created_at, updated_at)`: raw model output and the normalized quote are separate columns; supplier role may INSERT a queued row for its own draft attachment and SELECT `id, version_id, attachment_id, status, normalized, issues, error` only; the worker updates as the application role.
- `quote_schema.QuoteData` (all text-or-null, like `InvoiceData`): `document_type`, `supplier_name`, `rfq_reference`, `valid_until`, `delivery_days`, `warranty`, `payment_terms`, `freight`, `currency`, `items[{description, quantity, unit, unit_price, discount, tax_rate, line_total, delivery_days}]`.
- `quote_normalize.normalize(data: QuoteData, rfq_lines: list[RfqLineInfo], rfq_number: str) -> Normalized(header, lines, issues)`: pure and deterministic. Parses numbers and dates with the invoice helpers; unit aliases (kg, kgs, kilogram, nos, no, pcs, piece, ...) mapped to the RFQ line's unit code; items matched to RFQ lines by an explicit line number in the description, else by normalized-description similarity ≥ 0.6 with a unique best match; each item and RFQ line used once. Issue codes: `not_a_quotation`, `rfq_reference_mismatch`, `unmatched_item`, `unmapped_rfq_line`, `unit_mismatch`, `missing_price`, `total_mismatch` (line total differs from qty×price×discount by more than 1%), `missing_valid_until`, `missing_delivery`, `currency_not_inr`. Status is `needs_review` when any issue exists, else `extracted`.
- `quote_pipeline.run(tenant_id, extraction_id, *, storage, extractor, enqueue, read=read_pages) -> str`: claim in one short transaction (idempotent; a second delivery is skipped), read the file (xlsx is `unsupported`; scanned PDFs use OCR via `read_pages`), call the extractor with no transaction open, write raw and normalized in one transaction that first checks the attempt still owns the row; transient errors retry up to 3 attempts with backoff; permanent errors and a missing key end in `failed` with a readable message.
- Portal routes: `GET /portal/rfqs/{id}/quote/extractions`; `POST /portal/rfqs/{id}/quote/attachments` also creates the queued extraction (not for xlsx: `unsupported`) and enqueues it after commit; `POST /portal/rfqs/{id}/quote/extractions/{eid}/apply` replaces the draft's header and lines with the normalized values (the UI shows them beside the current draft and asks first; the body must carry the draft's `edit_version`, and lines that matched no RFQ line are left out), sets status `applied`, and never submits.

- [ ] **Step 1: Write failing tests.** Unit: `normalize` on a clean quotation (no issues), unit aliases, description matching (unique, ambiguous, none), each issue code above, numbers like `1,20,000.50` and `18%`, dates. Integration with a fake extractor that returns canned `QuoteData` or raises: upload creates one queued extraction and one enqueue; running twice does not duplicate or double-call the model; success stores raw and normalized apart; each Review Focus extraction case (scanned PDF with no text read by a fake `read`, xlsx, not a quotation, totals off, unmatched items, wrong RFQ reference) ends in `needs_review` or `unsupported` with its issue and writes nothing to the quote; apply copies values only on request, needs the current `edit_version`, and refuses after submit; transient errors retry then fail; supplier B cannot read supplier A's extraction; the supplier role sees no `raw`; a missing OpenAI key gives a readable `failed` message and never an exception to the supplier; stale `processing` rows are re-queued by the sweep.
- [ ] **Step 2: Run; expect FAIL.**
- [ ] **Step 3: Implement.** Prompt version string for quotes separate from invoices; the instructions treat document text as untrusted data. The classification step is the extractor's `document_type` plus the `not_a_quotation` issue. Ledger a ruling that LangGraph is not adopted: the flow is linear and the existing pipeline already supplies claim, retry and idempotency; a graph runtime would add a dependency for no branching.
- [ ] **Step 4: Run new tests and the whole suite; expect green.**
- [ ] **Step 5: Commit** `feat: quote file extraction with supplier confirmation`.

### Task 6: Web screens

**Files:**
- Create: `frontend/web/src/pages/PortalQuote.tsx`, `frontend/web/src/pages/RfqQuotes.tsx`, `frontend/web/src/Quote.test.tsx`
- Modify: `frontend/web/src/pages/Portal.tsx` (open an RFQ shows quote, clarifications, decline), `frontend/web/src/pages/Rfqs.tsx` (quotes, clarifications to answer, allow revision), `frontend/web/src/services/api.ts`

**Interfaces:** consumes the routes above. Quote screen: header fields and a line table prefilled from the RFQ lines (description, quoted quantity, unit, price, discount, tax, delivery days, no-bid), live totals from the same rounding rules, Save draft, Submit (confirm text states it cannot be edited afterwards), version history read-only, "Revise" when allowed, a clear closed/not-accepting state, attachment upload with an extraction panel that polls, shows extracted values beside the current draft with each issue in words, and an explicit "Use these values" button.

- [ ] **Step 1: Write failing tests first** (fake API pattern from `Rfq.test.tsx`): supplier saves a draft and submits; submit error shown; a submitted version has no edit controls and Revise appears only when allowed; stale save shows the conflict message; upload shows extraction progress, then issues, and apply fills the form only after the click; closed RFQ shows no edit actions; clarification asked and shown; buyer sees "sealed" before close and the quotes after; buyer allows revision with a reason; buyer answers a clarification and chooses sharing.
- [ ] **Step 2: Run; expect FAIL.** `docker compose run --rm --no-deps web npm test`.
- [ ] **Step 3: Implement.** Reuse existing form styling; totals use `Decimal`-safe string math (no float rounding differences from the server: round half up per line to 2 decimals, matching Task 2).
- [ ] **Step 4: Run web tests and `npm run build`; expect green.**
- [ ] **Step 5: Commit** `feat: sprint 4 screens`.

### Task 7: Documentation and live check

**Files:**
- Create: `docs/quote-states.md`
- Modify: `README.md`

- [ ] **Step 1: Write the docs:** version and freeze rules, who sees what and when (sealed until close), revision grants, clarifications, extraction states and issue codes, what leaves the machine (quote text goes to OpenAI with storage off, same warning as invoices), the privilege list of the supplier role.
- [ ] **Step 2: Live check with throwaway accounts** (never the user's account or the organization "test"): rebuild the stack (`docker compose up -d --build`; migrations 0015 to 0017; confirm the user's account and "test" organization still exist); publish an RFQ to two suppliers; supplier A saves and submits a quote, then cannot edit it; supplier B cannot read or download A's quote or file; the buyer sees it sealed, closes the RFQ, then sees both; allow A a revision and submit version 2 while version 1 stays; supplier A uploads one small generated sample quotation PDF so the worker makes **one real OpenAI call** (a few cents, the user's own key, storage off), the issues display, apply and submit; a clarification asked, answered and shared; a Chrome walkthrough of the supplier quote screen and the buyer view. Remove throwaway rows by name afterwards (Smoke tenant, users, supplier users, quotes, extractions, stored files), clear Mailpit and any `throttle:*` keys.
- [ ] **Step 3: Run both suites and the build; expect green.**
- [ ] **Step 4: Commit** `docs: sprint 4`.

---

## Deferred

Supplier-side quote withdrawal; buyer notification when a question arrives (the buyer sees a count); buyer-initiated announcements to all suppliers; extraction of Excel files; multi-currency (INR only); supplier self-registration and bank details; a supplier belonging to several buyers (one login per email); WhatsApp and a real email provider. Sprint 5: comparison, landed cost, evaluation, award. Scheduled from earlier sprints (Sprint 12): session purge (internal and supplier), app role writing tenants and users, internal sign-in rate limits, test packages in the runtime image, token-guess limit on `/portal/accept`, supplier-role password rotation procedure. Sprint 3 minors: concurrent publish test, accept response names, viewed event, email loss on API restart, web upload of RFQ attachments (picked up if time allows in Task 6, otherwise stays).
