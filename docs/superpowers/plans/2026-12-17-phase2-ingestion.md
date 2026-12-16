# DocuFlow Phase 2 (Document Processing) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Upload invoice PDFs or images; a background worker reads their text and has OpenAI return structured fields.

**Architecture:** The API validates and stores files, records a job, and enqueues `(tenant_id, job_id)` after commit. A Celery worker sets that tenant context, claims the job atomically, extracts text (pypdfium2, Tesseract fallback), calls an `Extractor`, and writes all results in one transaction.

**Tech Stack:** Phase 1 stack plus Celery, python-multipart, pypdfium2, Pillow, pytesseract, openai, reportlab (tests).

**Spec:** `DocuFlow_AI_90_Day_Business_and_Technical_Plan.md` (sections 2.1, 2.2, 4, 9 Sprint 2)

## Global Constraints

- Every new table has `tenant_id`, forced RLS, grants, composite `(tenant_id, parent_id)` foreign keys and a cross-tenant test.
- Limits: 10 MB and 20 pages per file, 20 files per upload. Types: PDF, PNG, JPEG, decided from content.
- Upload and retry: `owner`, `admin`, `accountant`. `approver` reads only.
- Only extracted text goes to OpenAI, with `store=False` and no tools. Default `OPENAI_MODEL=gpt-6-luna`. `OPENAI_API_KEY` reaches the worker only; never read, print or commit `.env`.
- Money is `Decimal` in code and `numeric` in the database. OCR language: English.
- User-visible errors are fixed strings; never exception text from a library or provider.
- Tests never call OpenAI. Test command: `docker compose run --rm test`.

## Review Focus

- NUL characters in PDF text: stored without them (Task 7).
- HTML renamed to `.pdf`: rejected (Task 3).
- Model returns `NaN`, `1e30` or `31/02/2026`: field left empty, raw output kept (Task 6).
- Same job delivered twice, or a worker dies mid-job: one invoice, job finishes (Tasks 7, 8).
- A scanned page with a huge page size: render is capped, worker survives (Task 5).

---

### Task 1: Dependencies and secret containment

**Files:** Modify `backend/requirements.txt`, `infrastructure/docker/api.Dockerfile`, `docker-compose.yml`, `backend/app/core/config.py`, `.env.example`. Test `tests/integration/test_compose.py`.

**Interfaces:** `settings.openai_api_key: str = ""`, `settings.openai_model: str = "gpt-6-luna"`; image has `tesseract`.

- [ ] Failing tests: `test_long_running_services_cannot_read_env_file` (no `api`, `worker` or `migrate` volume mounts the repository root; `test` masks `/srv/.env`); `test_tesseract_is_installed` (`pytesseract.get_tesseract_version()` major >= 5).
- [ ] Run, expect FAIL; implement (`api` mounts only `./backend`; `migrate` also `./database` and `alembic.ini`); rebuild; run, expect PASS.
- [ ] Commit `chore: processing dependencies; keep .env out of containers`.

### Task 2: Schema

**Files:** Create `database/migrations/versions/0002_documents.py`. Modify `backend/app/models/tables.py`, `tests/conftest.py`. Test `tests/integration/test_documents_schema.py`.

**Interfaces:** Models `Document(id, tenant_id, uploaded_by, filename, content_type, extension, size_bytes, storage_key, status, page_count, error, created_at)`, `DocumentPage(tenant_id, document_id, page_number, source, text)`, `ProcessingJob(id, tenant_id, document_id, status, attempts, error, locked_until, created_at, updated_at)`, `Extraction(id, tenant_id, document_id, job_id, provider, model, prompt_version, duration_ms, input_tokens, output_tokens, raw, created_at)`, `Invoice`, `InvoiceItem`. Document status: `queued, processing, completed, failed, waiting`. Job status: `queued, running, retrying, succeeded, failed, waiting`. SQL function `stale_jobs() -> (tenant_id, job_id)`, SECURITY DEFINER, the only cross-tenant read.

- [ ] Failing tests: other tenant's rows invisible in all six tables; FK cannot point at another tenant's document; second invoice for a document raises; second active job for a document raises; `stale_jobs()` returns old queued and expired running jobs of both tenants and nothing fresh; upgrade from clean database.
- [ ] Run FAIL, implement, run PASS. Commit `feat: document and invoice schema`.

### Task 3: Upload

**Files:** Create `backend/app/services/files.py`, `backend/app/services/documents.py`, `backend/app/api/documents.py`, `backend/app/middleware/body_limit.py`, `backend/app/core/queue.py`. Modify `main.py`. Test `tests/integration/test_upload.py`.

**Interfaces:** `sniff(filename: str, data: bytes) -> tuple[str, str]` (extension, content type) or raises `Rejected(reason)`; `enqueue(tenant_id, job_id, countdown: int = 0) -> None` (never raises); `POST /api/documents` multipart `files` returning 201 `{documents: [{id, filename, status}], rejected: [{filename, reason}]}`, 422 with the same shape when nothing is accepted, 413 for an oversized request.

- [ ] Failing tests: PDF, PNG, JPEG accepted, stored under the tenant prefix, job queued and enqueued once; HTML named `.pdf`, `.exe`, empty file and extension mismatch rejected; 10 MB + 1 rejected; 21 files 422; oversized `Content-Length` 413 and oversized streamed body 413; approver 403; signed out 401; control characters stripped from filenames; enqueue failure still returns 201.
- [ ] Run FAIL, implement, run PASS. Commit `feat: document upload`.

### Task 4: Read, download and retry

**Files:** Modify `backend/app/api/documents.py`, `services/documents.py`. Test `tests/integration/test_documents_api.py`.

**Interfaces:** `GET /api/documents` (newest 100), `GET /api/documents/{id}` `{document, jobs, invoice|null}`, `GET /api/documents/{id}/file` `{url}`, `POST /api/documents/{id}/retry` 202.

- [ ] Failing tests: list and detail show only own tenant; other tenant's id gives 404 on detail, file and retry; retry allowed from `failed` or `waiting` and creates a second job; retry of `queued` or `completed` 409; approver retry 403.
- [ ] Run FAIL, implement, run PASS. Commit `feat: document list, detail, download and retry`.

### Task 5: Text extraction

**Files:** Create `backend/app/processing/text.py`, `errors.py`. Test `tests/integration/test_text.py`, `tests/samples.py`.

**Interfaces:** `PermanentError(message)`, `TransientError(message)`, `NotConfigured(message)`; `clean_text(str) -> str`; `read_pages(data: bytes, extension: str) -> list[Page(number, source, text)]`.

- [ ] Failing tests: text PDF read as `embedded`; image-only PDF and PNG read by `ocr` and contain the invoice number; encrypted PDF, corrupt PDF, 21 pages and blank page raise `PermanentError`; giant page size renders within 20 million pixels; `clean_text` removes NUL.
- [ ] Run FAIL, implement, run PASS. Commit `feat: text extraction with OCR fallback`.

### Task 6: Invoice extraction

**Files:** Create `backend/app/processing/schema.py`, `extractor.py`. Test `tests/integration/test_extractor.py`.

**Interfaces:** `InvoiceData` (spec 2.2 header fields and `items: list[ItemData]`, all `str | None`, all required); `to_decimal(str|None) -> Decimal|None`; `to_date(str|None) -> date|None` (ISO only); `Result(data, raw: dict, model, input_tokens, output_tokens)`; `OpenAIExtractor(api_key, model, client=None).extract(text) -> Result`; `PROMPT_VERSION`.

- [ ] Failing tests with a stand-in client: request has `store=False`, the schema and no tools; no key raises `NotConfigured` without building a request; rate limit, timeout and 5xx raise `TransientError`; bad key, unknown model and no credit raise `NotConfigured`; refusal and incomplete raise `PermanentError`; error messages contain no provider text; `to_decimal` rejects `NaN`, `Infinity`, `1e30` and accepts `1,23,456.50`; `to_date` rejects `31/02/2026`.
- [ ] Run FAIL, implement (check `responses.parse` and `usage` names against the installed SDK), run PASS. Commit `feat: OpenAI invoice extraction`.

### Task 7: Processing pipeline

**Files:** Create `backend/app/processing/pipeline.py`. Test `tests/integration/test_pipeline.py`.

**Interfaces:** `process_job(tenant_id, job_id, *, storage, extractor, enqueue, read=read_pages) -> str` (final job status or `"skipped"`). `MAX_ATTEMPTS = 3`, lock 15 minutes, retry delay `30 * 2**attempts`.

- [ ] Failing tests: success stores pages, extraction metadata, invoice and items; second delivery is `skipped` and leaves one invoice; wrong tenant is `skipped`; transient error gives `retrying` and re-enqueues, third failure gives `failed`; permanent error gives `failed` at once; no key gives `waiting` with page text kept; unexpected exception gives `failed` with a generic message; NUL in text and model output is stored without it; a result from a superseded attempt is discarded.
- [ ] Run FAIL, implement (no database transaction held during OCR or the model call), run PASS. Commit `feat: idempotent processing pipeline`.

### Task 8: Worker

**Files:** Create `backend/app/worker.py`. Modify `core/queue.py`, `docker-compose.yml`. Test `tests/integration/test_worker.py`.

**Interfaces:** `celery_app`, tasks `process_document(tenant_id: str, job_id: str)` and `sweep_stale_jobs()` every 5 minutes; service `worker`.

- [ ] Failing tests: `acks_late`, prefetch 1, time limit below lock; sweep enqueues exactly the stale jobs; a job stuck with 3 attempts is failed, not run again; `worker` has no owner credentials and `api` has no `OPENAI` variables.
- [ ] Run FAIL, implement, run PASS. Start the stack; a real worker takes an upload to `waiting` or `completed`. Commit `feat: background worker`.

### Task 9: Screens

**Files:** Create `frontend/web/src/pages/Documents.tsx`. Modify `Dashboard.tsx`, `services/api.ts`, `styles.css`. Test `Documents.test.tsx`.

- [ ] Failing tests: upload posts the chosen files and lists them; rejected files show their reason; status refreshes while queued; detail shows history, fields, line items and an original-file link; retry appears only for `failed` and `waiting`; approver sees no upload control.
- [ ] Run FAIL, implement, run tests and `npm run build`. Commit `feat: document screens`.

### Task 10: Documentation and real run

- [ ] Update README (worker, OpenAI settings, what leaves the machine, limits).
- [ ] With the running stack, upload a synthetic invoice (no real data) as a text PDF and as a scanned image. Expected: both `completed` with the right invoice number and total, or a clear `waiting` reason.
- [ ] Run both suites. Commit `docs: document processing`.

## Deferred

Normalization, GSTIN, tax and total checks, duplicate detection, review, LangGraph (Phase 3); search and filters (Phase 4); usage limits and malware scanning (Phase 6). Worker code lives in `backend/app` rather than the spec's top-level `workers/` and `ai-engine/` so it shares one package.
