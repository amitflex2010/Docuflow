# DocuFlow AI --- 90-Day SaaS Business & Technical Execution Plan

**Product:** DocuFlow AI\
**Business model:** Subscription-based SaaS\
**Initial market:** Indian SMEs, manufacturers, distributors,
wholesalers and accounting firms\
**Initial investment:** ₹10,000--₹25,000\
**Available development time:** 10--15 hours per week\
**Execution window:** 90 days\
**Architecture:** Multi-tenant modular monolith with asynchronous
document processing

------------------------------------------------------------------------

## 1. Executive Summary

DocuFlow AI is an AI-powered invoice and business-document processing
platform for SMEs. It converts incoming PDF and image-based invoices
into structured, validated data, routes exceptions for human review, and
makes the results available for search, reporting and export.

The initial product should solve one problem exceptionally well:

> Convert incoming PDF invoices into validated structured data with
> human review and Excel/CSV export.

The platform should not initially attempt to become a full accounting
system, GST filing product or autonomous finance agent.

### Core customer value

-   Reduce manual invoice data entry.
-   Identify missing or inconsistent invoice information.
-   Flag potential duplicate invoices.
-   Route exceptions for human review.
-   Produce structured Excel/CSV output.
-   Give accounts teams visibility into processing status and invoice
    trends.

### Initial customer segments

Prioritize manufacturers and distributors that process recurring
supplier invoices and have manual or spreadsheet-based accounts payable
workflows. Accounting firms serving multiple SMEs are a promising
secondary segment.

A useful initial customer profile is a business with approximately 5--50
employees, 100--1,000 incoming invoices per month, multiple suppliers
and one or two people handling accounts payable. Treat these as
discovery assumptions to validate, not as fixed market facts.

------------------------------------------------------------------------

## 2. Product Scope

### 2.1 Document management

Initial capabilities:

-   Upload PDF invoices and scanned invoice images.
-   Bulk document upload.
-   Store original files securely.
-   Track processing status and history.
-   Preview documents.
-   Search and filter documents.
-   Associate documents with suppliers and invoices.

Future ingestion channels may include email attachments, WhatsApp and
supplier portals.

### 2.2 Invoice extraction

Extract invoice-header fields:

-   Invoice number, invoice date and due date.
-   Purchase order number.
-   Supplier name, GSTIN, address and state.
-   Buyer name, GSTIN, address and state.
-   Currency, taxable amount, discounts and round-off.
-   CGST, SGST, IGST and cess.
-   Invoice total.

Extract line-item fields:

-   Description.
-   HSN/SAC.
-   Quantity and unit.
-   Unit price.
-   Discount.
-   Tax rate.
-   Line total.

### 2.3 Validation

Use deterministic application code for financial and business
validations. The LLM should extract and normalize information; it should
not be the authority for arithmetic or approval decisions.

Initial checks:

-   Missing invoice number or date.
-   Missing or malformed GSTIN.
-   Taxable value and tax calculation consistency.
-   Line-item sum versus invoice subtotal.
-   Invoice total versus calculated total.
-   Future invoice date.
-   Missing PO number where required.
-   Potential duplicate based on supplier, invoice number, date and
    amount.

A syntactically valid GSTIN does not prove that a registration is active
or belongs to the supplier. External GST verification should be a
separate, authorized integration.

### 2.4 Human review and approvals

The system should allow accounts users to:

-   View the original document beside extracted fields.
-   Correct extracted values.
-   See validation warnings and confidence indicators.
-   Save corrections with an audit trail.
-   Submit invoices for approval.
-   Record approval, rejection and comments.

High extraction confidence must never automatically authorize payment or
financial approval.

### 2.5 Reporting

Initial reports:

-   Documents received and processed.
-   Failed processing jobs.
-   Invoices awaiting review or approval.
-   Potential duplicates.
-   Supplier-wise expenditure.
-   Monthly invoice totals.
-   Tax breakdown.
-   Processing time and correction rate.

------------------------------------------------------------------------

## 3. High-Level Architecture

Use a modular monolith initially. Keep clear module boundaries, but
avoid the operational overhead of microservices while the product and
customer demand are being validated.

``` text
                         Customer
                            |
                            v
                  React + TypeScript UI
                            |
                            v
                      FastAPI API
                      /          \
                     v            v
                PostgreSQL    Object Storage
                     |
                     v
              Processing Job
                     |
                     v
                 Redis Queue
                     |
                     v
              Document Worker
                /         \
               v           v
              OCR       LangGraph
               \           /
                v         v
             Validation Engine
                     |
                     v
             Structured Invoice
                     |
                     v
                 PostgreSQL
                     |
            +--------+---------+
            |                  |
            v                  v
           n8n             MCP Server
            |                  |
            v                  v
   Email/approval/report   Authorized tools
   and external workflow   for assistant use
```

### Component responsibilities

  -----------------------------------------------------------------------
  Component               Technology              Responsibility
  ----------------------- ----------------------- -----------------------
  Frontend                React + TypeScript      Customer portal and
                                                  review UI

  Backend                 Python + FastAPI        APIs, authorization and
                                                  business rules

  Database                PostgreSQL              Tenant, user, invoice
                                                  and audit data

  File storage            Private S3-compatible   Original documents and
                          storage                 generated exports

  Queue                   Redis + Celery          Asynchronous processing

  OCR                     Tesseract initially     Text extraction from
                                                  scans

  AI orchestration        LangGraph               Classification and
                                                  structured extraction
                                                  flow

  LLM                     OpenAI or Gemini        Structured information
                                                  extraction

  Automation              n8n                     Email ingestion,
                                                  notifications and
                                                  scheduled reports

  Agent interface         Python MCP server       Controlled access to
                                                  approved application
                                                  tools

  Deployment              Docker Compose          Initial deployment and
                                                  local development
  -----------------------------------------------------------------------

### Architectural boundaries

-   FastAPI owns business operations and authorization.
-   PostgreSQL is the source of truth.
-   LangGraph owns AI extraction orchestration.
-   n8n owns external workflow automation, not core business state.
-   MCP exposes narrowly scoped tools; it does not bypass application
    authorization.
-   Background workers handle long-running OCR and AI jobs.
-   The frontend never receives direct database or object-storage
    credentials.

------------------------------------------------------------------------

## 4. Multi-Tenant Design

Every tenant-owned record must be scoped to an organization. Tenant
identity must be derived from authenticated server-side context, not
trusted from a request body or frontend-supplied identifier.

### Core entities

  Table                 Purpose
  --------------------- ------------------------------------------
  tenants               Customer organizations
  users                 User identities
  tenant_users          Membership and tenant-specific roles
  plans                 Subscription plan definitions
  subscriptions         Tenant subscription state
  suppliers             Supplier master records
  documents             Uploaded file metadata and status
  document_pages        Page-level processing metadata
  invoices              Extracted invoice header
  invoice_items         Extracted line items
  invoice_taxes         Tax components
  validation_results    Validation errors and warnings
  processing_jobs       Job state, retries and error details
  approval_requests     Approval state and assigned approver
  approval_history      Approval actions and comments
  workflow_executions   External automation execution references
  usage_records         Document/page consumption
  audit_logs            Security-sensitive and business activity

### Tenant isolation requirements

-   Include `tenant_id` on tenant-owned records.
-   Use PostgreSQL Row Level Security where appropriate.
-   Apply tenant scope in repository/service methods.
-   Use private object storage and tenant-scoped paths.
-   Use short-lived signed URLs for document access.
-   Test cross-tenant access attempts.
-   Record important reads and writes where auditability is required.
-   Make processing idempotent so retries do not create duplicate
    invoices or usage charges.

Example object-storage layout:

``` text
documents/
  <tenant-uuid>/
    <year>/
      <month>/
        <document-uuid>.pdf
```

------------------------------------------------------------------------

## 5. LangGraph Invoice Processing Design

Do not use one large prompt to perform the entire lifecycle. Build a
graph with observable, testable steps.

``` text
START
  |
  v
Document Classification
  |
  v
OCR / Text Extraction
  |
  v
Structured Field Extraction
  |
  v
Line Item Extraction
  |
  v
Normalization
  |
  v
Schema Validation
  |
  v
Business Validation
  |
  v
Confidence Evaluation
  |
  +---- Needs Review? ---- Yes ---> Human Review
  |                                |
  +------------- No <--------------+
  |
  v
Duplicate Detection
  |
  v
Persist Invoice
  |
  v
END
```

### Suggested graph nodes

  -----------------------------------------------------------------------
  Node                                Responsibility
  ----------------------------------- -----------------------------------
  `classify_document`                 Identify invoice, credit note or
                                      unsupported document

  `extract_text`                      Obtain OCR or embedded PDF text

  `identify_fields`                   Extract header and supplier/buyer
                                      information

  `extract_line_items`                Extract item-level details

  `normalize_data`                    Normalize dates, amounts, units and
                                      identifiers

  `schema_validate`                   Validate output against a typed
                                      schema

  `business_validate`                 Run deterministic financial and
                                      business rules

  `confidence_check`                  Evaluate field-level extraction
                                      reliability

  `duplicate_check`                   Find potential duplicate invoices

  `human_review`                      Pause for a user correction or
                                      review

  `persist_invoice`                   Save validated data and processing
                                      metadata
  -----------------------------------------------------------------------

### Confidence approach

Do not rely solely on confidence values generated by the LLM. Derive
confidence from measurable signals such as:

-   OCR quality and text availability.
-   Field presence.
-   Format validation.
-   Cross-field consistency.
-   Agreement between extraction methods, if used.

Use configurable thresholds and calibrate them against a representative
set of real invoices. Treat confidence as a review-routing signal, not
as proof that an invoice is correct.

------------------------------------------------------------------------

## 6. n8n Workflow Design

n8n should orchestrate integrations and notifications. Core business
rules and state transitions remain in FastAPI.

### WF-01 --- Upload processing notification

1.  Receive a processing-completed event or webhook.
2.  Validate the event signature.
3.  Retrieve document and tenant metadata through an authenticated API.
4.  Determine success, partial success or failure.
5.  Notify the tenant's configured users.
6.  Record the workflow execution reference.

### WF-02 --- Email invoice ingestion

1.  Monitor a tenant-authorized mailbox or controlled shared mailbox.
2.  Inspect message attachments.
3.  Filter supported PDF and image formats.
4.  Enforce file-size and file-type limits.
5.  Resolve the tenant using a verified mailbox mapping.
6.  Send the attachment to the FastAPI upload endpoint.
7.  Start asynchronous processing.
8.  Record the source message and ingestion result.

Do not infer a tenant from an untrusted sender display name. Use
explicit mailbox configuration and authorization.

### WF-03 --- Approval notification

1.  Receive an invoice-ready-for-approval event.
2.  Fetch approval rules from FastAPI.
3.  Resolve the assigned approver.
4.  Send an email or in-app notification.
5.  Link to an authenticated approval page.
6.  Submit the user's decision to FastAPI.
7.  Notify relevant users of the result.

Approval actions must be authenticated and authorized by FastAPI. Do not
treat an arbitrary webhook request as approval.

### WF-04 --- Duplicate invoice alert

1.  Receive a potential-duplicate event.
2.  Fetch the candidate and matching invoice.
3.  Compare supplier, invoice number, date and amount.
4.  Create or update an alert.
5.  Notify the accounts team.
6.  Preserve the alert and resolution history.

### WF-05 --- Daily MIS report

1.  Run on a tenant-configured schedule.
2.  Fetch tenant-scoped statistics through FastAPI.
3.  Calculate agreed KPIs.
4.  Generate CSV, Excel or PDF output.
5.  Store the report securely.
6.  Email a short summary and authenticated report link.
7.  Record delivery status.

### WF-06 --- Subscription and usage monitoring

1.  Run on a daily schedule.
2.  Fetch subscription and usage information.
3.  Calculate document/page consumption.
4.  Compare usage with plan limits.
5.  Notify customers approaching their limit.
6.  Apply the documented overage or restriction policy.
7.  Record usage and notification events.

### n8n licensing gate

Before commercial launch, review the current n8n license and obtain
clarification for the intended deployment and distribution model. Keep
the n8n editor private and do not expose customer-configurable n8n
workflows as part of the SaaS unless the licensing model explicitly
permits it. If the planned commercial use is not covered, replace this
component with application-managed jobs or a suitably licensed workflow
product.

------------------------------------------------------------------------

## 7. MCP Server Design

Build a Python MCP server to expose controlled business capabilities to
an AI assistant or authorized internal agent.

### Initial tools

  Tool                      Purpose                          Initial access
  ------------------------- -------------------------------- -------------------
  `get_invoice`             Fetch invoice details            Read
  `search_invoices`         Search tenant invoices           Read
  `get_supplier`            Fetch supplier details           Read
  `validate_invoice`        Run validation rules             Controlled action
  `get_pending_approvals`   List pending approvals           Read
  `get_invoice_summary`     Summarize invoice information    Read
  `get_supplier_spend`      Calculate supplier expenditure   Read
  `generate_mis_report`     Request a report                 Controlled action

### Security requirements

-   Derive tenant identity from authenticated context.
-   Enforce role and tenant authorization on every tool call.
-   Do not expose raw SQL or unrestricted database access.
-   Use read-only tools by default.
-   Require explicit confirmation and authorization for state-changing
    actions.
-   Log tool invocations and outcomes.
-   Apply rate limits and input validation.

MCP is an interface to authorized capabilities, not an alternative to
API authentication or authorization.

------------------------------------------------------------------------

## 8. Frontend Application Scope

Build the following screens in React and TypeScript:

1.  **Authentication:** login, registration, password recovery and
    invitations.
2.  **Dashboard:** document counts, processing status, review queue and
    invoice totals.
3.  **Document management:** upload, bulk upload, search, filters and
    processing history.
4.  **Invoice review:** original PDF preview beside extracted fields,
    line items, warnings and correction controls.
5.  **Invoice management:** invoice listing, details, duplicate
    indicators, approval status and export.
6.  **Supplier management:** supplier master, GSTIN, address and invoice
    history.
7.  **Reports:** monthly totals, supplier spend, tax breakdown and
    processing metrics.
8.  **Organization settings:** organization details, users, roles,
    subscription, usage and integrations.

The invoice-review screen is a key product differentiator. Keep the
original document visible while users review and correct extracted
information.

------------------------------------------------------------------------

# 9. Six-Sprint Execution Plan

The schedule below spans 90 days. It assumes approximately 10--15 hours
per week, or roughly 130--190 hours total. Prioritize the sprint exit
criteria over adding optional features.

## Sprint 1 --- Foundation and Product Architecture

**Duration:** Days 1--14\
**Objective:** Establish the SaaS foundation and validate the initial
customer problem.

### Technical scope

-   Create the Git repository and project conventions.
-   Set up React + TypeScript frontend.
-   Set up FastAPI backend.
-   Configure PostgreSQL.
-   Configure Redis.
-   Create Docker Compose for local development.
-   Define environment-variable and secrets conventions.
-   Design initial database schema and migrations.
-   Implement authentication and organization registration.
-   Implement tenant membership and basic roles.
-   Add tenant-scoped API dependencies.
-   Configure private document-storage abstraction.
-   Create a basic authenticated dashboard shell.
-   Add structured application logging and health endpoints.

### Business scope

-   Identify at least 15 potential SME prospects.
-   Interview at least five business owners or accounts personnel.
-   Understand how invoices are currently received, entered and checked.
-   Request representative invoice samples with permission.
-   Record document formats, monthly volumes, manual steps and current
    pain points.
-   Validate whether Excel export and duplicate detection are valuable
    to prospects.

### Deliverables

-   Running local application.
-   Login and organization registration.
-   Tenant membership model.
-   Initial schema and migrations.
-   Docker Compose environment.
-   Customer discovery notes and sample-document set.

### Acceptance criteria

-   A user can register and create an organization.
-   An authenticated user can access only their authorized tenant
    context.
-   Tenant-scoped API tests pass.
-   Database migrations run from a clean database.
-   All required services start using the documented development
    command.

### Out of scope

-   Full invoice extraction.
-   Subscription billing.
-   Microservices.
-   Customer-facing AI assistant.

------------------------------------------------------------------------

## Sprint 2 --- Document Processing Engine

**Duration:** Days 15--28\
**Objective:** Accept invoice documents and convert them into text and
structured extraction output.

### Technical scope

-   Implement secure PDF upload.
-   Implement image upload for supported formats.
-   Validate MIME type, extension and file size.
-   Store original files in private object storage.
-   Create document metadata and processing-job records.
-   Extract embedded PDF text where available.
-   Integrate Tesseract for scanned documents.
-   Add page-level processing metadata.
-   Implement asynchronous processing with Redis and Celery.
-   Implement retry and failure states.
-   Define a typed invoice JSON schema.
-   Integrate an LLM for structured invoice extraction.
-   Store raw extraction output separately from normalized invoice data.
-   Record model/provider, prompt version and processing duration.

### Deliverables

-   Document upload interface.
-   Secure file-storage integration.
-   OCR pipeline.
-   Background processing worker.
-   Structured invoice extraction output.
-   Processing status and history.

### Acceptance criteria

-   A user can upload a supported invoice PDF or image.
-   The original file is stored privately and associated with the
    correct tenant.
-   Embedded text or OCR text is produced.
-   The extraction output conforms to the agreed schema or returns a
    clear validation failure.
-   Processing continues asynchronously without blocking the upload
    request.
-   Failed jobs can be retried safely.
-   Repeated job delivery does not create duplicate invoice records.

### Out of scope

-   Complex approval workflows.
-   Advanced analytics.
-   Autonomous agents.
-   Accounting-system integrations.

------------------------------------------------------------------------

## Sprint 3 --- LangGraph and Validation Engine

**Duration:** Days 29--42\
**Objective:** Make extraction reliable, explainable and reviewable.

### Technical scope

-   Create the LangGraph processing workflow.
-   Implement document classification.
-   Implement header-field extraction.
-   Implement line-item extraction.
-   Implement date, currency and numeric normalization.
-   Implement schema validation.
-   Implement deterministic GSTIN-format checks.
-   Implement tax and arithmetic validation.
-   Implement invoice-total reconciliation.
-   Implement missing-field and future-date warnings.
-   Implement potential duplicate detection.
-   Create field-level confidence signals.
-   Add human-review state and persistence.
-   Preserve raw extraction, normalized values and user corrections.
-   Create a representative evaluation dataset from permitted sample
    invoices.
-   Measure field-level accuracy and correction rates.

### Deliverables

-   LangGraph invoice-processing graph.
-   Deterministic validation module.
-   Duplicate-detection logic.
-   Human-review state.
-   Extraction evaluation report.

### Acceptance criteria

-   The graph executes each required processing stage and records
    outcomes.
-   Invalid or incomplete extraction is not silently accepted.
-   Financial calculations are checked by deterministic code.
-   Potential duplicates are flagged for review rather than
    automatically discarded.
-   Users can correct extracted values without losing the original
    extraction.
-   Evaluation results are measured on a representative test set.
-   The system can route low-quality or inconsistent results to human
    review.

### Out of scope

-   Automatic invoice payment.
-   Automatic GST return filing.
-   Unverified claims of GST registration status.
-   Fully autonomous invoice approval.

------------------------------------------------------------------------

## Sprint 4 --- Frontend and Business Workflows

**Duration:** Days 43--56\
**Objective:** Deliver an end-to-end user experience for invoice
processing and correction.

### Technical scope

-   Build invoice dashboard and summary cards.
-   Build document listing and filters.
-   Build document detail and processing-history views.
-   Build PDF/image preview.
-   Build side-by-side invoice review layout.
-   Display extracted header and supplier/buyer details.
-   Display line items and tax breakdown.
-   Display validation warnings and confidence indicators.
-   Implement manual correction and save.
-   Implement invoice listing and search.
-   Implement supplier master basics.
-   Implement CSV/Excel export.
-   Create approval data model and basic status transitions.
-   Add audit history for user corrections.

### Deliverables

-   Usable invoice-management interface.
-   Side-by-side document review.
-   Manual correction.
-   Supplier management basics.
-   Excel/CSV export.
-   Initial approval data model.

### Acceptance criteria

-   A user can upload a document and monitor processing.
-   A user can open the original document and extracted data together.
-   A user can correct fields and save the corrected invoice.
-   Corrections are tenant-scoped and auditable.
-   A user can search invoices and export selected data.
-   The interface clearly distinguishes processing failure, review
    required, ready for approval and approved states.

### Out of scope

-   Complex multi-level approval configuration.
-   Full finance analytics.
-   Broad accounting integrations.

------------------------------------------------------------------------

## Sprint 5 --- n8n, MCP and Analytics

**Duration:** Days 57--70\
**Objective:** Introduce external automation and controlled
natural-language access.

### Technical scope

-   Deploy n8n in a private environment.
-   Review commercial licensing fit before committing to the production
    deployment model.
-   Implement WF-01 processing notifications.
-   Implement WF-02 email invoice ingestion.
-   Implement WF-03 approval notifications.
-   Implement WF-04 duplicate alerts.
-   Implement WF-05 daily MIS reports.
-   Implement WF-06 usage monitoring.
-   Secure webhook communication and validate event signatures.
-   Create the Python MCP server.
-   Implement invoice search tool.
-   Implement invoice detail tool.
-   Implement supplier expenditure tool.
-   Implement invoice summary tool.
-   Implement pending-approval query tool.
-   Add tenant and role authorization to every MCP tool.
-   Build basic supplier and monthly invoice analytics.

### Deliverables

-   Working n8n workflows.
-   Email ingestion capability.
-   Approval and duplicate notifications.
-   Scheduled MIS report.
-   MCP server with controlled tools.
-   Basic analytics dashboard.

### Acceptance criteria

-   Each workflow handles success and failure paths.
-   Workflow retries do not create duplicate documents or notifications
    unnecessarily.
-   Email ingestion maps documents to the correct tenant using verified
    configuration.
-   Approval actions are authenticated through FastAPI.
-   MCP tools cannot access another tenant's data.
-   MCP read tools return only authorized information.
-   Daily reports use tenant-scoped data and private report links.

### Out of scope

-   Customer-configurable n8n workflow editor.
-   Autonomous approval or payment.
-   Broad write access through MCP.
-   Complex multi-agent collaboration.

------------------------------------------------------------------------

## Sprint 6 --- SaaS Readiness and Customer Pilot

**Duration:** Days 71--90\
**Objective:** Deploy a controlled MVP, onboard pilot customers and
validate willingness to pay.

### Technical scope

-   Implement document/page usage tracking.
-   Implement plan definitions and subscription state.
-   Implement plan-based usage limits.
-   Integrate a payment provider if pilot customers are ready for
    self-service payment.
-   Add tenant-level audit logging.
-   Add API rate limits.
-   Harden file upload and document access.
-   Configure HTTPS and production secrets.
-   Configure automated database backups.
-   Test restore procedures.
-   Add worker and API monitoring.
-   Add error alerts and processing dashboards.
-   Test tenant isolation and role enforcement.
-   Test processing retries and idempotency.
-   Run representative invoice accuracy and performance tests.
-   Document deployment, backup and incident procedures.

### Business scope

-   Conduct product demonstrations with qualified prospects.
-   Onboard two pilot customers as an initial target.
-   Obtain permission to process representative customer invoices.
-   Measure extraction accuracy and manual correction rate.
-   Measure processing time and operational effort.
-   Collect feedback on the review screen and export format.
-   Test proposed pricing with prospects.
-   Attempt to convert pilots to paid subscriptions.

### Deliverables

-   Hosted MVP.
-   Customer onboarding guide.
-   Usage monitoring.
-   Backup and recovery procedure.
-   Pilot feedback report.
-   Initial paid customers if validation succeeds.

### Acceptance criteria

-   The production environment uses HTTPS and private document storage.
-   Tenant isolation tests pass.
-   Backup and restore have been tested.
-   Usage limits are enforced consistently.
-   Processing failures are visible and recoverable.
-   Pilot users can complete the invoice upload, review, correction and
    export journey.
-   The team has measured accuracy and correction rates on real,
    permitted documents.
-   Pricing and next-product priorities are informed by customer
    feedback.

### Out of scope

-   Large-scale enterprise deployment.
-   Guaranteed GST compliance.
-   Full accounting/ERP replacement.
-   Multi-region high availability.

------------------------------------------------------------------------

# 10. Suggested Repository Structure

``` text
docuflow-ai/
├── frontend/
│   └── web/
│       └── src/
│           ├── components/
│           ├── pages/
│           ├── features/
│           ├── hooks/
│           ├── services/
│           └── types/
├── backend/
│   └── app/
│       ├── api/
│       ├── core/
│       ├── models/
│       ├── schemas/
│       ├── services/
│       ├── repositories/
│       ├── middleware/
│       └── main.py
├── ai-engine/
│   ├── graphs/
│   ├── nodes/
│   ├── prompts/
│   ├── extraction/
│   ├── validation/
│   └── evaluators/
├── mcp-server/
│   ├── tools/
│   ├── resources/
│   └── server.py
├── automation/
│   └── n8n/
│       ├── workflows/
│       └── documentation/
├── workers/
│   ├── tasks/
│   └── celery_app.py
├── database/
│   ├── migrations/
│   └── seed/
├── infrastructure/
│   ├── docker/
│   ├── nginx/
│   └── monitoring/
├── tests/
│   ├── unit/
│   ├── integration/
│   └── e2e/
├── docs/
│   ├── architecture.md
│   ├── database-design.md
│   ├── api-specification.md
│   ├── ai-workflows.md
│   └── sprint-plan.md
├── docker-compose.yml
└── README.md
```

------------------------------------------------------------------------

# 11. Pricing and Revenue Model

Use subscription tiers with explicit document/page limits. Avoid
unlimited processing because OCR, storage and LLM usage create variable
costs.

  Plan           Proposed monthly price   Included documents Target customer
  ------------ ------------------------ -------------------- -----------------
  Starter                          ₹999                  100 Small business
  Growth                         ₹2,499                  500 Distributor
  Business                       ₹4,999                1,500 Manufacturer
  Enterprise                     Custom               Custom Larger SME

Proposed overage rates for initial testing:

-   Starter: ₹5 per additional document.
-   Growth: ₹3 per additional document.
-   Business: ₹2 per additional document.

These are hypotheses to validate with customers. Model cost per
page/document before finalizing prices.

### Paid pilot

Offer a 30-day pilot at a proposed ₹2,999, including:

-   Initial organization setup.
-   100 invoice-processing credits.
-   Basic dashboard.
-   Excel export.
-   One onboarding session.

Make pilot scope and support boundaries explicit.

### Illustrative MRR scenarios

    Customers   Average subscription   Monthly recurring revenue
  ----------- ---------------------- ---------------------------
            5                 ₹1,499                      ₹7,495
           10                 ₹1,999                     ₹19,990
           25                 ₹2,499                     ₹62,475
           50                 ₹2,499                   ₹1,24,950

These are scenario calculations, not revenue forecasts. They exclude
churn, discounts, taxes, payment fees and operating expenses.

------------------------------------------------------------------------

# 12. Initial Budget

A lean validation-stage MVP should use free/open-source components where
practical and keep paid API usage controlled.

  Category                              Initial allowance
  ----------------------------------- -------------------
  Infrastructure for initial period                ₹4,000
  Domain and email                                 ₹1,000
  LLM API experimentation                          ₹2,000
  Testing and sample documents                     ₹1,000
  Customer acquisition                             ₹2,000
  Contingency                                      ₹3,000
  **Illustrative total**                      **₹13,000**

Indicative monthly planning allowances once hosted:

  Component                     Planning allowance
  ------------------------ -----------------------
  Small VPS/EC2                      ₹1,000--2,000
  Object storage                         ₹100--300
  LLM API                    ₹500--2,000 initially
  Email service                  ₹0--300 initially
  Monitoring and backups                 ₹200--500

These are budget estimates, not live vendor quotations. Actual costs
depend on region, usage, provider pricing and document volume. Keep a
contingency reserve and set API spending limits.

### OCR approach

Start with Tesseract and embedded PDF text extraction. Benchmark against
paid document-AI services on representative customer documents before
adopting them. Compare accuracy, page cost, latency, privacy and
integration effort.

------------------------------------------------------------------------

# 13. Customer Acquisition Plan

Customer acquisition starts in Sprint 1, not after development is
complete.

### Priority channels

1.  Local SMEs in Noida, Greater Noida, Ghaziabad and nearby industrial
    areas.
2.  Manufacturers, electrical/electronics suppliers, industrial
    distributors and wholesalers.
3.  Chartered accountant and bookkeeping firms serving multiple SMEs.
4.  LinkedIn founder-led outreach and product demonstrations.
5.  Customer referrals.

### Discovery questions

-   How many supplier invoices arrive each month?
-   How are invoices received?
-   Who enters invoice details?
-   Which fields are entered manually?
-   How are duplicate invoices detected?
-   How are invoice totals and GST amounts checked?
-   Is a purchase order or GRN available for matching?
-   What accounting software or spreadsheet process is used?
-   What is the current average processing time?
-   What would make the business comfortable paying for automation?

### Example sales message

> We are building a tool that extracts supplier invoice details, checks
> common data and calculation discrepancies, flags potential duplicate
> invoices and prepares structured Excel output. I would like to
> understand how your team currently processes invoices and, if useful,
> demonstrate the workflow using a few sample documents.

Sell the business outcome, not the underlying technology.

### 90-day acquisition targets

  Period        Activity target
  ------------- ---------------------------------------------------------
  Days 1--30    Identify 15 prospects and conduct at least 5 interviews
  Days 31--60   Demonstrate the product to 5 qualified prospects
  Days 61--75   Start 2 paid or clearly scoped pilot engagements
  Days 76--90   Aim for 3--5 paying customers, subject to validation

These are execution goals, not guaranteed conversion rates.

------------------------------------------------------------------------

# 14. Security, Compliance and Reliability

Financial documents contain sensitive business information. Security
requirements must be built into the MVP.

  -----------------------------------------------------------------------
  Area                                Initial implementation
  ----------------------------------- -----------------------------------
  Authentication                      Secure session or short-lived JWT
                                      strategy

  Authorization                       Role-based access control

  Tenant isolation                    Tenant-scoped queries and
                                      PostgreSQL RLS

  File storage                        Private buckets and signed URLs

  Transport                           HTTPS

  Secrets                             Environment secrets initially;
                                      managed secrets later

  Audit                               User and system activity logs

  Backups                             Automated database backups and
                                      restore tests

  API protection                      Rate limiting and input validation

  File protection                     MIME validation, size limits and
                                      malware scanning strategy

  AI privacy                          Document retention and provider
                                      data-handling review
  -----------------------------------------------------------------------

### Compliance positioning

Position the initial product as invoice processing and workflow
assistance, not as a GST filing service or tax advisory platform.

Before production use:

-   Define customer data-processing terms.
-   Define retention and deletion policies.
-   Review applicable Indian data-protection requirements.
-   Clarify where documents and model requests are processed.
-   Obtain customer permission for document processing.
-   Review third-party AI provider data-handling terms.
-   Avoid claiming GST registration verification without an authorized
    verification source.
-   Do not claim legal or tax compliance certification.

------------------------------------------------------------------------

# 15. Success Metrics

Measure quality and business performance from the beginning.

  -----------------------------------------------------------------------
  Metric                              Initial target or approach
  ----------------------------------- -----------------------------------
  Processing success rate             Target \>95% for supported
                                      documents

  Important-field extraction accuracy Target \>90% on representative
                                      evaluation set

  Typical processing time             Aim for \<60 seconds; measure by
                                      document type and page count

  Manual correction rate              Measure by field and supplier

  Duplicate detection                 Measure precision and false
                                      positives

  Customer onboarding                 Aim for \<30 minutes for a simple
                                      tenant

  Customer retention                  Track monthly

  Gross margin                        Work toward \>70%, based on actual
                                      usage costs

  Paid pilot conversion               Track and learn; do not assume a
                                      fixed rate
  -----------------------------------------------------------------------

Accuracy must be reported with a clear definition, dataset size and
field-level measurement. Do not present an unmeasured target as achieved
performance.

------------------------------------------------------------------------

# 16. Risks and Mitigations

  -----------------------------------------------------------------------
  Risk                    Potential impact        Mitigation
  ----------------------- ----------------------- -----------------------
  Diverse invoice layouts Extraction errors       Human review,
                                                  evaluation data and
                                                  supplier-specific
                                                  improvements

  LLM hallucination       Incorrect financial     Typed schema and
                          information             deterministic
                                                  validation

  High AI cost            Poor gross margin       OCR-first, selective
                                                  model calls and usage
                                                  limits

  Tenant data leakage     Serious customer impact RLS, authorization
                                                  tests and private
                                                  storage

  n8n licensing mismatch  Commercial deployment   Review license and
                          risk                    obtain clarification
                                                  before launch

  Slow customer           No revenue validation   Founder-led discovery
  acquisition                                     and paid pilots

  Scope expansion         Delayed MVP             Strict P0 scope and
                                                  sprint exit criteria

  Accounting integrations Integration complexity  Start with CSV/Excel
                                                  export

  Duplicate processing    Incorrect records or    Idempotency keys and
                          billing                 job deduplication
  -----------------------------------------------------------------------

------------------------------------------------------------------------

# 17. Post-MVP Product Roadmap

Only prioritize these after the first workflow is being used by real
customers.

  -----------------------------------------------------------------------
  Phase                   Feature                 Customer value
  ----------------------- ----------------------- -----------------------
  2.1                     Purchase order matching Identify invoice/PO
                                                  mismatch

  2.2                     GRN matching            Three-way matching

  2.3                     Tally integration       Reduce manual
                                                  accounting entry

  2.4                     WhatsApp document       Easier document
                          ingestion               submission

  2.5                     Supplier analytics      Better spending
                                                  visibility

  2.6                     Multi-company           Serve multiple client
                          accounting-firm         businesses
                          workspace               

  2.7                     AI finance assistant    Natural-language
                                                  invoice queries

  2.8                     Bank statement          Broader finance
                          reconciliation          automation

  2.9                     Expense management      Expand document
                                                  coverage

  2.10                    Configurable workflow   Support varied business
                          capabilities            processes
  -----------------------------------------------------------------------

### Strategic differentiator: Three-way matching

A high-value future workflow is:

**Purchase Order → Goods Receipt Note → Supplier Invoice**

Example: a purchase order records 100 units, the goods receipt records
95 units, and the supplier invoice bills 100 units. DocuFlow AI flags
the quantity discrepancy for accounts review before approval.

This is a stronger long-term business differentiator than invoice OCR
alone.

------------------------------------------------------------------------

# 18. Operating Cadence for 10--15 Hours per Week

Suggested weekly allocation:

  Activity                               Hours/week
  ------------------------------------ ------------
  Product and backend development              4--5
  AI/OCR and workflow development              2--3
  Frontend and testing                            2
  Customer discovery and sales                 2--3
  Planning, documentation and review              1
  **Total**                              **11--14**

Reserve time for customer conversations every week. Do not allow
technical development to consume all available time.

### Weekly review questions

-   What customer problem did we validate this week?
-   What end-to-end capability became usable?
-   What is still blocking the sprint exit criteria?
-   What did real invoice tests reveal?
-   What did prospects say they would pay for?
-   Are processing costs within the proposed pricing model?

------------------------------------------------------------------------

# 19. Final Execution Priorities

  Priority   Workstream
  ---------- --------------------------------------------------
  Critical   Customer discovery and sample invoice collection
  Critical   Multi-tenant SaaS foundation
  Critical   Document upload and OCR
  Critical   LangGraph extraction
  Critical   Deterministic validation and human review
  Critical   Dashboard and Excel/CSV export
  High       n8n automation
  High       Usage tracking and plan limits
  Medium     MCP server and assistant
  High       Customer pilots and feedback

## Final recommendation

Build and sell the narrow invoice-processing workflow first. Do not wait
until all six sprints are complete to speak with customers.

The first commercial milestone is not a sophisticated agent. It is a
customer who uploads real invoices, trusts the review workflow, exports
usable data and is willing to pay to keep using the product.

**Day-90 success should mean a working hosted MVP, measured extraction
quality, tested tenant isolation, real pilot feedback and evidence of
willingness to pay.**
