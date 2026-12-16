export type Organization = { id: string; name: string; role: string };
export type Me = {
  user: { id: string; email: string; full_name: string };
  active_tenant_id: string | null;
  organizations: Organization[];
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
    response = await fetch(`/api${path}`, {
      method,
      headers: body === undefined ? undefined : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "Could not reach the server.");
  }
  if (response.status === 204) return undefined as T;
  const data = await response.json().catch(() => null);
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
