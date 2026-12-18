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
| Mail catcher   | http://localhost:8030   |

All ports are bound to this machine only. `.env.example` holds development
passwords; change them, and set `COOKIE_SECURE=true`, anywhere else.

## People, roles and settings

Email goes to Mailpit in development: nothing leaves this machine. Open
http://localhost:8030 to read password-reset and invitation messages. Links work once;
reset links last 1 hour and invitations 7 days.

Every address is under `/api/v1`. A person can hold several roles in an organization, and
the server checks permissions such as `documents.upload`, not role names. The roles and
their permissions are in `backend/app/core/permissions.py`. The owner can grant ownership;
an organization always keeps at least one owner. Changes to roles and settings are written
to the audit log with before and after values.

Settings hold GSTIN, address, time zone and the financial year start. `next_number()` in
`backend/app/services/settings.py` hands out numbers such as `PR-2026-27-0001`, one counter
per organization, series and financial year, with no gaps.

## Suppliers, items and requisitions

A requester raises a requisition (lines, attachments), submits it, and the department
head approves, rejects or returns it with a reason. Approved requisitions are ready for an
RFQ (next sprint). States and rules are in `docs/requisition-states.md`.

- Reference data: units, item categories, items, cost centres, departments (with a head and
  members) and suppliers (status lifecycle, contacts, categories).
- Attachments: PDF, PNG, JPEG and `.xlsx` (never macro workbooks), up to 10 MB and 10 per
  requisition. They are stored privately and opened through short-lived links; they are not read.
- Approvals use a general policy / instance / task model with one configured policy
  (department head). Multi-step policies come later without new tables.
- Every table with a `tenant_id` must have forced row-level security; a test enforces it.
- Branches are named by sprint (`sprint2`, `sprint3`, ...), one pull request each.

## Invoice processing

Upload PDF, PNG or JPEG files (up to 10 MB and 20 pages each, 20 at a time). The
`worker` service reads the PDF's own text, uses Tesseract (English) for pages
without it, and asks OpenAI for the fields.

Put your key in `.env` (never in `.env.example`, which git tracks) and restart:

    OPENAI_API_KEY=your-key
    OPENAI_MODEL=gpt-6-luna

    docker compose up -d worker

Without a key, documents are read and then wait; use "Process again" afterwards.

**What leaves your machine:** the text of each uploaded document is sent to
OpenAI with response storage turned off. Files and page images are not sent.
Get permission before processing a customer's documents, check OpenAI's data
terms, and set a spending limit on the account. Your own uploads have no
limit; supplier invoices are read automatically up to 20 a day per supplier (see
[docs/invoices.md](docs/invoices.md)).

Suppliers can also send invoices from the portal, against an order. A person checks
each one beside the original before it is confirmed: see [docs/invoices.md](docs/invoices.md).

## RFQs and the supplier portal

Purchase users turn approved requisitions into RFQs, invite suppliers by email
(Mailpit shows them at http://localhost:8030 in development) and suppliers answer
in a separate portal at `/portal`. States, permissions and the one-off database
role setup for existing volumes are in `docs/rfq-states.md`. `.env` needs
`DB_SUPPLIER_PASSWORD` (see `.env.example`).

## Supplier quotes

Suppliers enter a quote in the portal, or attach their own quotation and check
what the AI read from it, then submit it as a frozen, timestamped version. The
buyer sees only a count until the RFQ closes, then every supplier's latest
version with its history. Versions, revision grants, clarifications and the
reading of quote files are described in `docs/quote-states.md`.

**What leaves your machine:** the text of a supplier's quote file is sent to
OpenAI with response storage off, as with invoices. The worker needs
`OPENAI_API_KEY`; without it suppliers are told to enter the quote by hand.

## Comparing quotes and awarding

After an RFQ closes, the RFQ screen compares the quotes side by side with their landed cost. Start an evaluation to freeze them, score them,
recommend a supplier per line, and have a second person approve it in **Approvals**. Criteria, weights and the approval limit are under
**Settings**. States, formulas and permissions: [docs/award-states.md](docs/award-states.md).

**What leaves your machine:** if you ask for AI notes, the comparison (competing prices and terms, under S1, S2) is sent to OpenAI with
response storage off.

## Purchase orders

An approved award makes one order per supplier. Edit it if you must (a change needs a second person), then send it: the supplier gets a PDF
in the portal and accepts, rejects or asks for a change. Every sent version is kept. States, permissions and the PDF's limits:
[docs/po-states.md](docs/po-states.md).

## Receiving and quality

The supplier announces a dispatch, the warehouse records goods receipts against the order, and quality accepts or rejects them. Posted
records are reversed, never edited. States, permissions, the override and the alerts: [docs/receiving.md](docs/receiving.md).

## Matching invoices

A confirmed invoice is matched against its order, receipts and inspections. Differences wait in a queue until the cause is fixed, the invoice is rejected
or a manager accepts them with a reason: [docs/matching.md](docs/matching.md). If you ask for an AI explanation, the compared figures and line
descriptions are sent to OpenAI with response storage off.

## Test

    docker compose run --rm test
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
- The supplier portal connects as `docuflow_supplier`, which can read only the
  columns and rows of RFQs addressed to its own supplier.
- Every new tenant-owned table needs `tenant_id`, forced row-level security,
  grants, and a cross-tenant test.

## Not built yet

Export, automation, MCP,
billing and malware scanning of uploads. A matched invoice does not yet lead to approval or payment. Returns, debit notes and a stock ledger are not built (see the
Source-to-Pay plan). Only supplier sign-in is rate limited;
internal sign-in and the rest of the API are not, so do not expose this to the internet.

Object storage is VersityGW. The plan suggested MinIO, whose images are no
longer published; any S3-compatible service works.
