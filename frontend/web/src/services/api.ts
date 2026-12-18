export type Organization = { id: string; name: string; roles: string[] };
export type Me = {
  user: { id: string; email: string; full_name: string };
  active_tenant_id: string | null;
  organizations: Organization[];
  permissions: string[];
};

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api/v1${path}`, {
      method,
      // The browser sets the multipart boundary for FormData itself.
      headers: body === undefined || body instanceof FormData ? undefined : { "Content-Type": "application/json" },
      body: body === undefined || body instanceof FormData ? body : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "Could not reach the server.");
  }
  if (response.status === 204) return undefined as T;
  const data = await response.json().catch(() => null);
  // A fully rejected upload is a 422 that still lists a reason per file.
  if (response.status === 422 && Array.isArray(data?.rejected)) return data as T;
  if (!response.ok) {
    // FastAPI sends a string for our errors and a list for invalid input.
    const detail = data?.detail;
    const message = Array.isArray(detail)
      ? `${detail[0].loc.at(-1)}: ${detail[0].msg}`
      : (detail ?? "Something went wrong. Try again.");
    throw new ApiError(response.status, message);
  }
  return data as T;
}

export const api = {
  me: () => request<Me>("GET", "/auth/me"),
  login: (email: string, password: string) => request<void>("POST", "/auth/login", { email, password }),
  register: (input: { full_name: string; organization_name: string; email: string; password: string }) =>
    request<unknown>("POST", "/auth/register", input),
  logout: () => request<void>("POST", "/auth/logout"),
  switchOrganization: (tenant_id: string) => request<void>("PUT", "/session/tenant", { tenant_id }),
};

export type DocumentRow = {
  match_status?: string | null;
  id: string;
  filename: string;
  status: string;
  page_count: number | null;
  error: string | null;
  created_at: string;
  content_type?: string;
  review_status?: "pending" | "reviewed" | "rejected";
  supplier_name?: string | null;
  order_number?: string | null;
  possible_duplicate?: boolean;
};
export type Job = { id: string; status: string; attempts: number; error: string | null; created_at: string };
export type Item = {
  line_number: number;
  description: string | null;
  hsn_sac: string | null;
  quantity: string | null;
  unit: string | null;
  unit_price: string | null;
  discount: string | null;
  tax_rate: string | null;
  line_total: string | null;
  order_line?: number | null;
  is_freight?: boolean;
};
export type Invoice = { items: Item[] } & Record<string, unknown>;
export type Review = {
  status: "pending" | "reviewed" | "rejected";
  note: string | null;
  edit_version: number;
  order_id: string | null;
  order_number: string | null;
  supplier_name: string | null;
  source: "internal" | "portal";
};
export type Match = {
  status: "matched" | "approved" | "exception" | null;
  matched_at: string | null;
  explanation: { status: string; statements: { text: string; cites: string[] }[]; error: string | null } | null;
  order_lines: { line_no: number; description: string; unit: string | null; quantity: string; price: string }[];
  pairs: { order_line: number | null; freight: boolean }[];
  exceptions: { id: string; type: string; line: number; message: string; acceptable: boolean; team: string; status: string; decided_note: string | null }[];
};
export type DocumentDetail = {
  match?: Match | null;
  document: DocumentRow;
  jobs: Job[];
  invoice: Invoice | null;
  review: Review;
  checks: { code: string; message: string; blocking: boolean }[];
  changes: { field: string; before: unknown; after: unknown; by: string | null; at: string }[];
  reading: {
    model: string;
    prompt_version: string;
    duration_ms: number;
    input_tokens: number | null;
    output_tokens: number | null;
    cost_usd: string | null;
  } | null;
};
export type OrderChoice = { id: string; number: string; supplier_name: string };
export type InvoiceInput = { edit_version: number; order_id: string | null; items: Record<string, string | null>[] };
export type UploadResult = { documents: DocumentRow[]; rejected: { filename: string; reason: string }[] };

export const documentsApi = {
  list: () => request<DocumentRow[]>("GET", "/documents"),
  get: (id: string) => request<DocumentDetail>("GET", `/documents/${id}`),
  fileLink: (id: string) => request<{ url: string }>("GET", `/documents/${id}/file`),
  retry: (id: string) => request<void>("POST", `/documents/${id}/retry`),
  orders: () => request<OrderChoice[]>("GET", "/documents/orders"),
  correct: (id: string, body: InvoiceInput) => request<DocumentDetail>("PUT", `/documents/${id}/invoice`, body),
  confirm: (id: string, body: { edit_version: number; note: string | null }) =>
    request<DocumentDetail>("POST", `/documents/${id}/confirm`, body),
  reject: (id: string, body: { edit_version: number; reason: string }) =>
    request<DocumentDetail>("POST", `/documents/${id}/reject`, body),
  upload: (files: File[]) => {
    const form = new FormData();
    files.forEach((f) => form.append("files", f));
    return request<UploadResult>("POST", "/documents", form);
  },
};

export const ROLES = [
  "owner",
  "admin",
  "requester",
  "department_head",
  "purchase_executive",
  "purchase_manager",
  "warehouse_executive",
  "qc_executive",
  "accounts_executive",
  "accounts_manager",
  "finance_approver",
  "authorized_payer",
  "auditor",
];
export type Member = { user_id: string; email: string; full_name: string; roles: string[] };
export type OrgSettings = {
  name: string;
  gstin: string | null;
  address: string | null;
  timezone: string;
  financial_year_start_month: number;
};
export type InvitationInfo = { email: string; organization: string; account_exists: boolean };

export const access = {
  requestReset: (email: string) => request<{ detail: string }>("POST", "/auth/password-reset", { email }),
  confirmReset: (token: string, password: string) =>
    request<void>("POST", "/auth/password-reset/confirm", { token, password }),
  lookupInvitation: (token: string) => request<InvitationInfo>("POST", "/invitations/lookup", { token }),
  acceptInvitation: (body: { token: string; full_name?: string; password?: string }) =>
    request<void>("POST", "/invitations/accept", body),
  invite: (email: string, roles: string[]) =>
    request<{ detail: string }>("POST", "/invitations", { email, roles }),
  members: () => request<Member[]>("GET", "/members"),
  settings: () => request<OrgSettings>("GET", "/settings"),
  saveSettings: (body: Omit<OrgSettings, "name">) => request<OrgSettings>("PUT", "/settings", body),
};

export type Named = { id: string; name: string; code?: string };
export type Department = { id: string; name: string; head_user_id: string | null; member_ids: string[] };
export type Line = {
  line_no: number;
  item_id: string | null;
  description: string;
  quantity: string;
  unit_id: string;
  estimated_unit_price: string | null;
  specification: string | null;
};
export type Requisition = {
  id: string;
  number: string | null;
  title: string;
  requester_id: string;
  department_id: string;
  cost_centre_id: string | null;
  needed_by: string | null;
  priority: string;
  justification: string | null;
  status: string;
  version: number;
  lines: Line[];
  total_estimate: string;
};
export type RequisitionInput = {
  title: string;
  department_id: string;
  cost_centre_id: string | null;
  needed_by: string | null;
  priority: string;
  justification: string | null;
  lines: { description: string; quantity: string; unit_id: string; estimated_unit_price: string | null }[];
};
export type InboxItem = {
  task_id: string;
  object_type?: "requisition" | "award" | "purchase_order";
  order_id?: string | null;
  differences?: string[] | null;
  object_id?: string;
  rfq_id?: string | null;
  requisition_id: string | null;
  number: string | null;
  title: string;
  total_estimate: string;
  needed_by: string | null;
};
export type Supplier = { id: string; name: string; status: string; gstin: string | null };
export type Comment = { id: string; user_id: string | null; body: string; created_at: string };
export type Approval = { id: string; status: string; tasks: { id: string; status: string; reason: string | null }[] };

export const procurement = {
  departments: () => request<Department[]>("GET", "/departments"),
  units: () => request<Named[]>("GET", "/units"),
  costCentres: () => request<Named[]>("GET", "/cost-centres"),
  items: () => request<Named[]>("GET", "/items"),
  createDepartment: (name: string, head_user_id: string | null) =>
    request<Department>("POST", "/departments", { name, head_user_id }),
  setDepartmentMembers: (id: string, user_ids: string[]) =>
    request<Department>("PUT", `/departments/${id}/members`, { user_ids }),
  members: () => request<Member[]>("GET", "/members"),
  createUnit: (code: string, name: string) => request<Named>("POST", "/units", { code, name }),
  createItem: (code: string, name: string, unit_id: string) => request<Named>("POST", "/items", { code, name, unit_id }),
  suppliers: () => request<Supplier[]>("GET", "/suppliers"),
  createSupplier: (name: string, gstin: string | null) => request<Supplier>("POST", "/suppliers", { name, gstin }),
  setSupplierStatus: (id: string, status: string, reason: string | null) =>
    request<Supplier>("POST", `/suppliers/${id}/status`, { status, reason }),
  requisitions: () => request<Requisition[]>("GET", "/requisitions"),
  createRequisition: (body: RequisitionInput) => request<Requisition>("POST", "/requisitions", body),
  updateRequisition: (id: string, body: RequisitionInput & { version: number }) =>
    request<Requisition>("PUT", `/requisitions/${id}`, body),
  submitRequisition: (id: string) => request<Requisition>("POST", `/requisitions/${id}/submit`),
  cancelRequisition: (id: string) => request<Requisition>("POST", `/requisitions/${id}/cancel`),
  comments: (id: string) => request<Comment[]>("GET", `/requisitions/${id}/comments`),
  addComment: (id: string, body: string) => request<Comment>("POST", `/requisitions/${id}/comments`, { body }),
  approvalHistory: (id: string) => request<Approval[]>("GET", `/requisitions/${id}/approval`),
  inbox: () => request<InboxItem[]>("GET", "/approvals/inbox"),
  decide: (taskId: string, action: "approve" | "reject" | "return", reason: string | null) =>
    request<unknown>("POST", `/approvals/tasks/${taskId}/${action}`, { reason }),
  changeRoles: (userId: string, roles: string[]) => request<Member>("PUT", `/members/${userId}/roles`, { roles }),
  removeMember: (userId: string) => request<void>("DELETE", `/members/${userId}`),
};

export type Contact = { id: string; name: string; email: string | null; is_primary: boolean };
export type SupplierDetail = Supplier & { contacts: Contact[] };
export type RfqLine = {
  line_no: number;
  source_line_no: number | null;
  description: string;
  quantity: string;
  unit_code: string | null;
  specification: string | null;
};
export type Invitation = {
  id: string;
  supplier_id: string;
  supplier_name: string;
  contact_id: string | null;
  contact_email: string;
  status: string;
  invited_at: string | null;
  viewed_at: string | null;
  reminded_at: string | null;
  revision_until: string | null;
};
export type Rfq = {
  id: string;
  number: string | null;
  requisition_id: string;
  title: string;
  specification: string | null;
  delivery_terms: string | null;
  payment_terms: string | null;
  deadline: string | null;
  status: string;
  version: number;
  published_at: string | null;
  closed_at: string | null;
  lines: RfqLine[];
  invitations: Invitation[];
};
export type RfqInput = {
  title: string;
  specification?: string | null;
  delivery_terms?: string | null;
  payment_terms?: string | null;
  deadline: string | null;
};

export const rfqApi = {
  list: () => request<Rfq[]>("GET", "/rfqs"),
  get: (id: string) => request<Rfq>("GET", `/rfqs/${id}`),
  suppliers: () => request<SupplierDetail[]>("GET", "/suppliers"),
  create: (requisitionId: string, body: RfqInput & { line_nos: number[] }) =>
    request<Rfq>("POST", `/requisitions/${requisitionId}/rfqs`, body),
  update: (id: string, body: RfqInput & { version: number }) => request<Rfq>("PUT", `/rfqs/${id}`, body),
  invite: (id: string, suppliers: { supplier_id: string; contact_id: string }[]) =>
    request<Rfq>("PUT", `/rfqs/${id}/invitations`, { suppliers }),
  publish: (id: string) => request<Rfq>("POST", `/rfqs/${id}/publish`),
  close: (id: string) => request<Rfq>("POST", `/rfqs/${id}/close`),
  cancel: (id: string) => request<Rfq>("POST", `/rfqs/${id}/cancel`),
  quotes: (id: string) => request<QuoteReview>("GET", `/rfqs/${id}/quotes`),
  quoteVersion: (id: string, quoteId: string, number: number) =>
    request<ReviewVersion>("GET", `/rfqs/${id}/quotes/${quoteId}/versions/${number}`),
  allowRevision: (id: string, invitationId: string, days: number, reason: string) =>
    request<Rfq>("POST", `/rfqs/${id}/invitations/${invitationId}/allow-revision`, { days, reason }),
  clarifications: (id: string) => request<BuyerClarification[]>("GET", `/rfqs/${id}/clarifications`),
  comparison: (id: string) => request<Comparison>("GET", `/rfqs/${id}/comparison`),
  startEvaluation: (id: string) => request<Rfq>("POST", `/rfqs/${id}/evaluation`),
  reopenEvaluation: (id: string, reason: string) => request<Rfq>("POST", `/rfqs/${id}/evaluation/reopen`, { reason }),
  score: (id: string, body: { supplier_id: string; key: string; score: number; note: string | null }) =>
    request<void>("PUT", `/rfqs/${id}/evaluation/scores`, body),
  awards: (id: string) => request<Award[]>("GET", `/rfqs/${id}/awards`),
  recommend: (id: string, body: { lines: { line_no: number; supplier_id: string }[]; justification: string; override_reason: string | null }) =>
    request<Award>("POST", `/rfqs/${id}/recommend-award`, body),
  explanation: (id: string) => request<Explanation | null>("GET", `/rfqs/${id}/evaluation/explanation`),
  askExplanation: (id: string) => request<void>("POST", `/rfqs/${id}/evaluation/explanation`),
  answer: (id: string, clarificationId: string, answer: string, share_with_all: boolean) =>
    request<BuyerClarification>("POST", `/rfqs/${id}/clarifications/${clarificationId}/answer`, { answer, share_with_all }),
};

export type QuoteLine = {
  rfq_line_no: number;
  description: string;
  spec_response: string | null;
  quantity: string | null;
  unit_code: string | null;
  unit_price: string | null;
  discount_pct: string;
  tax_rate: string;
  line_delivery_days: number | null;
  no_bid: boolean;
};
export type QuoteVersion = {
  id: string;
  version_no: number;
  status: "draft" | "submitted";
  valid_until: string | null;
  delivery_days: number | null;
  warranty_months: number | null;
  payment_terms: string | null;
  freight: string;
  notes: string | null;
  edit_version: number;
  subtotal: string | null;
  tax_total: string | null;
  grand_total: string | null;
  submitted_at: string | null;
  lines: QuoteLine[];
  attachments: { id: string; filename: string; content_type: string; size_bytes: number }[];
  preview: { subtotal: string; tax_total: string; grand_total: string } | null;
};
export type QuoteView = { rfq_id: string; can_edit: boolean; can_revise: boolean; declined: boolean; versions: QuoteVersion[] };
export type QuoteInput = {
  valid_until: string | null;
  delivery_days: number | null;
  warranty_months: number | null;
  payment_terms: string | null;
  freight: string;
  notes: string | null;
  lines: Omit<QuoteLine, "description">[];
  edit_version: number | null;
};
export type Issue = { code: string; message: string };
export type Extraction = {
  id: string;
  attachment_id: string;
  filename: string;
  status: string;
  normalized: {
    header: { valid_until: string | null; delivery_days: number | null; warranty_months: number | null; payment_terms: string | null; freight: string | null };
    lines: { rfq_line_no: number | null; description: string; quantity: string | null; unit_code: string | null; unit_price: string | null; discount_pct: string; tax_rate: string }[];
  } | null;
  issues: Issue[];
  error: string | null;
};
export type PortalClarification = { id: string; question: string; asked_at: string; answer: string | null; answered_at: string | null; mine: boolean };
export type BuyerClarification = {
  id: string;
  supplier_id: string;
  supplier_name: string;
  question: string;
  asked_at: string;
  answer: string | null;
  answered_at: string | null;
  share_with_all: boolean;
};
export type ReviewVersion = {
  version_no: number;
  valid_until: string | null;
  delivery_days: number | null;
  warranty_months: number | null;
  payment_terms: string | null;
  freight: string;
  notes: string | null;
  subtotal: string;
  tax_total: string;
  grand_total: string;
  submitted_at: string;
  lines: QuoteLine[];
  attachments: { id: string; filename: string; content_type: string; size_bytes: number; url: string | null }[];
};
export type QuoteReview = {
  sealed: boolean;
  submitted_count: number;
  quotes: {
    quote_id: string;
    supplier_id: string;
    supplier_name: string;
    latest: ReviewVersion;
    history: { version_no: number; submitted_at: string; grand_total: string }[];
  }[];
};

export type PortalMe = { email: string; full_name: string; supplier_name: string; buyer_name: string };
export type PortalRfqItem = {
  outcome?: "selected" | "not_selected" | null;
  id: string;
  number: string | null;
  title: string;
  status: string;
  deadline: string | null;
  accepting: boolean;
  invitation_status: string;
  buyer_name: string;
};
export type PortalRfq = PortalRfqItem & {
  supplier_name: string;
  specification: string | null;
  delivery_terms: string | null;
  payment_terms: string | null;
  lines: { line_no: number; description: string; quantity: string; unit_code: string | null; specification: string | null }[];
  attachments: { id: string; filename: string; content_type: string; size_bytes: number }[];
};

export const portalApi = {
  me: () => request<PortalMe>("GET", "/portal/me"),
  accept: (body: { token: string; full_name: string; password: string }) => request<PortalMe>("POST", "/portal/accept", body),
  login: (email: string, password: string) => request<void>("POST", "/portal/login", { email, password }),
  logout: () => request<void>("POST", "/portal/logout"),
  rfqs: () => request<PortalRfqItem[]>("GET", "/portal/rfqs"),
  rfq: (id: string) => request<PortalRfq>("GET", `/portal/rfqs/${id}`),
  fileLink: (rfqId: string, attachmentId: string) =>
    request<{ url: string }>("GET", `/portal/rfqs/${rfqId}/attachments/${attachmentId}/file`),
  decline: (id: string) => request<void>("POST", `/portal/rfqs/${id}/decline`),
  quote: (id: string) => request<QuoteView>("GET", `/portal/rfqs/${id}/quote`),
  saveQuote: (id: string, body: QuoteInput) => request<QuoteView>("PUT", `/portal/rfqs/${id}/quote`, body),
  reviseQuote: (id: string) => request<QuoteView>("POST", `/portal/rfqs/${id}/quote/revise`),
  submitQuote: (id: string) => request<QuoteView>("POST", `/portal/rfqs/${id}/quote/submit`),
  uploadQuoteFiles: (id: string, files: File[]) => {
    const form = new FormData();
    files.forEach((file) => form.append("files", file));
    return request<QuoteUpload>("POST", `/portal/rfqs/${id}/quote/attachments`, form);
  },
  removeQuoteFile: (id: string, attachmentId: string) => request<void>("DELETE", `/portal/rfqs/${id}/quote/attachments/${attachmentId}`),
  quoteFileLink: (id: string, attachmentId: string) =>
    request<{ url: string }>("GET", `/portal/rfqs/${id}/quote/attachments/${attachmentId}/file`),
  extractions: (id: string) => request<Extraction[]>("GET", `/portal/rfqs/${id}/quote/extractions`),
  applyExtraction: (id: string, extractionId: string, edit_version: number) =>
    request<QuoteView>("POST", `/portal/rfqs/${id}/quote/extractions/${extractionId}/apply`, { edit_version }),
  orders: () => request<PortalOrderItem[]>("GET", "/portal/orders"),
  order: (id: string) => request<PortalOrder>("GET", `/portal/orders/${id}`),
  orderPdf: (id: string, version: number) => request<{ url: string }>("GET", `/portal/orders/${id}/pdf?version=${version}`),
  notify: (id: string, body: NoticeInput) => request<PortalOrder>("POST", `/portal/orders/${id}/notices`, body),
  sendInvoice: (id: string, file: File) => {
    const form = new FormData();
    form.append("file", file);
    return request<PortalOrder>("POST", `/portal/orders/${id}/invoices`, form);
  },
  answerOrder: (id: string, body: { version_no: number; decision: string; note: string | null }) =>
    request<PortalOrder>("POST", `/portal/orders/${id}/acknowledge`, body),
  clarifications: (id: string) => request<PortalClarification[]>("GET", `/portal/rfqs/${id}/clarifications`),
  ask: (id: string, question: string) => request<PortalClarification>("POST", `/portal/rfqs/${id}/clarifications`, { question }),
};
type QuoteUpload = { attachments: { id: string; filename: string }[]; rejected: { filename: string; reason: string }[] };

export type Offer = {
  quantity: string | null;
  unit_code: string | null;
  unit_price: string | null;
  discount_pct: string;
  tax_rate: string;
  amount: string | null;
  spec_response: string | null;
  no_bid: boolean;
  lowest: boolean;
};
export type ComparisonQuote = {
  supplier_id: string;
  supplier_name: string;
  version_no: number;
  net_total: string;
  tax_total: string;
  freight: string;
  landed_total: string;
  delivery_days: number;
  warranty_months: number | null;
  payment_terms: string | null;
  valid_until: string;
  notes: string | null;
  expired: boolean;
  flags: { code: string; line_no: number | null; message: string }[];
  scores: Record<string, string | null>;
  total: string | null;
  rank: number | null;
};
export type Criterion = { key: string; name: string; kind: "price" | "delivery" | "warranty" | "manual"; weight: number };
export type Comparison = {
  lines: {
    line_no: number;
    description: string;
    requested_quantity: string;
    unit_code: string | null;
    specification: string | null;
    last_awarded: { unit_price: string; awarded_at: string } | null;
    offers: Record<string, Offer | null>;
  }[];
  quotes: ComparisonQuote[];
  criteria: Criterion[];
};
export type Award = {
  id: string;
  status: "pending" | "approved" | "rejected" | "returned";
  justification: string;
  override_reason: string | null;
  decision_reason: string | null;
  total: string;
  lines: { line_no: number; supplier_name: string; quantity: string; unit_code: string | null; unit_price: string; amount: string }[];
};
export type Explanation = {
  status: "queued" | "processing" | "ready" | "failed";
  error: string | null;
  dropped: number;
  stale: boolean;
  statements: { text: string; cites: { field: string; value: string | null }[] }[];
};
export type AwardPolicy = { high_value_threshold: string; high_value_category_ids: string[]; notify_unsuccessful: boolean };

export const awardSettings = {
  criteria: () => request<Criterion[]>("GET", "/settings/evaluation-criteria"),
  saveCriteria: (criteria: { name: string; kind: Criterion["kind"]; weight: number }[]) =>
    request<Criterion[]>("PUT", "/settings/evaluation-criteria", { criteria }),
  policy: () => request<AwardPolicy>("GET", "/settings/award-policy"),
  savePolicy: (policy: AwardPolicy) => request<AwardPolicy>("PUT", "/settings/award-policy", policy),
  categories: () => request<{ id: string; name: string }[]>("GET", "/item-categories"),
};

export type OrderLine = {
  rfq_line_no: number;
  line_no: number;
  description: string;
  specification: string | null;
  quantity: string;
  unit_code: string | null;
  unit_price: string;
  discount_pct: string;
  tax_rate: string;
  amount: string;
};
export type OrderVersion = {
  version_no: number;
  status: string;
  delivery_address: string;
  delivery_terms: string | null;
  payment_terms: string | null;
  expected_delivery: string;
  notes: string | null;
  freight: string;
  net_total: string;
  tax_total: string;
  total: string;
  change_reason: string | null;
  edit_version: number;
  approvals: { status: string; reason: string | null }[];
  lines: OrderLine[];
};
export type OrderRow = { id: string; number: string; status: string; supplier_name: string; total: string; expected_delivery: string };
export type OrderDetail = OrderRow & {
  current_version: number;
  sent_version: number | null;
  differences: string[];
  email_problem: boolean;
  closed_reason: string | null;
  receipt_status: string;
  balances: Balance[];
  responses: { version_no: number; decision: string; note: string | null; answered_by: string | null; created_at: string }[];
  versions: OrderVersion[];
};
export type OrderDraft = {
  delivery_address: string;
  delivery_terms: string | null;
  payment_terms: string | null;
  expected_delivery: string;
  notes: string | null;
  freight: string;
  edit_version: number;
  lines: { line_no: number; quantity: string; unit_price: string; discount_pct: string; tax_rate: string }[];
};
export type PortalOrderItem = { id: string; number: string; status: string; sent_version: number; total: string; buyer_name: string };
export type PortalInvoice = {
  id: string; filename: string; submitted_at: string; state: "received" | "under_review" | "accepted" | "rejected";
  invoice_number: string | null; total: string | null; reason: string | null;
};
export type PortalOrder = PortalOrderItem & {
  invoices: PortalInvoice[];
  can_invoice: boolean;
  versions: Omit<OrderVersion, "approvals" | "edit_version">[];
  notices: Notice[];
  receipts: { rfq_line_no: number; description: string; unit_code: string | null; received: string; rejected: string }[];
};
export type Balance = {
  rfq_line_no: number; description: string; unit_code: string | null; ordered: string; received: string; balance: string;
  accepted: string; rejected: string; undecided: string;
};
export type ScheduleRow = { rfq_line_no: number; due_date: string; quantity: string };
export type Notice = {
  id: string; challan_number: string; dispatched_on: string; expected_on: string | null; transporter: string | null;
  notes: string | null; lines: { rfq_line_no: number; description: string; unit_code: string | null; quantity: string }[];
};
export type NoticeInput = {
  challan_number: string; dispatched_on: string; expected_on: string | null; transporter: string | null; notes: string | null;
  lines: { line_no: number; quantity: string }[];
};
export type ReceivableOrder = {
  id: string; number: string; supplier_name: string; receipt_status: string; expected_delivery: string;
  lines: Balance[]; schedule: ScheduleRow[]; notices: Notice[];
};
export type Receipt = {
  id: string; order_id: string; order_number: string; supplier_name: string; number: string; status: string; received_on: string;
  challan_number: string | null; notes: string | null; override_reason: string | null; reversal_reason: string | null;
  inspection_status: string;
  lines: { rfq_line_no: number; description: string; unit_code: string | null; quantity: string; accepted: string; rejected: string; undecided: string }[];
};
export type ReceiptInput = {
  order_id: string; received_on: string; challan_number: string | null; notes: string | null;
  lines: { rfq_line_no: number; quantity: string }[];
};
export type Inspection = {
  id: string; status: string; notes: string | null; inspected_at: string; reversal_reason: string | null;
  lines: { rfq_line_no: number; inspected: string; accepted: string; rejected: string; pending: string; rejection_reason: string | null }[];
};
export type StoredFile = { id: string; filename: string };

export const receiptApi = {
  orders: () => request<ReceivableOrder[]>("GET", "/receipts/orders"),
  list: (page: number) => request<Receipt[]>("GET", `/receipts${page > 1 ? `?page=${page}` : ""}`),
  get: (id: string) => request<Receipt>("GET", `/receipts/${id}`),
  create: (body: ReceiptInput) => request<Receipt>("POST", "/receipts", body),
  post: (id: string, override_reason: string | null) => request<Receipt>("POST", `/receipts/${id}/post`, { override_reason }),
  discard: (id: string) => request<Receipt>("POST", `/receipts/${id}/discard`),
  reverse: (id: string, reason: string) => request<Receipt>("POST", `/receipts/${id}/reverse`, { reason }),
  files: (id: string) => request<StoredFile[]>("GET", `/receipts/${id}/attachments`),
  removeFile: (id: string, fileId: string) => request<void>("DELETE", `/receipts/${id}/attachments/${fileId}`),
  // owner is "/receipts/{id}" or "/inspections/{id}"
  upload: (owner: string, files: File[]) => {
    const form = new FormData();
    files.forEach((file) => form.append("files", file));
    return request<QuoteUpload>("POST", `${owner}/attachments`, form).then((done) => {
      if (done.rejected.length) throw new Error(done.rejected.map((r) => `${r.filename}: ${r.reason}`).join("; "));
    });
  },
  fileLink: (owner: string, fileId: string) => request<{ url: string }>("GET", `${owner}/attachments/${fileId}/file`),
  inspections: (receiptId: string) => request<Inspection[]>("GET", `/inspections?receipt_id=${receiptId}`),
  inspectionFiles: (id: string) => request<StoredFile[]>("GET", `/inspections/${id}/attachments`),
  inspect: (body: object) => request<Inspection>("POST", "/inspections", body),
  reverseInspection: (id: string, reason: string) => request<Inspection>("POST", `/inspections/${id}/reverse`, { reason }),
};
export type OrderPolicy = { approve_every_order: boolean };

export const orderApi = {
  list: (status: string, page: number) => {
    const query = new URLSearchParams({ ...(status && { status }), ...(page > 1 && { page: String(page) }) }).toString();
    return request<OrderRow[]>("GET", `/purchase-orders${query && `?${query}`}`);
  },
  get: (id: string) => request<OrderDetail>("GET", `/purchase-orders/${id}`),
  fromAward: (awardId: string) => request<OrderDetail[]>("POST", `/purchase-orders/from-award/${awardId}`),
  saveDraft: (id: string, body: OrderDraft) => request<OrderDetail>("PUT", `/purchase-orders/${id}/draft`, body),
  submit: (id: string) => request<OrderDetail>("POST", `/purchase-orders/${id}/submit`),
  send: (id: string) => request<OrderDetail>("POST", `/purchase-orders/${id}/send`),
  revise: (id: string, reason: string) => request<OrderDetail>("POST", `/purchase-orders/${id}/revisions`, { reason }),
  discard: (id: string) => request<OrderDetail>("DELETE", `/purchase-orders/${id}/revisions`),
  cancel: (id: string, reason: string) => request<OrderDetail>("POST", `/purchase-orders/${id}/cancel`, { reason }),
  close: (id: string, reason: string) => request<OrderDetail>("POST", `/purchase-orders/${id}/close`, { reason }),
  pdf: (id: string, version: number) => request<{ url: string }>("GET", `/purchase-orders/${id}/pdf?version=${version}`),
  schedule: (id: string) => request<ScheduleRow[]>("GET", `/purchase-orders/${id}/schedule`),
  saveSchedule: (id: string, rows: ScheduleRow[]) => request<ScheduleRow[]>("PUT", `/purchase-orders/${id}/schedule`, { rows }),
  notices: (id: string) => request<Notice[]>("GET", `/purchase-orders/${id}/notices`),
  policy: () => request<OrderPolicy>("GET", "/settings/order-policy"),
  savePolicy: (policy: OrderPolicy) => request<OrderPolicy>("PUT", "/settings/order-policy", policy),
};

export type MatchItem = {
  id: string; type: string; line: number; message: string; team: string; status: string; acceptable: boolean; can_accept: boolean;
  fingerprint: string; decided_note: string | null; created_at: string; order_number: string; supplier_name: string;
  invoice_number: string | null; document_id: string | null; filename: string | null;
};
export type MatchItemDetail = MatchItem & {
  notes: { id: string; kind: string; note: string; filename: string | null; by: string | null; at: string }[];
};
export type MatchRule = { mode: string; quantity_pct: string; price_pct: string };
export type MatchPolicy = MatchRule & { version?: number; amount: string; categories: (MatchRule & { category_id: string })[] };

export const matchApi = {
  again: (documentId: string) => request<DocumentDetail>("POST", `/documents/${documentId}/match`),
  explain: (documentId: string) => request<DocumentDetail>("POST", `/documents/${documentId}/match/explanation`),
  queue: (all: boolean) => request<MatchItem[]>("GET", `/exceptions${all ? "?all=true" : ""}`),
  exception: (id: string) => request<MatchItemDetail>("GET", `/exceptions/${id}`),
  note: (id: string, note: string, file?: File) => {
    const form = new FormData();
    form.append("note", note);
    if (file) form.append("file", file);
    return request<MatchItemDetail>("POST", `/exceptions/${id}/notes`, form);
  },
  noteFile: (id: string, noteId: string) => request<{ url: string }>("GET", `/exceptions/${id}/notes/${noteId}/file`),
  assign: (id: string, team: string) => request<MatchItemDetail>("POST", `/exceptions/${id}/assign`, { team }),
  accept: (id: string, body: { note: string; fingerprint: string }) => request<MatchItemDetail>("POST", `/exceptions/${id}/accept`, body),
  policy: () => request<MatchPolicy>("GET", "/settings/match-policy"),
  savePolicy: (policy: MatchPolicy) => request<MatchPolicy>("PUT", "/settings/match-policy", policy),
};
