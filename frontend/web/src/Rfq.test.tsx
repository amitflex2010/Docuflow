import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test, vi } from "vitest";
import App from "./App";

type Reply = { status: number; body?: unknown };

function fakeApi(routes: Record<string, () => Reply>) {
  const calls: { key: string; body: unknown }[] = [];
  routes = { "GET /api/v1/documents": () => ({ status: 200, body: [] }), ...routes };
  vi.stubGlobal("fetch", async (path: string, init: RequestInit = {}) => {
    const key = `${init.method ?? "GET"} ${path}`;
    calls.push({ key, body: init.body ? JSON.parse(init.body as string) : undefined });
    const reply = routes[key]?.() ?? { status: 404, body: { detail: `no route ${key}` } };
    return new Response(reply.status === 204 ? null : JSON.stringify(reply.body), { status: reply.status });
  });
  return calls;
}

afterEach(() => window.history.pushState({}, "", "/"));

const me = (permissions: string[]) => ({
  status: 200,
  body: {
    user: { id: "u1", email: "a@x.com", full_name: "Asha" },
    active_tenant_id: "t1",
    organizations: [{ id: "t1", name: "Asha Traders", roles: ["purchase_manager"] }],
    permissions,
  },
});
const BUYER = ["documents.read", "requisitions.read_all", "rfqs.read", "rfqs.manage", "suppliers.read"];
const requisition = (status = "approved") => ({
  id: "r1", number: "PR-2026-27-0001", title: "Steel for line 2", requester_id: "u2", department_id: "d1", cost_centre_id: null,
  needed_by: "2027-01-10", priority: "normal", justification: null, status, version: 3, total_estimate: "5550.00",
  lines: [
    { line_no: 1, item_id: null, description: "Steel rod", quantity: "100.0000", unit_id: "un1", estimated_unit_price: "55.50", specification: null },
    { line_no: 2, item_id: null, description: "Bolts", quantity: "40.0000", unit_id: "un1", estimated_unit_price: null, specification: null },
  ],
});
const rfq = (status = "draft", extra = {}) => ({
  id: "q1", number: status === "draft" ? null : "RFQ-2026-27-0001", requisition_id: "r1", title: "Steel for line 2",
  specification: null, delivery_terms: null, payment_terms: null, deadline: "2027-01-10T04:30:00Z", status, version: 1,
  published_at: null, closed_at: null,
  lines: [{ line_no: 1, source_line_no: 1, item_id: null, description: "Steel rod", quantity: "100.0000", unit_id: "un1", unit_code: "KG", specification: null }],
  invitations: [], ...extra,
});
const supplier = (id: string, name: string, email: string) => ({
  id, name, status: "active", gstin: null, contacts: [{ id: `c-${id}`, name: "Ravi", email, phone: null, is_primary: true }],
});
const supplierRoutes = {
  "GET /api/v1/suppliers": () => ({ status: 200, body: [supplier("s1", "Acme Steels", "a@acme.example"), supplier("s2", "Bharat Metals", "b@bharat.example")] }),
};
const lookups = {
  "GET /api/v1/departments": () => ({ status: 200, body: [] }),
  "GET /api/v1/units": () => ({ status: 200, body: [{ id: "un1", code: "KG", name: "Kilogram" }] }),
  "GET /api/v1/cost-centres": () => ({ status: 200, body: [] }),
  "GET /api/v1/items": () => ({ status: 200, body: [] }),
  "GET /api/v1/requisitions/r1/comments": () => ({ status: 200, body: [] }),
  "GET /api/v1/requisitions/r1/approval": () => ({ status: 200, body: [] }),
};

test("the RFQs tab needs rfqs.read", async () => {
  fakeApi({ "GET /api/v1/auth/me": () => me(["documents.read"]) });
  render(<App />);
  await screen.findByRole("button", { name: "Documents" });
  expect(screen.queryByRole("button", { name: "RFQs" })).toBeNull();
});

test("Create RFQ is not offered on a requisition that is not approved", async () => {
  fakeApi({
    "GET /api/v1/auth/me": () => me(BUYER),
    "GET /api/v1/requisitions": () => ({ status: 200, body: [requisition("submitted")] }),
    ...lookups,
  });
  const user = userEvent.setup();
  render(<App />);
  await user.click(await screen.findByRole("button", { name: "Requisitions" }));
  await user.click(await screen.findByRole("button", { name: /Steel for line 2/ }));
  await screen.findByText(/PR-2026-27-0001/);
  expect(screen.queryByRole("button", { name: "Create RFQ" })).toBeNull();
});

test("a buyer without rfqs.manage sees no Create RFQ on an approved requisition", async () => {
  fakeApi({
    "GET /api/v1/auth/me": () => me(["requisitions.read_all", "rfqs.read"]),
    "GET /api/v1/requisitions": () => ({ status: 200, body: [requisition()] }),
    ...lookups,
  });
  const user = userEvent.setup();
  render(<App />);
  await user.click(await screen.findByRole("button", { name: "Requisitions" }));
  await user.click(await screen.findByRole("button", { name: /Steel for line 2/ }));
  await screen.findByText(/PR-2026-27-0001/);
  expect(screen.queryByRole("button", { name: "Create RFQ" })).toBeNull();
});

test("a buyer creates an RFQ from an approved requisition, picks lines and suppliers, and publishes", async () => {
  let current = rfq("draft");
  const calls = fakeApi({
    "GET /api/v1/auth/me": () => me(BUYER),
    "GET /api/v1/requisitions": () => ({ status: 200, body: [requisition()] }),
    "GET /api/v1/rfqs": () => ({ status: 200, body: [current] }),
    "GET /api/v1/rfqs/q1": () => ({ status: 200, body: current }),
    "POST /api/v1/requisitions/r1/rfqs": () => ({ status: 201, body: current }),
    "PUT /api/v1/rfqs/q1/invitations": () => {
      current = rfq("draft", {
        invitations: [{ id: "i1", supplier_id: "s1", supplier_name: "Acme Steels", contact_id: "c-s1", contact_email: "a@acme.example", status: "invited", invited_at: null, viewed_at: null, reminded_at: null }],
      });
      return { status: 200, body: current };
    },
    "POST /api/v1/rfqs/q1/publish": () => {
      current = rfq("published", { invitations: current.invitations });
      return { status: 200, body: current };
    },
    ...supplierRoutes,
    ...lookups,
  });
  const user = userEvent.setup();
  render(<App />);
  await user.click(await screen.findByRole("button", { name: "Requisitions" }));
  await user.click(await screen.findByRole("button", { name: /Steel for line 2/ }));
  await user.click(await screen.findByRole("button", { name: "Create RFQ" }));
  await user.clear(screen.getByLabelText("Title"));
  await user.type(screen.getByLabelText("Title"), "Steel for line 2");
  await user.type(screen.getByLabelText("Deadline"), "2027-01-10T10:00");
  await user.type(screen.getByLabelText("Delivery terms"), "Within 30 days");
  await user.click(screen.getByLabelText("Line 2: Bolts")); // untick: only line 1 is asked about
  await user.click(await screen.findByLabelText("Supplier: Acme Steels"));
  await user.click(screen.getByRole("button", { name: "Save draft" }));
  expect(await screen.findByRole("button", { name: "Publish" })).toBeTruthy();
  expect(calls.find((c) => c.key === "POST /api/v1/requisitions/r1/rfqs")?.body).toEqual({
    title: "Steel for line 2",
    specification: null,
    delivery_terms: "Within 30 days",
    payment_terms: null,
    deadline: new Date("2027-01-10T10:00").toISOString(),
    line_nos: [1],
  });
  expect(calls.find((c) => c.key === "PUT /api/v1/rfqs/q1/invitations")?.body).toEqual({
    suppliers: [{ supplier_id: "s1", contact_id: "c-s1" }],
  });
  await user.click(screen.getByRole("button", { name: "Publish" }));
  expect(await screen.findByText(/RFQ-2026-27-0001/)).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Publish" })).toBeNull();
});

test("a publish error is shown and the RFQ stays a draft", async () => {
  fakeApi({
    "GET /api/v1/auth/me": () => me(BUYER),
    "GET /api/v1/rfqs": () => ({ status: 200, body: [rfq("draft")] }),
    "GET /api/v1/rfqs/q1": () => ({ status: 200, body: rfq("draft") }),
    "POST /api/v1/rfqs/q1/publish": () => ({ status: 422, body: { detail: "Invite at least one supplier." } }),
    ...supplierRoutes,
    ...lookups,
  });
  const user = userEvent.setup();
  render(<App />);
  await user.click(await screen.findByRole("button", { name: "RFQs" }));
  await user.click(await screen.findByRole("button", { name: /Steel for line 2/ }));
  await user.click(await screen.findByRole("button", { name: "Publish" }));
  expect((await screen.findByRole("alert")).textContent).toBe("Invite at least one supplier.");
  expect(screen.getByRole("button", { name: "Publish" })).toBeTruthy();
});

test("a published RFQ can be closed, and a draft or published one cancelled", async () => {
  let current = rfq("published");
  const calls = fakeApi({
    "GET /api/v1/auth/me": () => me(BUYER),
    "GET /api/v1/rfqs": () => ({ status: 200, body: [current] }),
    "GET /api/v1/rfqs/q1": () => ({ status: 200, body: current }),
    "POST /api/v1/rfqs/q1/close": () => {
      current = rfq("closed");
      return { status: 200, body: current };
    },
    ...supplierRoutes,
    ...lookups,
  });
  const user = userEvent.setup();
  render(<App />);
  await user.click(await screen.findByRole("button", { name: "RFQs" }));
  await user.click(await screen.findByRole("button", { name: /Steel for line 2/ }));
  expect(await screen.findByRole("button", { name: "Cancel RFQ" })).toBeTruthy();
  await user.click(screen.getByRole("button", { name: "Close RFQ" }));
  await waitFor(() => expect(screen.queryByRole("button", { name: "Close RFQ" })).toBeNull());
  expect(screen.queryByRole("button", { name: "Cancel RFQ" })).toBeNull();
  expect(calls.some((c) => c.key === "POST /api/v1/rfqs/q1/close")).toBe(true);
});

test("a supplier follows its link, chooses a name and password, and lands on its list", async () => {
  window.history.pushState({}, "", "/portal/accept?token=abcdefghijk1234");
  let signedIn = false;
  const calls = fakeApi({
    "POST /api/v1/portal/accept": () => {
      signedIn = true;
      return { status: 201, body: { email: "a@acme.example", full_name: "Ravi", supplier_name: "", buyer_name: "" } };
    },
    "GET /api/v1/portal/me": () => (!signedIn ? { status: 401, body: { detail: "Sign in to continue." } } : { status: 200, body: { email: "a@acme.example", full_name: "Ravi", supplier_name: "Acme Steels", buyer_name: "Asha Traders" } }),
    "GET /api/v1/portal/rfqs": () => ({
      status: 200,
      body: [{ id: "q1", number: "RFQ-2026-27-0001", title: "Steel for line 2", status: "published", deadline: "2027-01-10T04:30:00Z", accepting: true, invitation_status: "invited", buyer_name: "Asha Traders" }],
    }),
  });
  const user = userEvent.setup();
  render(<App />);
  await user.type(await screen.findByLabelText("Your name"), "Ravi");
  await user.type(screen.getByLabelText("Choose a password"), "correct horse battery");
  await user.click(screen.getByRole("button", { name: "Create account" }));
  expect(await screen.findByText(/RFQ-2026-27-0001/)).toBeTruthy();
  expect(screen.getByText(/Steel for line 2/)).toBeTruthy();
  expect(screen.getByText(/open/i)).toBeTruthy();
  expect(calls.find((c) => c.key === "POST /api/v1/portal/accept")?.body).toEqual({
    token: "abcdefghijk1234", full_name: "Ravi", password: "correct horse battery",
  });
});

test("a closed RFQ shows closed and offers no submit action", async () => {
  window.history.pushState({}, "", "/portal");
  fakeApi({
    "GET /api/v1/portal/me": () => ({ status: 200, body: { email: "a@acme.example", full_name: "Ravi", supplier_name: "Acme Steels", buyer_name: "Asha Traders" } }),
    "GET /api/v1/portal/rfqs": () => ({
      status: 200,
      body: [{ id: "q1", number: "RFQ-2026-27-0001", title: "Steel for line 2", status: "closed", deadline: "2026-01-10T04:30:00Z", accepting: false, invitation_status: "viewed", buyer_name: "Asha Traders" }],
    }),
    "GET /api/v1/portal/rfqs/q1": () => ({
      status: 200,
      body: {
        id: "q1", number: "RFQ-2026-27-0001", title: "Steel for line 2", status: "closed", deadline: "2026-01-10T04:30:00Z", accepting: false,
        invitation_status: "viewed", buyer_name: "Asha Traders", supplier_name: "Acme Steels", specification: null, delivery_terms: null, payment_terms: null,
        lines: [{ line_no: 1, description: "Steel rod", quantity: "100.0000", unit_code: "KG", specification: null }], attachments: [],
      },
    }),
  });
  const user = userEvent.setup();
  render(<App />);
  await user.click(await screen.findByRole("button", { name: /Steel for line 2/ }));
  expect(await screen.findByText("Steel rod", { exact: false })).toBeTruthy();
  expect(screen.getAllByText(/closed/i).length).toBeGreaterThan(0);
  expect(screen.queryByRole("button", { name: /submit|quote|respond/i })).toBeNull();
});

test("a failed supplier sign-in shows one generic message", async () => {
  window.history.pushState({}, "", "/portal");
  fakeApi({
    "GET /api/v1/portal/me": () => ({ status: 401, body: { detail: "Sign in to continue." } }),
    "POST /api/v1/portal/login": () => ({ status: 401, body: { detail: "Email or password is incorrect." } }),
  });
  const user = userEvent.setup();
  render(<App />);
  await user.type(await screen.findByLabelText("Email"), "a@acme.example");
  await user.type(screen.getByLabelText("Password"), "wrong password!");
  await user.click(screen.getByRole("button", { name: "Sign in" }));
  expect((await screen.findByRole("alert")).textContent).toBe("Email or password is incorrect.");
});

test("editing a draft sends its terms back instead of erasing them", async () => {
  const draft = rfq("draft", { specification: "Grade 60", delivery_terms: "Within 30 days", payment_terms: "Net 45" });
  const calls = fakeApi({
    "GET /api/v1/auth/me": () => me(BUYER),
    "GET /api/v1/rfqs": () => ({ status: 200, body: [draft] }),
    "GET /api/v1/rfqs/q1": () => ({ status: 200, body: draft }),
    "PUT /api/v1/rfqs/q1": () => ({ status: 200, body: draft }),
    "PUT /api/v1/rfqs/q1/invitations": () => ({ status: 200, body: draft }),
    ...supplierRoutes,
    ...lookups,
  });
  const user = userEvent.setup();
  render(<App />);
  await user.click(await screen.findByRole("button", { name: "RFQs" }));
  await user.click(await screen.findByRole("button", { name: /Steel for line 2/ }));
  await user.click(await screen.findByRole("button", { name: "Edit" }));
  expect((screen.getByLabelText("Delivery terms") as HTMLInputElement).value).toBe("Within 30 days");
  await user.click(screen.getByRole("button", { name: "Save draft" }));
  await screen.findByRole("button", { name: "Publish" });
  expect(calls.find((c) => c.key === "PUT /api/v1/rfqs/q1")?.body).toMatchObject({
    specification: "Grade 60", delivery_terms: "Within 30 days", payment_terms: "Net 45", version: 1,
  });
});
