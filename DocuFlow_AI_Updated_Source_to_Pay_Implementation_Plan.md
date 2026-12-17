# DocuFlow AI --- Updated Source-to-Pay SaaS Implementation Plan

**Product:** DocuFlow AI\
**Product direction:** AI-assisted Source-to-Pay (S2P) and
Procure-to-Pay (P2P) platform for Indian manufacturing SMEs\
**Business model:** Multi-tenant subscription SaaS\
**Initial investment assumption:** ₹10,000--₹25,000 for a lean
prototype/pilot\
**Founder development capacity:** 10--15 hours per week\
**Implementation horizon:** 24 weeks / 12 two-week sprints\
**Architecture:** Multi-tenant modular monolith, asynchronous workers,
event-driven integrations\
**Primary users:** Requesters, department heads, procurement, suppliers,
warehouse, QC, accounts, finance approvers and company administrators

> This is an expanded replacement for the earlier invoice-first DocuFlow
> plan. The product now covers the purchasing lifecycle from purchase
> requisition and supplier sourcing through quotation selection, PO,
> delivery, GRN/QC, invoice matching, approval, payment instruction and
> reporting. The 24-week plan is a realistic staged roadmap for a
> part-time founder; it is not a promise that every advanced capability
> will be production-ready within six months.

------------------------------------------------------------------------

# 1. Product vision and positioning

DocuFlow AI helps small and mid-sized manufacturers manage purchasing
and supplier payments in one workflow. It combines procurement
operations, supplier collaboration, document intelligence, approval
controls and procurement analytics.

## 1.1 End-to-end lifecycle

1.  Employee or department raises a purchase requisition.
2.  Requisition follows internal approval and budget checks.
3.  Purchase team creates an RFQ and invites selected suppliers.
4.  Suppliers submit quotations through a portal or assisted
    email/upload channel.
5.  The system extracts and normalizes quotations.
6.  Purchase team compares bids and records a supplier recommendation.
7.  Authorized approvers approve the supplier award.
8.  System generates a purchase order from the approved quote.
9.  Supplier acknowledges the PO and provides delivery updates.
10. Warehouse records goods received and creates a GRN.
11. QC records accepted, rejected or conditionally accepted quantities.
12. Supplier submits an invoice against the PO.
13. System extracts invoice data and performs PO--GRN--QC--invoice
    matching.
14. Exceptions are resolved by the responsible business users.
15. Accounts verifies the invoice and submits it through configured
    approval stages.
16. Authorized finance users prepare and approve a payment instruction.
17. Payment is executed through the company's bank/accounting process or
    a supported integration.
18. Payment status is reconciled and management reports are updated.

**Important process rule:** The PO is created after quotation selection
and before delivery. The supplier invoice references the PO and is
submitted after or according to the agreed billing terms. Do not create
the PO after receiving the invoice.

## 1.2 Product principles

-   DocuFlow is not a full ERP, inventory, production planning or
    accounting replacement.
-   The platform owns procurement workflow records and audit history;
    accounting software remains the accounting ledger unless a customer
    explicitly chooses otherwise.
-   AI extracts, summarizes, explains and recommends. Deterministic
    application logic controls calculations, matching, permissions,
    approvals and payment eligibility.
-   Humans authorize supplier awards, invoice approvals and payments.
-   Workflows and role assignments are configurable because SME
    employees often hold multiple responsibilities.
-   Build one complete purchase transaction before adding broad ERP
    functionality.
-   Start with private RFQs sent to invited suppliers. Do not build an
    open supplier marketplace in the MVP.

## 1.3 Initial customer profile and validation assumptions

Initial target: Indian manufacturing SMEs with recurring purchases,
multiple suppliers, spreadsheet/email-based procurement and manual
invoice processing.

Validate these assumptions during customer discovery rather than
treating them as market facts:

-   5--100 office, procurement, warehouse and finance users.
-   20--200 active suppliers.
-   Repeated purchase of raw materials, components, consumables or spare
    parts.
-   Multiple quotations for at least some purchases.
-   Manual approval follow-ups and document reconciliation.
-   Tally, Zoho Books, ERPNext, SAP Business One or a custom ERP may
    already be present.

Do not target every SME segment at launch. Distributors and accounting
firms can be expansion segments after the manufacturing workflow is
validated.

------------------------------------------------------------------------

# 2. MVP boundary and release strategy

The expanded product is too large for the original six-sprint
invoice-only plan. Use three release gates.

## Release A --- Procurement foundation (Sprints 1--6)

A tenant can raise a purchase requisition, approve it, invite suppliers
to an RFQ, receive and compare quotations, select a supplier with
approval, generate a PO and obtain supplier acknowledgement.

**Release A outcome:** A complete, auditable sourcing-to-order workflow.

## Release B --- Receipt-to-invoice control (Sprints 7--9)

A tenant can record delivery, GRN and QC, receive a supplier invoice,
extract it, match it against PO/GRN/QC and resolve discrepancies.

**Release B outcome:** A complete PO-to-invoice verification workflow.

## Release C --- Approval, payment and pilot readiness (Sprints 10--12)

A tenant can configure multi-stage approvals, prepare payment
instructions, record payment outcomes, view reports and operate the
hosted pilot safely.

**Release C outcome:** One end-to-end Source-to-Pay transaction with
controlled payment authorization.

## Explicitly out of scope for the first 24 weeks

-   Public/open RFQ marketplace and supplier discovery network.
-   Real-time reverse auction engine.
-   Full inventory, warehouse management, production planning or
    manufacturing execution.
-   General ledger, tax filing or complete accounting package.
-   Automatic bank payment release by an AI agent.
-   Complex contract lifecycle management and e-signature.
-   Multi-country tax rules.
-   Advanced predictive ML requiring large historical datasets.
-   Customer-configurable workflow designer.
-   Microservices and Kubernetes deployment.
-   Native mobile applications; responsive web UI is sufficient
    initially.

------------------------------------------------------------------------

# 3. User personas and access model

A user can have multiple roles within a tenant. A supplier user is an
external identity with access only to their own supplier account, RFQs,
POs, deliveries and invoices.

  -----------------------------------------------------------------------
  Persona                 Main responsibilities   Primary screens
  ----------------------- ----------------------- -----------------------
  Company Admin / Owner   Tenant settings, users, Admin, dashboard,
                          role assignment,        reports
                          policies, overall       
                          visibility              

  Requester               Creates purchase        My requisitions
                          requisitions and tracks 
                          status                  

  Department Head         Reviews business need   Approval inbox
                          and approves            
                          requisitions            

  Purchase Executive      Creates RFQs, invites   RFQ and PO workspace
                          suppliers, manages      
                          quotations and drafts   
                          POs                     

  Purchase Manager        Evaluates suppliers,    Sourcing dashboard
                          recommends award,       
                          manages procurement     
                          exceptions              

  Supplier / Vendor       Responds to RFQs,       Supplier portal
                          submits quotes,         
                          acknowledges PO,        
                          updates delivery and    
                          submits invoice         

  Warehouse Executive     Records received        Goods receipt
                          quantities, delivery    
                          challans and GRNs       

  QC Executive            Records inspection,     QC inspection
                          accepted/rejected       
                          quantity and evidence   

  Accounts Executive      Reviews invoices,       Invoice work queue
                          corrections, matching   
                          and export              

  Accounts Manager        Verifies invoice,       Finance review
                          resolves finance        
                          exceptions and submits  
                          approvals               

  Finance Approver /      Approves high-value     Approval inbox
  Director                awards, invoices and    
                          payment instructions    

  Authorized Payer        Executes payment in the Payment workspace
                          bank/accounting channel 
                          and records reference   

  Auditor                 Read-only access to     Audit/report views
                          authorized records and  
                          audit history           
  -----------------------------------------------------------------------

## 3.1 Permission design

Implement RBAC plus record-level workflow authorization.

-   Tenant: subscribing company.
-   User: authenticated identity.
-   Membership: user-to-tenant relationship.
-   Role: reusable set of permissions.
-   Permission: action such as `rfq.create`, `quote.submit`,
    `po.approve`, `grn.record`, `invoice.verify`, `payment.authorize`.
-   Assignment: user/role assigned to a specific approval task or
    business object.
-   Supplier membership: external identity mapped to one supplier
    organization.

Never rely only on frontend route hiding. Every API and MCP tool must
enforce tenant, role and object-level access server-side.

Suggested separation of duties: - A requester should not approve their
own requisition where company policy prohibits it. - A supplier cannot
see competitors' quotations. - A purchase executive cannot silently
change a supplier's submitted quote. - An invoice submitter should not
be able to approve their own invoice when segregation is required. -
Payment preparation and payment authorization should be separate
permissions. - Record overrides with reason, actor, timestamp and
before/after values.

------------------------------------------------------------------------

# 4. Functional modules

## 4.1 Tenant administration

-   Organization profile, address, GST details, financial year and
    timezone.
-   User invitations, memberships, roles and permissions.
-   Departments, cost centres and approval policies.
-   Purchase categories and units of measure.
-   Document numbering series.
-   Notification preferences.
-   Integration settings and API credentials.
-   Subscription plan and usage limits.

## 4.2 Supplier management

-   Supplier registration and invitation.
-   Legal name, GSTIN, PAN (where collected), address and contacts.
-   Bank details with restricted access and verification status.
-   Product/category capabilities.
-   Documents and certifications.
-   Supplier status: invited, pending verification, active, suspended.
-   Supplier performance history: price, on-time delivery, rejection and
    responsiveness.
-   Duplicate supplier checks and approval of sensitive master-data
    changes.

Do not treat a supplier's uploaded certificate or bank letter as
independently verified. Show verification state and who verified it.

## 4.3 Purchase requisitions

-   Requester creates a requirement with item, specification, quantity,
    unit, required-by date, delivery location, estimated value,
    category, cost centre and attachments.
-   Save draft, submit, withdraw or amend according to state.
-   Department head and budget/finance review.
-   Convert approved requisition lines into one or more RFQs.
-   Support partial sourcing and multiple suppliers in a later
    iteration.

## 4.4 RFQ and quotation management

-   Create RFQ from approved requisition lines.
-   Add specifications, quantities, delivery date, quote deadline,
    commercial terms and attachments.
-   Invite selected active suppliers.
-   Supplier submits quote with line-level prices, taxes, freight,
    discount, delivery commitment, warranty and payment terms.
-   Allow quote revision only before deadline or through controlled
    buyer clarification.
-   Preserve each submitted version and timestamp.
-   Prevent suppliers from seeing other suppliers' bids.
-   Close RFQ and freeze submitted quotations for evaluation.
-   Record clarification questions and answers visible to the
    appropriate invited suppliers.

MVP should support private invited RFQs and structured quotation
submission. Email/PDF quote upload can be supported, but a supplier
should confirm extracted values before final submission.

## 4.5 Quotation evaluation and award

-   Normalize quotations to a common line-item structure.
-   Compare landed cost, taxes, freight, delivery, warranty and payment
    terms.
-   Highlight missing or non-compliant specifications.
-   Show previous purchase price and supplier performance where data
    exists.
-   Allow weighted evaluation criteria configured by the tenant.
-   Purchase manager records recommendation and justification.
-   Approval is required according to value/category policy.
-   Award one or multiple suppliers if the requisition is split.
-   Notify selected and non-selected suppliers according to tenant
    policy.

The lowest price must not automatically win. Preserve the evaluation
inputs, score calculation, recommendation, override reason and approval
history.

## 4.6 Purchase orders

-   Generate PO from approved awarded quote.
-   Carry forward supplier, items, quantities, rates, taxes, freight,
    delivery address, payment terms and reference RFQ/quote.
-   Version and revise PO with change reason and reapproval where
    required.
-   Supplier accepts, rejects or requests clarification.
-   Track ordered, acknowledged, delivered, received, accepted and
    invoiced quantities.
-   Support partial deliveries and multiple GRNs against one PO.
-   Support PO cancellation and closure with authorization.

## 4.7 Delivery, GRN and quality inspection

-   Supplier provides expected delivery date and optional dispatch
    details.
-   Warehouse records delivery challan, date, received quantities and
    evidence.
-   Generate GRN against PO lines.
-   Allow partial receipt and multiple receipts.
-   QC records inspected, accepted, rejected and pending quantities.
-   Capture rejection reason, inspection notes, attachments and
    responsible inspector.
-   Support conditional acceptance only if tenant policy permits.
-   Maintain traceability from PO line to GRN line to QC result.

Do not assume that physically received quantity equals accepted
quantity.

## 4.8 Invoice processing and three-/four-way matching

-   Supplier submits invoice against PO.
-   Accept PDF/image and structured portal entry.
-   OCR/LLM extracts header, line items, tax and totals.
-   Accounts user reviews source document and extracted fields side by
    side.
-   Validate invoice arithmetic and mandatory fields deterministically.
-   Detect potential duplicate invoice.
-   Match supplier, PO, item, quantity, rate, tax, freight and terms.
-   Compare invoice quantity with received and accepted quantities.
-   Flag price variance, quantity variance, missing PO, missing GRN,
    duplicate and tax differences.
-   Route exceptions to accounts, purchase, warehouse or QC.
-   Preserve the evidence and resolution reason.

Matching policy must be configurable: - PO--invoice two-way match for
services or permitted categories. - PO--GRN--invoice three-way match for
goods. - PO--GRN--QC--invoice four-way control where quality acceptance
is material. - Tolerance rules for price/quantity/tax must be explicit
and tenant-configured.

## 4.9 Approval and payment control

-   Configurable sequential and parallel approval stages.
-   Rules based on amount, category, department, cost centre, budget,
    supplier status and exception type.
-   Approve, reject, request changes or delegate.
-   Escalation and reminders.
-   Approval comments and immutable history.
-   Payment due date and payment batch preparation.
-   Payment instruction with beneficiary, amount, invoice references and
    due date.
-   Separate preparer and authorizer.
-   Record bank reference, payment date, amount, partial payment and
    failure.
-   Reconcile payment status against accounting/bank data where
    integration is available.

**MVP payment boundary:** DocuFlow prepares a payment instruction and
tracks authorization/execution. A human authorized payer executes it
through the company's bank or accounting process. Do not store
internet-banking passwords, OTPs or payment credentials. Do not let AI
or n8n independently release money.

## 4.10 Reporting and intelligence

Operational reports: - Requisitions awaiting approval. - RFQs open,
closing soon and awaiting supplier bids. - Quote response rate and
sourcing cycle time. - Supplier award history. - POs awaiting
acknowledgement or overdue. - Open deliveries, GRNs and QC holds. -
Invoices awaiting review, blocked or approved. - Payment due and
overdue. - Spend by supplier, category, department and period. -
Supplier on-time delivery and rejection trends.

AI questions should be answered from authorized, tenant-scoped data.
Financial values must be calculated by SQL/application logic, not
invented by the LLM.

------------------------------------------------------------------------

# 5. AI strategy and differentiators

AI should improve the workflow at the points where documents are
unstructured or users need synthesis. It must not replace deterministic
financial controls.

  --------------------------------------------------------------------------------
  Capability        AI responsibility    Deterministic control / Release
                                         human gate              
  ----------------- -------------------- ----------------------- -----------------
  Quote extraction  Extract line items,  Schema validation;      B
                    price, tax, freight, supplier confirms       
                    warranty and terms   extracted quote         
                    from PDF/Excel/email                         

  Quote             Map different        Approved                B
  normalization     descriptions/units   product/specification   
                    to comparable fields mapping                 
                    and flag ambiguity                           

  Quote comparison  Explain trade-offs   Application calculates  B
  assistant         and identify missing landed cost and         
                    terms                weighted score          

  Historical price  Summarize variation  SQL calculates          C
  insight           against prior        comparable unit/landed  
                    purchases            prices                  

  Supplier          Summarize delivery,  Metrics derived from    C
  performance       rejection and        verified transaction    
  insight           response history     records                 

  Invoice           Extract invoice and  Deterministic matching  B
  intelligence      explain PO/GRN/QC    and tolerances          
                    mismatch                                     

  Procurement       Answer status        API authorization;      C
  copilot           questions and        human confirms writes   
                    prepare drafts                               

  WhatsApp/email    Classify incoming    Verified supplier       Later
  assistant         supplier messages    identity and workflow   
                    and attachments      state                   

  Risk prediction   Estimate             Explainable             Post-pilot
                    delay/quality risk   model/rules, human      
                    from sufficient      decision                
                    history                                      
  --------------------------------------------------------------------------------

## 5.1 AI quotation workflow

1.  Receive supplier quotation file.
2.  Classify document and extract text/OCR.
3.  Extract supplier, RFQ reference, validity, item description,
    quantity, unit, unit price, tax, freight, discount, delivery,
    warranty and payment terms.
4.  Normalize units/currency and map items to RFQ lines.
5.  Validate totals and required fields.
6.  Compare extracted values with RFQ requirements.
7.  Route low-confidence or ambiguous fields to supplier/buyer review.
8.  Supplier confirms submission.
9.  Persist immutable quote version.
10. Generate deterministic comparison table.
11. LLM explains trade-offs using only comparison data and source
    evidence.

## 5.2 AI invoice reconciliation workflow

1.  Classify invoice/credit note.
2.  OCR and extract header and line items.
3.  Normalize supplier and product references.
4.  Run schema and arithmetic checks.
5.  Detect possible duplicate.
6.  Match to PO lines.
7.  Match quantities to GRN and QC accepted quantities.
8.  Calculate variances and apply tenant tolerances.
9.  LLM generates a concise explanation with source references.
10. Route exception to the responsible role.
11. Human resolves or requests supplier correction.
12. Re-run deterministic matching.

## 5.3 Procurement copilot examples

-   "Which RFQs close this week and have fewer than three responses?"
-   "Show POs overdue by more than five days."
-   "Why is invoice INV-1042 blocked?"
-   "Compare this quotation with our last three purchases."
-   "Prepare a reminder for suppliers who have not responded."
-   "Draft an RFQ from requisition PR-102."
-   "Prepare a payment batch for approved invoices due this week."

The assistant can retrieve and draft. Any action that changes business
state must pass the same API permission checks and confirmation flow as
the UI.

## 5.4 AI quality controls

-   Keep source document, extracted raw output, normalized values and
    human corrections separately.
-   Store model/provider, prompt version, processing duration and
    evaluation outcome.
-   Use typed Pydantic schemas and strict structured outputs.
-   Validate money, quantity, tax and totals in application code.
-   Never let an LLM invent a supplier, quote, PO, GRN, invoice or
    payment.
-   Include source page/field references for extracted values where
    possible.
-   Build a golden evaluation set from customer-approved sample
    documents.
-   Measure field accuracy, line-item accuracy, correction rate, false
    mismatch rate and processing cost.
-   Route low-confidence/ambiguous output to human review.
-   Keep customer data tenant-isolated; do not train across tenants
    without explicit contractual permission.

------------------------------------------------------------------------

# 6. Technical architecture

Use a modular monolith for the first release. Separate domain modules in
code and database, but deploy a small number of services: web, API,
worker, PostgreSQL, Redis, object storage and optional n8n/MCP.

``` mermaid
flowchart TD
    U["Internal users and suppliers"] --> WEB["React + TypeScript responsive web"]
    WEB --> API["FastAPI modular monolith"]
    API --> AUTH["Auth, tenant context and RBAC"]
    API --> CORE["Procurement domain services"]
    CORE --> DB[("PostgreSQL")]
    API --> OBJ["Private object storage"]
    CORE --> OUTBOX["Transactional outbox / domain events"]
    OUTBOX --> Q["Redis queue"]
    Q --> WORKER["Background workers"]
    WORKER --> OCR["PDF text / OCR"]
    WORKER --> AI["LangGraph document workflows"]
    AI --> LLM["LLM provider"]
    WORKER --> DB
    API --> WF["Approval workflow engine"]
    API --> MCP["MCP server: authorized tools"]
    MCP --> API
    OUTBOX --> N8N["n8n integrations"]
    N8N --> MSG["Email / WhatsApp provider"]
    N8N --> ERP["Accounting / ERP adapters"]
    API --> BI["SQL reporting and KPI layer"]
```

## 6.1 Recommended technology

  -----------------------------------------------------------------------
  Layer                   Technology              Responsibility
  ----------------------- ----------------------- -----------------------
  Frontend                React + TypeScript      Tenant app, supplier
                                                  portal, responsive
                                                  approval screens

  Backend                 Python + FastAPI        APIs, domain rules,
                                                  authorization

  Database                PostgreSQL              Transactional source of
                                                  truth

  Tenant security         PostgreSQL RLS +        Data isolation
                          service-level tenant    
                          scoping                 

  ORM/migrations          SQLAlchemy + Alembic    Persistence and schema
                                                  changes

  Validation              Pydantic                API and AI output
                                                  schemas

  Queue/cache             Redis + Celery (or      Async document jobs and
                          equivalent)             notifications

  File storage            S3-compatible private   Quotations, POs, GRNs,
                          storage                 QC reports and invoices

  OCR                     Tesseract initially;    Scanned document text
                          evaluate managed OCR if 
                          needed                  

  AI orchestration        LangGraph               Multi-step extraction,
                                                  review routing and
                                                  copilot workflows

  LLM                     Provider abstraction    Structured extraction
                                                  and explanations

  Automation              n8n, subject to         Email, reminders and
                          commercial license      integrations
                          review                  

  Agent tools             Python MCP server       Narrowly scoped
                                                  business tools

  Testing                 Pytest, API tests,      Unit, integration and
                          Playwright              browser journeys

  Local development       Docker Compose          Reproducible
                                                  environment

  Deployment              Single VM/container     Cost-conscious pilot
                          host initially          hosting
  -----------------------------------------------------------------------

Avoid Kubernetes, microservices, a vector database and self-hosted LLM
infrastructure for the first pilot unless a validated customer
requirement justifies them.

## 6.2 Core architecture rules

-   FastAPI is the only trusted business-operation boundary.
-   PostgreSQL is the source of truth.
-   All state transitions are validated by domain services.
-   Use a transactional outbox or equivalent reliable event publishing
    pattern for important workflow events.
-   Workers are idempotent; retries must not create duplicate quotes,
    GRNs, invoices, approvals or payment records.
-   Store original documents privately; serve short-lived authorized
    URLs.
-   n8n calls authenticated application APIs; it does not write directly
    to business tables.
-   MCP tools call application services; they do not expose raw SQL or
    unrestricted database access.
-   Keep provider-specific OCR, LLM, messaging and ERP integrations
    behind adapters.
-   Use UTC for storage and tenant-configured timezone for display and
    deadlines.

------------------------------------------------------------------------

# 7. Core data model

This is the initial logical model, not final SQL DDL. Every tenant-owned
business table should include `tenant_id`, appropriate indexes and
tenant-scoped foreign keys.

## 7.1 Identity and configuration

-   `tenants`
-   `users`
-   `tenant_memberships`
-   `roles`
-   `permissions`
-   `role_permissions`
-   `membership_roles`
-   `departments`
-   `cost_centres`
-   `approval_policies`
-   `approval_policy_steps`
-   `number_sequences`
-   `tenant_integrations`
-   `subscriptions`
-   `usage_records`

## 7.2 Supplier and catalogue

-   `suppliers`
-   `supplier_contacts`
-   `supplier_users`
-   `supplier_documents`
-   `supplier_bank_accounts` (restricted access and verification
    metadata)
-   `supplier_categories`
-   `items`
-   `item_categories`
-   `units_of_measure`
-   `supplier_item_mappings`

## 7.3 Requisition and sourcing

-   `purchase_requisitions`
-   `purchase_requisition_lines`
-   `requisition_attachments`
-   `requisition_approvals`
-   `rfqs`
-   `rfq_lines`
-   `rfq_supplier_invitations`
-   `rfq_clarifications`
-   `supplier_quotes`
-   `supplier_quote_versions`
-   `supplier_quote_lines`
-   `quote_attachments`
-   `quote_evaluations`
-   `quote_evaluation_criteria`
-   `supplier_awards`

## 7.4 Order and fulfilment

-   `purchase_orders`
-   `purchase_order_versions`
-   `purchase_order_lines`
-   `po_acknowledgements`
-   `delivery_schedules`
-   `delivery_notifications`
-   `goods_receipts`
-   `goods_receipt_lines`
-   `qc_inspections`
-   `qc_inspection_lines`
-   `qc_attachments`

## 7.5 Invoice, approval and payment

-   `documents`
-   `document_pages`
-   `processing_jobs`
-   `extraction_runs`
-   `supplier_invoices`
-   `supplier_invoice_lines`
-   `invoice_taxes`
-   `invoice_match_results`
-   `invoice_discrepancies`
-   `discrepancy_resolutions`
-   `approval_instances`
-   `approval_tasks`
-   `approval_actions`
-   `payment_batches`
-   `payment_instructions`
-   `payment_approvals`
-   `payment_transactions`
-   `accounting_exports`

## 7.6 Platform and audit

-   `domain_events`
-   `workflow_executions`
-   `notifications`
-   `notification_deliveries`
-   `integration_jobs`
-   `audit_logs`
-   `idempotency_keys`
-   `api_keys` (hashed, scoped and revocable)
-   `report_jobs`

## 7.7 Key relationship rules

-   One requisition can produce multiple RFQs.
-   One RFQ can invite multiple suppliers.
-   Each supplier can submit multiple quote versions, but only the
    permitted final version is evaluated.
-   One award can result in one or more POs.
-   One PO can have multiple deliveries and GRNs.
-   One GRN can have multiple QC inspection records if policy requires
    reinspection.
-   One PO can have multiple supplier invoices, including partial
    invoices.
-   One invoice can match multiple PO/GRN lines.
-   One invoice can have multiple discrepancy records and approval
    tasks.
-   One payment can settle one or more invoices; one invoice can be paid
    in multiple installments.
-   Preserve immutable history for quote versions, PO revisions,
    approvals and payment events.

------------------------------------------------------------------------

# 8. Workflow and state design

Do not use one generic `status` field to represent every process. Each
business aggregate needs its own state machine.

## 8.1 Requisition

`DRAFT → SUBMITTED → IN_REVIEW → APPROVED → SOURCING → ORDERED → CLOSED`

Alternative terminal/exception states: `REJECTED`, `CANCELLED`,
`RETURNED_FOR_CHANGES`.

## 8.2 RFQ

`DRAFT → APPROVAL_PENDING → PUBLISHED → OPEN → CLOSED → EVALUATION → AWARDED`

Alternative states: `CANCELLED`, `NO_BID`, `REOPENED` (controlled and
audited).

## 8.3 Supplier quote

`DRAFT → SUBMITTED → UNDER_REVIEW → CLARIFICATION_REQUESTED → CONFIRMED → EVALUATED → SELECTED / NOT_SELECTED`

Preserve submitted versions. A supplier must not edit a frozen submitted
bid silently.

## 8.4 Purchase order

`DRAFT → APPROVAL_PENDING → APPROVED → SENT → ACKNOWLEDGED → PARTIALLY_RECEIVED → FULLY_RECEIVED → PARTIALLY_INVOICED → CLOSED`

Alternative states: `REJECTED_BY_SUPPLIER`, `REVISION_PENDING`,
`CANCELLED`, `ON_HOLD`.

## 8.5 GRN and QC

GRN:
`DRAFT → POSTED → PARTIALLY_INSPECTED → INSPECTION_COMPLETE → CLOSED`

QC line outcome:
`PENDING → ACCEPTED / PARTIALLY_ACCEPTED / REJECTED / CONDITIONAL`.

Posted records should be corrected through controlled
amendments/reversals, not silent edits.

## 8.6 Invoice

`RECEIVED → PROCESSING → REVIEW_REQUIRED → MATCHING → EXCEPTION / MATCHED → FINANCE_VERIFICATION → APPROVAL_PENDING → APPROVED → PAYMENT_SCHEDULED → PARTIALLY_PAID / PAID`

Alternative states: `REJECTED`, `CREDIT_NOTE_REQUIRED`, `ON_HOLD`,
`CANCELLED`.

## 8.7 Payment

`DRAFT → VALIDATION_PENDING → AUTHORIZATION_PENDING → AUTHORIZED → RELEASED_BY_PAYER → SUBMITTED_TO_BANK → PROCESSING → PAID`

Alternative states: `FAILED`, `REJECTED`, `CANCELLED`, `PARTIALLY_PAID`,
`RECONCILIATION_REQUIRED`.

The exact payment states depend on whether the customer uses manual bank
transfer, accounting export or a supported payment integration.

------------------------------------------------------------------------

# 9. API design outline

Use versioned REST APIs initially. All endpoints require authentication
and server-side tenant/permission checks.

## 9.1 Requisition

-   `POST /api/v1/requisitions`
-   `GET /api/v1/requisitions`
-   `GET /api/v1/requisitions/{id}`
-   `PATCH /api/v1/requisitions/{id}`
-   `POST /api/v1/requisitions/{id}/submit`
-   `POST /api/v1/requisitions/{id}/approve`
-   `POST /api/v1/requisitions/{id}/reject`

## 9.2 Suppliers and RFQ

-   `POST /api/v1/suppliers`
-   `GET /api/v1/suppliers`
-   `POST /api/v1/rfqs`
-   `POST /api/v1/rfqs/{id}/publish`
-   `POST /api/v1/rfqs/{id}/invite-suppliers`
-   `GET /api/v1/supplier/rfqs`
-   `POST /api/v1/supplier/rfqs/{id}/quotes`
-   `POST /api/v1/supplier/quotes/{id}/submit`
-   `POST /api/v1/rfqs/{id}/close`
-   `GET /api/v1/rfqs/{id}/comparison`
-   `POST /api/v1/rfqs/{id}/recommend-award`
-   `POST /api/v1/rfqs/{id}/approve-award`

## 9.3 Purchase orders and receipt

-   `POST /api/v1/purchase-orders/from-award/{award_id}`
-   `GET /api/v1/purchase-orders`
-   `POST /api/v1/purchase-orders/{id}/send`
-   `POST /api/v1/supplier/purchase-orders/{id}/acknowledge`
-   `POST /api/v1/purchase-orders/{id}/revisions`
-   `POST /api/v1/purchase-orders/{id}/goods-receipts`
-   `POST /api/v1/goods-receipts/{id}/post`
-   `POST /api/v1/goods-receipts/{id}/qc-inspections`

## 9.4 Invoice, approvals and payment

-   `POST /api/v1/supplier/invoices`
-   `GET /api/v1/invoices`
-   `GET /api/v1/invoices/{id}`
-   `POST /api/v1/invoices/{id}/process`
-   `POST /api/v1/invoices/{id}/match`
-   `POST /api/v1/invoices/{id}/resolve-discrepancy`
-   `POST /api/v1/invoices/{id}/submit-for-approval`
-   `POST /api/v1/approval-tasks/{id}/approve`
-   `POST /api/v1/approval-tasks/{id}/reject`
-   `POST /api/v1/payment-batches`
-   `POST /api/v1/payment-batches/{id}/submit-for-authorization`
-   `POST /api/v1/payment-batches/{id}/authorize`
-   `POST /api/v1/payment-instructions/{id}/record-outcome`

## 9.5 API conventions

-   Use pagination, filtering and sorting.
-   Use idempotency keys for submission, posting and payment-related
    operations.
-   Use optimistic concurrency/version fields for quotes, POs and
    approvals.
-   Return structured error codes and validation details.
-   Do not expose sequential database IDs where opaque UUIDs are
    suitable.
-   Keep supplier-facing APIs separate in authorization policy from
    employee APIs.
-   Use an outbox/event pattern for notifications and background work.

------------------------------------------------------------------------

# 10. Frontend application scope

Use a responsive React + TypeScript application. Keep role-specific
navigation but reuse common components.

## 10.1 Internal application

1.  Login, invitation acceptance and password recovery.
2.  Company dashboard.
3.  My tasks / approval inbox.
4.  Purchase requisition list, creation and details.
5.  RFQ list, creation, invitation and response tracking.
6.  Quotation comparison workspace.
7.  Supplier directory and supplier profile.
8.  Purchase order list, detail, revision and acknowledgement tracking.
9.  Delivery tracking and GRN creation.
10. QC inspection and rejection records.
11. Invoice inbox and side-by-side document review.
12. Matching and discrepancy resolution.
13. Finance verification and approval.
14. Payment batch and payment outcome tracking.
15. Reports and procurement copilot.
16. Admin settings, roles, approval policies and integrations.

## 10.2 Supplier portal

1.  Supplier registration/invitation.
2.  Company profile and document upload.
3.  Open RFQ list and RFQ details.
4.  Quote creation, attachment upload and confirmation.
5.  Clarification messages.
6.  Award / non-award status.
7.  PO acknowledgement.
8.  Delivery update and challan upload.
9.  Invoice submission and status tracking.
10. Supplier support/contact page.

## 10.3 UX priorities

-   Show a unified task inbox with due date, owner and next action.
-   Show a visual timeline on each requisition, RFQ, PO and invoice.
-   Keep source documents visible beside extracted values.
-   Make supplier quotation comparison easy to scan.
-   Make approvals mobile-friendly.
-   Clearly distinguish `draft`, `submitted`, `pending`, `blocked`,
    `approved` and `completed`.
-   Show why a record is blocked and who owns the next action.
-   Never expose competing supplier quote information to another
    supplier.

------------------------------------------------------------------------

# 11. n8n workflow plan

Use n8n for integrations and notifications, not as the source of
business state. Review n8n's current commercial licensing terms before
offering hosted automation as part of a commercial multi-tenant SaaS.

  -----------------------------------------------------------------------
  Workflow                Trigger                 Action
  ----------------------- ----------------------- -----------------------
  WF-01 Requisition       Requisition submitted   Notify assigned
  notification                                    approver

  WF-02 RFQ invitation    RFQ published           Send supplier
                                                  invitation and secure
                                                  RFQ link

  WF-03 Quote deadline    Scheduled               Remind invited
  reminder                                        suppliers who have not
                                                  submitted

  WF-04 Quote submission  Quote submitted         Notify purchase team
  notification                                    

  WF-05 Award             Award approved          Notify selected and
  notification                                    non-selected suppliers

  WF-06 PO dispatch       PO approved             Send PO PDF/link and
                                                  request acknowledgement

  WF-07 Delivery reminder PO delivery date        Remind supplier and
                          approaching             purchase owner

  WF-08 GRN/QC exception  GRN or QC exception     Notify warehouse, QC
                          created                 and purchase roles

  WF-09 Invoice           Supplier invoice        Start
  processing              received                document-processing job

  WF-10 Invoice approval  Invoice submitted for   Notify assigned
                          approval                approver and escalate
                                                  overdue tasks

  WF-11 Payment due       Scheduled               Notify finance about
  reminder                                        upcoming due invoices

  WF-12 Payment outcome   Payment outcome         Notify supplier and
                          recorded                update relevant
                                                  workflow

  WF-13 Daily procurement Tenant schedule         Generate tenant-scoped
  MIS                                             operational report
  -----------------------------------------------------------------------

Every webhook must be authenticated, signed where appropriate,
idempotent and logged. A notification retry must not duplicate a
business action.

------------------------------------------------------------------------

# 12. MCP server and procurement copilot

Build MCP after core APIs and permission checks exist. MCP is a
controlled interface to application services, not a way around the API.

## 12.1 Initial read tools

-   `list_my_tasks`
-   `get_requisition`
-   `search_requisitions`
-   `get_rfq`
-   `list_rfq_responses`
-   `get_quote_comparison`
-   `get_supplier_performance`
-   `get_purchase_order`
-   `list_overdue_purchase_orders`
-   `get_grn`
-   `get_invoice`
-   `explain_invoice_match`
-   `get_pending_approvals`
-   `get_payment_due_summary`
-   `get_procurement_kpis`

## 12.2 Draft/action tools (later, tightly controlled)

-   `draft_requisition`
-   `draft_rfq`
-   `prepare_supplier_reminder`
-   `draft_award_recommendation`
-   `draft_purchase_order`
-   `prepare_invoice_exception_note`
-   `prepare_payment_batch`

For state-changing tools: 1. Validate tenant and user permission. 2.
Validate object state and business rules. 3. Return a preview of the
proposed change. 4. Require explicit confirmation by an authorized user.
5. Execute through FastAPI. 6. Record actor, tool, input, output and
result in audit history.

Do not expose `approve_payment` or `release_funds` to an autonomous
agent.

------------------------------------------------------------------------

# 13. Twelve-sprint implementation roadmap

**Sprint length:** 2 weeks\
**Time budget:** approximately 20--30 founder hours per sprint.\
Keep each sprint focused. If the work exceeds capacity, defer optional
features rather than removing testing or authorization.

## Sprint 1 --- SaaS foundation, domain discovery and project setup

**Days 1--14**

### Objective

Create the runnable multi-tenant foundation and validate the
manufacturing procurement workflow with prospective users.

### Implementation tasks

-   Create Git repository and branching/contribution conventions.
-   Create React + TypeScript frontend.
-   Create FastAPI backend with modular package structure.
-   Create PostgreSQL database and Alembic migrations.
-   Add Redis and worker service to Docker Compose.
-   Add local S3-compatible object storage or a storage adapter.
-   Implement environment configuration and secrets handling.
-   Implement user registration/login and organization creation.
-   Implement tenant membership and active-tenant context.
-   Implement initial roles and permission checks.
-   Add health/readiness endpoints and structured logs.
-   Create initial UI shell and navigation.
-   Document domain glossary and lifecycle states.

### Customer discovery

-   Interview at least five manufacturing SME
    purchase/accounts/warehouse users.
-   Map one real purchase transaction from request to payment.
-   Collect sample RFQs, quotes, POs, GRNs, QC reports and invoices with
    permission.
-   Validate how supplier invitations and quote collection work today.
-   Confirm which accounting/ERP systems prospects use.

### Deliverables

-   Docker Compose development environment.
-   Authenticated multi-tenant app.
-   Initial ERD and domain glossary.
-   Customer discovery notes and anonymized sample-document set.

### Acceptance criteria

-   Two tenants can be created and users assigned.
-   Tenant A cannot access Tenant B's API records or files.
-   Role permissions are checked server-side.
-   Clean database migration succeeds.
-   All services start with documented commands.
-   At least one real customer workflow has been mapped.

### Out of scope

-   AI extraction.
-   Supplier portal.
-   Billing and subscription checkout.

## Sprint 2 --- Supplier master, item catalogue and requisitions

**Days 15--28**

### Objective

Allow a tenant to maintain suppliers/items and create an approved
purchase requirement.

### Implementation tasks

-   Create supplier CRUD and supplier status lifecycle.
-   Add supplier contacts and category mapping.
-   Add item/category/unit-of-measure master.
-   Add department and cost-centre master.
-   Create requisition header and line-item models.
-   Build requisition draft/create/edit/submit APIs.
-   Implement requisition validation and numbering.
-   Build requisition list, detail and creation screens.
-   Implement approval policy data model for requisition stage.
-   Implement approval task inbox and approve/reject/return actions.
-   Add comments and audit events.
-   Add role-based access for requester, department head and admin.

### Acceptance criteria

-   Requester can create a requisition with multiple lines and
    attachments.
-   Required fields, quantity and unit are validated.
-   Requester can submit it to the configured approver.
-   Approver can approve, reject or return with a reason.
-   Unauthorized users cannot approve or edit another department's
    records.
-   Approved requisition is eligible for RFQ creation.
-   Every state transition is auditable.

### Out of scope

-   Budget integration with accounting system.
-   Multi-stage configurable workflow designer.
-   AI recommendations.

## Sprint 3 --- RFQ creation and supplier invitations

**Days 29--42**

### Objective

Convert an approved requisition into an RFQ and invite selected
suppliers.

### Implementation tasks

-   Create RFQ and RFQ-line data model.
-   Support one or more requisition lines per RFQ.
-   Add invited supplier records and invitation status.
-   Add RFQ deadline, delivery terms, specification and attachments.
-   Build RFQ create/edit/preview screens.
-   Implement publish/close/cancel state transitions.
-   Implement supplier invitation API and secure portal link.
-   Build supplier login/invitation acceptance.
-   Build supplier RFQ list and RFQ detail screen.
-   Add email invitation through a provider adapter (or a manual test
    adapter initially).
-   Add reminder event and notification template.
-   Ensure suppliers only see RFQs addressed to them.

### Acceptance criteria

-   Purchase user can create RFQ from an approved requisition.
-   RFQ can be sent to multiple invited suppliers.
-   Invited supplier can authenticate and view only its RFQs.
-   Non-invited supplier cannot access RFQ details.
-   RFQ deadline and status are visible.
-   Closing an RFQ prevents normal new submissions.
-   Invitation and delivery outcomes are logged.

### Out of scope

-   Open marketplace.
-   Real-time reverse auction.
-   WhatsApp automation.

## Sprint 4 --- Supplier quotation submission and document extraction

**Days 43--56**

### Objective

Allow suppliers to submit structured quotes and upload quotation
documents.

### Implementation tasks

-   Create quote, quote version and quote-line tables.
-   Build supplier quote entry form.
-   Capture item, specification response, quantity, unit, unit price,
    discount, tax, freight, delivery, warranty and payment terms.
-   Add PDF/Excel attachment upload and private storage.
-   Add supplier quote draft and submit actions.
-   Freeze submitted quote version and preserve timestamp.
-   Add controlled quote revision/clarification workflow.
-   Add document classification and OCR worker for quote files.
-   Add LangGraph quote extraction workflow.
-   Define Pydantic quote schema and normalization.
-   Display extracted fields for supplier confirmation.
-   Store raw extraction and normalized quote separately.
-   Add extraction error/review states.

### Acceptance criteria

-   Supplier can submit a quote against an invited RFQ.
-   Supplier can enter structured line items and attach a quote.
-   Submitted quote cannot be silently edited.
-   Quote file is stored privately and tenant/supplier scoped.
-   Extraction output conforms to schema or routes to manual review.
-   Supplier can confirm/correct extracted data before final submission.
-   Another supplier cannot view this supplier's quote.

### Out of scope

-   Automated supplier award.
-   Advanced semantic product matching.
-   Model fine-tuning.

## Sprint 5 --- Quotation comparison, AI evaluation and supplier award

**Days 57--70**

### Objective

Provide a reliable comparison workspace and controlled
supplier-selection workflow.

### Implementation tasks

-   Create normalized quote comparison API.
-   Calculate landed cost using deterministic code.
-   Compare line-level rates, taxes, freight, discounts, delivery,
    warranty and terms.
-   Add configurable evaluation criteria and weights.
-   Add previous purchase price display when history exists.
-   Add supplier delivery/rejection metrics when data exists.
-   Build comparison matrix and quote detail screens.
-   Add missing-specification and non-compliance indicators.
-   Add LangGraph/LLM explanation of trade-offs using comparison data
    only.
-   Add purchase manager recommendation and justification.
-   Add award approval based on amount/category.
-   Add selected/non-selected supplier notification.
-   Persist evaluation inputs, calculated scores, overrides and approver
    history.

### Acceptance criteria

-   At least two suppliers' quotes can be compared side by side.
-   Total landed cost is calculated by tested application code.
-   Evaluation weights and scores are visible.
-   AI explanation cites the available quote fields and does not invent
    missing values.
-   Purchase manager can record a recommendation and justification.
-   Award requires the configured human approval.
-   Award and non-award outcomes are auditable.
-   No supplier can access competitors' quotes.

### Out of scope

-   External supplier discovery.
-   Automated negotiation.
-   Autonomous award.

## Sprint 6 --- Purchase order lifecycle

**Days 71--84**

### Objective

Generate a PO from an approved award and obtain supplier
acknowledgement.

### Implementation tasks

-   Create PO and PO-line data model.
-   Generate PO from awarded quote, carrying commercial terms forward.
-   Add tenant PO numbering.
-   Generate printable PDF.
-   Add PO approval policy and approval tasks.
-   Build PO list, detail and revision screens.
-   Send PO through supplier portal/email.
-   Build supplier accept/reject/request-change actions.
-   Add PO versioning and change reason.
-   Track ordered, acknowledged and invoiced quantities.
-   Add cancellation and closure rules.
-   Add notification for pending acknowledgement.

### Acceptance criteria

-   Approved award can generate a PO without rekeying quote details.
-   PO values match the approved quote or record an authorized change.
-   PO PDF is generated and stored securely.
-   Supplier can acknowledge or reject the PO.
-   PO revisions preserve prior versions and approval history.
-   A cancelled/rejected PO cannot proceed to normal receipt.
-   Supplier can see only its own POs.

### Release A exit criteria

A pilot tenant can complete requisition → approval → RFQ → supplier
quote → comparison → award approval → PO → supplier acknowledgement.

## Sprint 7 --- Delivery tracking, GRN and QC

**Days 85--98**

### Objective

Record partial deliveries, goods receipts and quality outcomes against a
PO.

### Implementation tasks

-   Create delivery schedule and delivery notification.
-   Build supplier delivery update screen.
-   Create GRN header/line tables.
-   Build warehouse receipt workflow against PO.
-   Support partial receipts and multiple GRNs per PO.
-   Capture delivery challan and attachments.
-   Create QC inspection and QC line tables.
-   Record inspected, accepted, rejected and pending quantities.
-   Capture rejection reasons and evidence.
-   Add warehouse/QC role permissions.
-   Update PO line fulfilment totals using deterministic transactions.
-   Add overdue delivery and QC hold events.
-   Build GRN and QC history screens.

### Acceptance criteria

-   Warehouse can record partial receipt against a PO.
-   Multiple GRNs can be associated with one PO.
-   Received quantity cannot exceed remaining PO quantity without an
    authorized override.
-   QC can record accepted and rejected quantities.
-   Accepted + rejected + pending quantities reconcile to inspected
    quantity.
-   PO received/accepted balances update correctly.
-   Supplier cannot edit a posted GRN or QC result.
-   Amendments are audited.

### Out of scope

-   Barcode scanning.
-   Full inventory stock ledger.
-   Production consumption.

## Sprint 8 --- Invoice ingestion and AI document intelligence

**Days 99--112**

### Objective

Receive supplier invoices and extract structured, reviewable invoice
data.

### Implementation tasks

-   Create supplier invoice and line-item schema.
-   Add invoice upload via supplier portal.
-   Add PDF/image file validation and private storage.
-   Add embedded PDF text extraction and OCR fallback.
-   Add LangGraph invoice classification and extraction.
-   Extract supplier, invoice number/date, PO reference, taxes, totals
    and line items.
-   Normalize dates, currency, units and numeric fields.
-   Add Pydantic schema validation.
-   Add deterministic tax arithmetic and invoice total checks.
-   Add potential duplicate detection.
-   Build side-by-side invoice review screen.
-   Add manual correction with before/after audit.
-   Add processing retry and idempotency.
-   Capture model, prompt, token/cost and processing metrics.

### Acceptance criteria

-   Supplier can submit an invoice linked to its PO.
-   Invoice file is stored privately and linked to supplier/tenant.
-   Extraction output is typed and reviewable.
-   Low-confidence/missing fields route to human review.
-   Arithmetic checks use deterministic code.
-   Potential duplicates are flagged, not silently discarded.
-   Corrected values preserve original extraction and actor history.
-   Repeated processing does not create duplicate invoice records.

### Out of scope

-   Automatic GST filing.
-   Automatic payment.
-   Claims of live GST registration verification without an authorized
    source.

## Sprint 9 --- PO/GRN/QC/invoice matching and exception handling

**Days 113--126**

### Objective

Implement the core financial control: match invoice lines to approved
order and receipt evidence.

### Implementation tasks

-   Build matching service for supplier, PO reference, item, quantity,
    unit, rate, tax and total.
-   Support two-way, three-way and QC-aware matching modes by
    category/policy.
-   Support multiple GRNs and partial invoices.
-   Add tenant-configured quantity and price tolerances.
-   Add discrepancy types: missing PO, supplier mismatch, duplicate,
    quantity variance, rate variance, tax variance, over-invoicing and
    missing QC acceptance.
-   Build discrepancy work queue.
-   Assign exception to accounts, purchase, warehouse or QC.
-   Add resolution actions and evidence.
-   Add LangGraph explanation node that summarizes mismatch using source
    fields.
-   Add re-match after resolution/corrected invoice.
-   Preserve matching snapshots and policy version.
-   Add test fixtures for partial receipts, rejected goods and partial
    invoices.

### Acceptance criteria

-   100 ordered, 100 received, 95 QC accepted and 100 invoiced creates
    the configured discrepancy.
-   95 accepted and 95 invoiced can match where policy allows.
-   Partial deliveries and multiple GRNs reconcile correctly.
-   Price and quantity tolerances are configurable per tenant/category.
-   AI explanation reflects deterministic match results.
-   Invoice cannot be marked matched when a blocking discrepancy
    remains.
-   All exception assignment and resolution actions are audited.

### Release B exit criteria

A pilot tenant can complete PO → partial/full delivery → GRN → QC →
invoice submission → AI extraction → deterministic matching → exception
resolution.

## Sprint 10 --- Configurable approvals and finance verification

**Days 127--140**

### Objective

Implement configurable multi-stage approval for requisitions, awards,
invoices and payment instructions.

### Implementation tasks

-   Finalize generic approval policy, instance, step, task and action
    models.
-   Support sequential approvals.
-   Support parallel approvals where all/any policy is configured.
-   Support amount/category/department/cost-centre conditions.
-   Support delegation and out-of-office reassignment with audit.
-   Support return-for-changes, reject and approve actions.
-   Add due dates, reminders and escalation events.
-   Add finance verification checklist.
-   Add segregation-of-duties constraints.
-   Build approval inbox and mobile-friendly detail page.
-   Add complete approval timeline.
-   Add policy version snapshot to each approval instance.
-   Add tests for role conflict and unauthorized self-approval.

### Acceptance criteria

-   Different tenants can configure different approval paths.
-   A transaction uses the policy version active when submitted.
-   Approver can see source documents, PO, GRN, QC, invoice and
    discrepancy details.
-   A task cannot be completed by an unauthorized user.
-   Rejection/return requires a reason.
-   Parallel/sequential completion follows configured logic.
-   Delegation and escalation are auditable.
-   Approval state cannot be bypassed by direct API calls.

### Out of scope

-   Visual drag-and-drop workflow builder.
-   Complex BPMN engine.

## Sprint 11 --- Payment instruction, accounting export and procurement analytics

**Days 141--154**

### Objective

Prepare approved invoices for payment, track execution outcomes and
provide useful operational reports.

### Implementation tasks

-   Create payment batch and payment instruction models.
-   Select approved/due invoices into a payment batch.
-   Validate beneficiary, outstanding amount, due date and duplicate
    payment risk.
-   Support partial payment and multiple invoices per batch.
-   Separate payment preparer and authorizer.
-   Require configured human authorization.
-   Build payment instruction export (CSV or bank-format adapter only
    after a target format is confirmed).
-   Record external transaction reference, paid amount, payment date,
    status and failure reason.
-   Add accounting export adapter starting with CSV/Excel.
-   Add idempotent export and export history.
-   Build KPIs: spend by supplier/category, RFQ response rate, sourcing
    cycle time, PO overdue, on-time delivery, QC rejection, invoice
    exception rate, approval cycle time and payable aging.
-   Add natural-language read-only procurement assistant for a limited
    set of metrics.
-   Add source links and query scope to assistant answers.

### Acceptance criteria

-   Only approved invoices can be added to a payment batch unless an
    authorized exception exists.
-   Payment batch totals reconcile to selected outstanding balances.
-   Preparer cannot authorize own batch when separation is configured.
-   Payment outcome can be recorded and reconciled.
-   Duplicate payment instructions are detected.
-   Accounting export is repeatable without duplicating records.
-   Dashboard metrics reconcile to underlying tenant-scoped records.
-   AI assistant answers only from authorized metrics and shows its data
    period/source.

### Payment safety boundary

The pilot records payment instructions and human-confirmed outcomes.
Actual bank transfer integration is a separate, security-reviewed
project. Never collect bank passwords, OTPs or unattended payment
credentials.

## Sprint 12 --- SaaS hardening, integrations and customer pilot

**Days 155--168 (plus contingency buffer to week 24)**

### Objective

Deploy a controlled pilot and validate the complete workflow with real
customer transactions.

### Implementation tasks

-   Complete end-to-end tests across requisition to payment outcome.
-   Add tenant isolation and role matrix regression tests.
-   Add rate limits, secure headers and upload malware/file validation
    strategy.
-   Configure HTTPS, secrets and environment separation.
-   Configure database backups and test restore.
-   Add worker monitoring, queue depth, failure alerts and retry
    dashboards.
-   Add audit-log access controls and retention policy.
-   Add document retention/deletion policy.
-   Add subscription plan and usage tracking for RFQs, documents and
    storage.
-   Add onboarding and tenant configuration checklist.
-   Add integration adapter interface for Tally/Zoho/ERP; implement only
    the first customer-validated export/integration.
-   Review n8n commercial licensing for the chosen deployment model.
-   Review privacy, data-processing terms and supplier data access.
-   Run security checks and pilot acceptance tests.
-   Onboard one or two design-partner customers.
-   Measure time saved, quote response, processing accuracy, mismatch
    resolution and approval cycle time.

### Acceptance criteria

-   End-to-end happy path completes in a pilot tenant.
-   Exception path for quantity mismatch completes with audit history.
-   Tenant A cannot access tenant B records through UI, API, file URLs,
    worker jobs, reports or MCP.
-   Backups and restore are tested.
-   Failed jobs can be retried safely.
-   Payment authorization separation works.
-   Customer can export useful procurement/accounting data.
-   Pilot users complete key tasks without founder intervention for
    every step.
-   Customer feedback and willingness to pay are documented.

### Release C exit criteria

One customer can complete a controlled purchase lifecycle from
requisition through supplier quote, PO, receipt/QC, invoice match,
approval and payment outcome recording.

------------------------------------------------------------------------

# 14. Testing strategy and critical scenarios

Testing must cover business invariants, not just endpoint success.

## 14.1 Unit tests

-   Tax and landed-cost calculations.
-   Quote scoring and weighted criteria.
-   Quantity and price tolerance calculations.
-   PO remaining quantity.
-   GRN received quantity reconciliation.
-   QC accepted/rejected/pending reconciliation.
-   Invoice duplicate candidate rules.
-   Payment outstanding and partial payment calculations.
-   Approval policy evaluation.
-   State transition validation.

## 14.2 Integration tests

-   Tenant-scoped CRUD and RLS.
-   Supplier portal object access.
-   RFQ invitation delivery and expiry.
-   Quote submission and immutable version.
-   PO generation from award.
-   Multiple GRNs against one PO.
-   Multiple invoices against one PO.
-   OCR/LLM output schema validation.
-   Matching engine and exception workflow.
-   Approval task authorization.
-   Payment batch preparation/authorization.
-   n8n webhook signature and idempotency.
-   MCP tool tenant/role authorization.
-   Accounting export retry behavior.

## 14.3 End-to-end business scenarios

1.  **Happy path:** requisition approved → three supplier quotes → award
    approved → PO acknowledged → full receipt → QC accepted → invoice
    matches → approvals complete → payment outcome recorded.
2.  **Quantity mismatch:** PO 100, received 100, QC accepted 95, invoice
    100; system blocks/flags based on tenant policy.
3.  **Partial delivery:** PO 100, GRN 60, later GRN 40; invoice may be
    partial or full according to policy.
4.  **Price variance:** invoice unit rate differs from approved PO;
    tolerance determines warning/block.
5.  **Duplicate invoice:** same supplier/invoice number submitted twice;
    second submission is flagged.
6.  **Supplier isolation:** Supplier A cannot read Supplier B quote, PO
    or invoice.
7.  **Unauthorized approval:** requester cannot approve own requisition
    if policy prohibits it.
8.  **PO revision:** approved PO changes; revised values require
    configured reapproval.
9.  **Payment separation:** preparer cannot authorize own payment batch
    when segregation is enabled.
10. **Retry:** worker crashes after extraction; retry does not create
    duplicate invoice or notification.
11. **Tenant isolation:** cross-tenant IDs, signed URLs, exports, AI
    tools and background jobs are rejected.
12. **AI hallucination:** missing warranty/lead time is shown as
    unknown, not invented.

------------------------------------------------------------------------

# 15. Initial repository structure

``` text
docuflow-ai/
├── frontend/
│   └── web/
│       └── src/
│           ├── app/
│           ├── components/
│           ├── features/
│           │   ├── requisitions/
│           │   ├── suppliers/
│           │   ├── rfqs/
│           │   ├── quotations/
│           │   ├── purchase-orders/
│           │   ├── goods-receipts/
│           │   ├── quality/
│           │   ├── invoices/
│           │   ├── approvals/
│           │   ├── payments/
│           │   └── analytics/
│           ├── hooks/
│           ├── services/
│           └── types/
├── backend/
│   └── app/
│       ├── api/v1/
│       ├── core/
│       ├── auth/
│       ├── tenancy/
│       ├── permissions/
│       ├── modules/
│       │   ├── suppliers/
│       │   ├── catalogue/
│       │   ├── requisitions/
│       │   ├── sourcing/
│       │   ├── purchase_orders/
│       │   ├── receiving/
│       │   ├── quality/
│       │   ├── invoices/
│       │   ├── matching/
│       │   ├── approvals/
│       │   ├── payments/
│       │   ├── reporting/
│       │   └── integrations/
│       ├── events/
│       ├── models/
│       ├── schemas/
│       ├── repositories/
│       └── main.py
├── ai-engine/
│   ├── graphs/
│   │   ├── quote_extraction.py
│   │   ├── invoice_extraction.py
│   │   └── procurement_assistant.py
│   ├── nodes/
│   ├── prompts/
│   ├── schemas/
│   ├── evaluators/
│   └── providers/
├── workers/
│   ├── tasks/
│   ├── events/
│   └── celery_app.py
├── mcp-server/
│   ├── tools/
│   ├── auth/
│   └── server.py
├── automation/
│   └── n8n/
│       ├── workflows/
│       └── documentation/
├── database/
│   ├── migrations/
│   ├── seeds/
│   └── diagrams/
├── infrastructure/
│   ├── docker/
│   ├── reverse-proxy/
│   └── monitoring/
├── tests/
│   ├── unit/
│   ├── integration/
│   ├── security/
│   └── e2e/
├── docs/
│   ├── product-requirements.md
│   ├── architecture.md
│   ├── domain-model.md
│   ├── database-design.md
│   ├── api-specification.md
│   ├── ai-workflows.md
│   ├── security-and-rbac.md
│   └── sprint-plan.md
├── docker-compose.yml
└── README.md
```

Keep module boundaries in one backend deployment. Extract services only
when scale, team ownership or customer isolation makes it necessary.

------------------------------------------------------------------------

# 16. Deployment and environment plan

## Local development

Docker Compose services: - `frontend` - `api` - `worker` - `scheduler`
(if required) - `postgres` - `redis` - `object-storage` (local
S3-compatible) - `n8n` (optional/private) - `mcp-server` (optional)

## Pilot deployment

Start with a single low-cost cloud VM/container host, managed database
only if the budget allows, private object storage and automated backups.
Keep staging and production environments separate.

Do not deploy Kubernetes for the first pilot. Monitor: - API errors and
latency. - Worker queue depth and job failures. - OCR/LLM cost and
latency. - Storage consumption. - Database connections and slow
queries. - Notification delivery failures. - Approval backlog and stuck
workflow records.

------------------------------------------------------------------------

# 17. Commercial model and cost controls

The earlier invoice-only subscription prices should not be carried over
unchanged. Source-to-Pay has more users, supplier collaboration and
workflow value, but also more onboarding and support effort. Validate
willingness to pay before finalizing tiers.

Possible pricing dimensions: - Monthly platform subscription. - Number
of internal users. - Active suppliers or supplier portal usage. -
RFQ/quote volume. - Processed document pages. - Storage. - Optional
onboarding and integration fees.

Illustrative hypotheses to test, not final price commitments:

  ------------------------------------------------------------------------
  Tier                      Indicative monthly range Intended customer
  --------------------- ---------------------------- ---------------------
  Starter                             ₹2,999--₹4,999 Small business with
                                                     basic requisition,
                                                     RFQ and PO workflows

  Growth                              ₹6,999--₹9,999 SME with supplier
                                                     portal, approvals and
                                                     invoice matching

  Business                          ₹12,999--₹19,999 Manufacturer with
                                                     GRN/QC, multiple
                                                     departments and
                                                     analytics

  Enterprise                                  Custom Complex integrations,
                                                     policies and support
  ------------------------------------------------------------------------

Potential one-time revenue: - Setup/onboarding. - Data import and
supplier onboarding. - ERP/accounting integration. - Custom approval
workflow configuration. - Paid implementation/support.

Cost controls: - Use OCR/text extraction before calling an LLM. - Use
smaller models for classification and structured extraction where
quality is sufficient. - Avoid sending entire PDFs repeatedly; send
relevant pages/text. - Track cost per quote and invoice. - Enforce
document/page quotas and overage rules. - Keep AI features
optional/configurable by tenant. - Measure human correction time and
support cost.

------------------------------------------------------------------------

# 18. Business validation and go-to-market

Do not wait until Sprint 12 to speak to customers.

## Before and during development

-   Identify 15--20 manufacturing SME prospects.
-   Interview purchase managers, accounts managers, warehouse users and
    owners.
-   Ask to observe one real procurement cycle.
-   Determine how RFQs are sent and quotes are compared today.
-   Find out whether suppliers will use a portal or prefer
    email/WhatsApp.
-   Ask which approval delays cause the most operational pain.
-   Identify existing Tally/ERP/accounting software and integration
    expectations.
-   Ask what customers would pay for the specific workflow, not for
    "AI".

## Pilot success metrics

Measure before/after where possible: - Time from requisition to RFQ. -
Supplier quote response rate. - Time to compare and award quotes. - PO
acknowledgement time. - On-time delivery rate. - GRN/QC recording
delay. - Invoice processing time. - Percentage of invoices matched
without manual correction. - Exception resolution time. - Approval cycle
time. - Duplicate/overpayment risks identified. - User adoption and
weekly active users. - AI cost per processed document. - Pilot-to-paid
conversion and willingness to pay.

A successful pilot is not merely a running application. It is a customer
repeatedly completing real transactions and agreeing that the workflow
solves a costly problem.

------------------------------------------------------------------------

# 19. Key risks and mitigations

  -----------------------------------------------------------------------
  Risk                    Impact                  Mitigation
  ----------------------- ----------------------- -----------------------
  Scope too broad         Delayed product and no  Release gates; private
                          pilot                   RFQs; no full ERP

  Suppliers refuse portal Low adoption            Email/upload first;
                                                  responsive portal;
                                                  WhatsApp later

  Quote formats vary      Extraction errors       Structured quote form
                                                  plus AI-assisted
                                                  document upload and
                                                  supplier confirmation

  AI invents terms        Incorrect award or      Typed schema, source
                          invoice                 references,
                                                  deterministic rules,
                                                  human review

  Incorrect match         False blocks or         Tenant-configured
  tolerances              incorrect approvals     policy, test cases,
                                                  audit policy version

  Supplier collusion/data Commercial harm         Strict supplier
  exposure                                        isolation; never expose
                                                  competing bids

  Payment fraud           Financial loss          Segregation of duties,
                                                  verified beneficiary,
                                                  human authorization,
                                                  audit

  Tenant data leakage     Critical trust failure  RLS, tenant-scoped
                                                  services, signed URLs,
                                                  security tests

  n8n licensing mismatch  Commercial/legal        Review license and
                          exposure                intended deployment
                                                  model before launch

  ERP integration         Delayed pilot           CSV/Excel first;
  complexity                                      implement one validated
                                                  connector

  AI processing cost      Poor gross margin       OCR-first, selective
                                                  LLM calls, usage limits

  Founder capacity        Sprint spillover        10--15 hours/week;
                                                  defer optional
                                                  features; preserve
                                                  tests

  Insufficient customer   No revenue              Customer discovery and
  demand                                          paid pilot validation
                                                  early
  -----------------------------------------------------------------------

------------------------------------------------------------------------

# 20. Weekly operating cadence

Suggested use of 10--15 hours each week:

  Activity                                 Hours/week
  -------------------------------------- ------------
  Core product/backend development               4--5
  Frontend and workflow implementation           2--3
  AI/OCR and integrations                        1--2
  Testing and documentation                      1--2
  Customer discovery, demos and sales            2--3
  **Total**                                **10--15**

Weekly review: - What end-to-end user capability became usable? - Which
business rule or workflow is still unclear? - Did tests cover the
important state transitions? - Did a customer validate the problem? -
What is the current cost per processed quote/invoice? - What should be
deferred to protect the release gate?

------------------------------------------------------------------------

# 21. Final implementation priorities

## Must build

1.  Multi-tenant foundation and RBAC.
2.  Supplier master and supplier portal.
3.  Requisition and approval.
4.  Private RFQ and supplier quotation.
5.  Quote comparison and documented award.
6.  PO creation, revision and supplier acknowledgement.
7.  Delivery, GRN and QC.
8.  Invoice extraction and review.
9.  PO/GRN/QC/invoice matching and exception resolution.
10. Multi-stage invoice approval.
11. Payment instruction and human authorization tracking.
12. Audit trail, reporting and tenant isolation.

## Build after the core lifecycle works

-   WhatsApp supplier channel.
-   Tally/Zoho/ERP connector selected from pilot evidence.
-   AI procurement copilot with controlled draft actions.
-   Supplier risk and price intelligence.
-   Delivery-risk prediction.
-   Advanced configurable workflow designer.
-   Open supplier marketplace or reverse auction.

## Final recommendation

Build DocuFlow as a **manufacturing-focused Source-to-Pay platform with
AI-assisted sourcing and document reconciliation**. The strongest early
AI differentiators are:

1.  AI quotation extraction and explainable comparison.
2.  AI-assisted PO/GRN/QC/invoice discrepancy explanation.
3.  A procurement copilot that answers operational questions and
    prepares drafts under human control.

The defensible value will come from the complete workflow, supplier
adoption, customer-specific procurement history, reliable controls and
integrations---not from the LLM alone.

**First implementation milestone:** complete Sprint 1 and Sprint 2, then
demonstrate a requester creating a requisition and a manager approving
it. Validate that workflow with a real manufacturing SME before
expanding into RFQ and supplier bidding.
