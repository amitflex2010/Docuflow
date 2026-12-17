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
