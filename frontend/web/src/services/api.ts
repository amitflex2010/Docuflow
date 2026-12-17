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
  id: string;
  filename: string;
  status: string;
  page_count: number | null;
  error: string | null;
  created_at: string;
};
export type Job = { id: string; status: string; attempts: number; error: string | null; created_at: string };
export type Item = {
  line_number: number;
  description: string | null;
  quantity: string | null;
  unit_price: string | null;
  line_total: string | null;
};
export type Invoice = { items: Item[] } & Record<string, unknown>;
export type DocumentDetail = { document: DocumentRow; jobs: Job[]; invoice: Invoice | null };
export type UploadResult = { documents: DocumentRow[]; rejected: { filename: string; reason: string }[] };

export const documentsApi = {
  list: () => request<DocumentRow[]>("GET", "/documents"),
  get: (id: string) => request<DocumentDetail>("GET", `/documents/${id}`),
  fileLink: (id: string) => request<{ url: string }>("GET", `/documents/${id}/file`),
  retry: (id: string) => request<void>("POST", `/documents/${id}/retry`),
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
  requisition_id: string;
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
};

export type PortalMe = { email: string; full_name: string; supplier_name: string; buyer_name: string };
export type PortalRfqItem = {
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
};
