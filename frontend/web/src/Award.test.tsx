import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test, vi } from "vitest";
import App from "./App";

type Reply = { status: number; body?: unknown };

function fakeApi(routes: Record<string, () => Reply>) {
  const calls: { key: string; body: any }[] = [];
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
const BUYER = ["rfqs.read", "rfqs.manage", "awards.recommend"];
const AUDITOR = ["rfqs.read"];

const rfq = (status: string) => ({
  id: "q1", number: "RFQ-1", requisition_id: "r1", title: "Steel for line 2", specification: null, delivery_terms: null,
  payment_terms: null, deadline: "2027-01-10T04:30:00Z", status, version: 1, published_at: null, closed_at: null,
  lines: [{ line_no: 1, source_line_no: 1, item_id: null, description: "Steel rod", quantity: "100.0000", unit_id: "un1", unit_code: "KG", specification: null }],
  invitations: [],
});
const offer = (price: string, amount: string, lowest: boolean) => ({
  quantity: "100.0000", unit_code: "KG", unit_price: price, discount_pct: "0", tax_rate: "18", net: amount, tax: "0", amount,
  delivery_days: null, spec_response: null, no_bid: false, lowest,
});
const quote = (id: string, name: string, extra = {}) => ({
  supplier_id: id, supplier_name: name, version_id: `v-${id}`, version_no: 1, net_total: "5000.00", tax_total: "900.00", freight: "50",
  landed_total: id === "s1" ? "5950.00" : "7000.00", delivery_days: 5, warranty_months: 12, payment_terms: "Net 30",
  valid_until: "2099-01-01", notes: null, full_coverage: true, expired: false, flags: [], scores: { price: id === "s1" ? "100.00" : "85.00", manual_1: "80.00" },
  total: id === "s1" ? "98.00" : "89.00", rank: id === "s1" ? 1 : 2, manual_notes: {}, ...extra,
});
const comparison = (quotes = [quote("s1", "Acme Steels"), quote("s2", "Bharat Metals")]) => ({
  lines: [{
    line_no: 1, description: "Steel rod", requested_quantity: "100.0000", unit_code: "KG", specification: null,
    last_awarded: { unit_price: "54.0000", awarded_at: "2026-10-01T00:00:00Z" },
    offers: { s1: offer("59.00", "5900.00", true), s2: offer("69.00", "6900.00", false) },
  }],
  quotes,
  criteria: [{ key: "price", name: "Price", kind: "price", weight: 90 }, { key: "manual_1", name: "Terms", kind: "manual", weight: 10 }],
  terms: { delivery_terms: null, payment_terms: null, needed_by: null },
});

const rfqRoutes = (status: string, extra: Record<string, () => Reply> = {}, permissions = BUYER) => ({
  "GET /api/v1/auth/me": () => me(permissions),
  "GET /api/v1/rfqs": () => ({ status: 200, body: [rfq(status)] }),
  "GET /api/v1/rfqs/q1/quotes": () => ({ status: 200, body: { sealed: false, submitted_count: 0, quotes: [] } }),
  "GET /api/v1/rfqs/q1/clarifications": () => ({ status: 200, body: [] }),
  "GET /api/v1/rfqs/q1/comparison": () => ({ status: 200, body: comparison() }),
  "GET /api/v1/rfqs/q1/awards": () => ({ status: 200, body: [] }),
  "GET /api/v1/rfqs/q1/evaluation/explanation": () => ({ status: 200, body: null }),
  ...extra,
});

async function openRfq() {
  const user = userEvent.setup();
  render(<App />);
  await user.click(await screen.findByRole("button", { name: "RFQs" }));
  await user.click(await screen.findByRole("button", { name: /Steel for line 2/ }));
  return user;
}

test("quotes are compared side by side, with flags and weights in words", async () => {
  const partial = quote("s2", "Bharat Metals", {
    full_coverage: false, total: null, rank: null, flags: [{ code: "no_bid", line_no: 2, message: "Line 2: no bid." }],
  });
  fakeApi(rfqRoutes("closed", { "GET /api/v1/rfqs/q1/comparison": () => ({ status: 200, body: comparison([quote("s1", "Acme Steels"), partial]) }) }));
  await openRfq();
  const table = await screen.findByRole("table", { name: "Comparison" });
  expect(within(table).getByRole("columnheader", { name: /Acme Steels/ })).toBeTruthy();
  expect(within(table).getByRole("columnheader", { name: /Bharat Metals/ })).toBeTruthy();
  expect(within(table).getByText("5950.00")).toBeTruthy();
  expect(within(table).getByText(/lowest/)).toBeTruthy();
  expect(within(table).getByText("Line 2: no bid.")).toBeTruthy();
  expect(within(table).getByText("Not ranked")).toBeTruthy();
  expect(within(table).getByRole("rowheader", { name: /Price \(90\)/ })).toBeTruthy();
  expect(screen.getByText(/Last awarded at 54/)).toBeTruthy();
});

test("the buyer starts an evaluation", async () => {
  const calls = fakeApi(rfqRoutes("closed", { "POST /api/v1/rfqs/q1/evaluation": () => ({ status: 200, body: rfq("evaluation") }) }));
  const user = await openRfq();
  await user.click(await screen.findByRole("button", { name: "Start evaluation" }));
  expect(await screen.findByRole("button", { name: "Reopen evaluation" })).toBeTruthy();
  expect(calls.some((c) => c.key === "POST /api/v1/rfqs/q1/evaluation")).toBe(true);
});

test("a manual score is saved and the comparison reloaded", async () => {
  const calls = fakeApi(rfqRoutes("evaluation", { "PUT /api/v1/rfqs/q1/evaluation/scores": () => ({ status: 204 }) }));
  const user = await openRfq();
  const input = await screen.findByLabelText("Terms score for Acme Steels");
  fireEvent.change(input, { target: { value: "70" } });
  const before = calls.filter((c) => c.key === "GET /api/v1/rfqs/q1/comparison").length;
  await user.click(screen.getByRole("button", { name: "Save Terms score for Acme Steels" }));
  await waitFor(() => expect(calls.filter((c) => c.key === "GET /api/v1/rfqs/q1/comparison").length).toBeGreaterThan(before));
  expect(calls.find((c) => c.key.startsWith("PUT"))?.body).toEqual({ supplier_id: "s1", key: "manual_1", score: 70, note: null });
});

test("a recommendation asks for an override reason only when the top score is passed over", async () => {
  const calls = fakeApi(rfqRoutes("evaluation", { "POST /api/v1/rfqs/q1/recommend-award": () => ({ status: 201, body: {} }) }));
  const user = await openRfq();
  const pick = await screen.findByLabelText("Supplier for line 1");
  await user.selectOptions(pick, "s1");
  expect(screen.queryByLabelText("Why not the highest score?")).toBeNull();
  await user.selectOptions(pick, "s2");
  await user.type(screen.getByLabelText("Why not the highest score?"), "Stock on hand");
  await user.type(screen.getByLabelText("Justification"), "Urgent");
  await user.click(screen.getByRole("button", { name: "Recommend award" }));
  await waitFor(() => expect(calls.some((c) => c.key === "POST /api/v1/rfqs/q1/recommend-award")).toBe(true));
  expect(calls.find((c) => c.key === "POST /api/v1/rfqs/q1/recommend-award")?.body).toEqual({
    lines: [{ line_no: 1, supplier_id: "s2" }], justification: "Urgent", override_reason: "Stock on hand",
  });
});

const award = (status = "pending") => ({
  id: "a1", status, justification: "Lowest landed cost", override_reason: null, total: "5950.00", required_permission: "awards.approve",
  recommended_by: "u2", decided_by: null, decided_at: null, decision_reason: null, created_at: "2026-12-18T00:00:00Z",
  lines: [{ line_no: 1, supplier_id: "s1", supplier_name: "Acme Steels", quantity: "100.0000", unit_code: "KG", unit_price: "59.00", amount: "5900.00" }],
});

test("a waiting award is shown and nothing else can be changed", async () => {
  fakeApi(rfqRoutes("evaluation", { "GET /api/v1/rfqs/q1/awards": () => ({ status: 200, body: [award()] }) }));
  await openRfq();
  expect(await screen.findByText(/waiting for approval/i)).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Recommend award" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Reopen evaluation" })).toBeNull();
  expect(screen.queryByLabelText("Terms score for Acme Steels")).toBeNull();
});

test("an auditor sees the comparison and no actions", async () => {
  fakeApi(rfqRoutes("evaluation", {}, AUDITOR));
  await openRfq();
  await screen.findByRole("table", { name: "Comparison" });
  for (const name of ["Reopen evaluation", "Recommend award", "Explain the trade-offs"]) {
    expect(screen.queryByRole("button", { name })).toBeNull();
  }
  expect(screen.queryByLabelText("Terms score for Acme Steels")).toBeNull();
});

test("the explanation shows what each statement rests on and says when it is out of date", async () => {
  fakeApi(
    rfqRoutes("evaluation", {
      "GET /api/v1/rfqs/q1/evaluation/explanation": () => ({
        status: 200,
        body: {
          status: "ready", error: null, dropped: 1, created_at: "2026-12-18T00:00:00Z", stale: true,
          statements: [{ text: "Acme Steels costs 5950.00 landed.", cites: [{ field: "Acme Steels: landed total", value: "5950.00" }] }],
        },
      }),
    }),
  );
  await openRfq();
  expect(await screen.findByText("Acme Steels costs 5950.00 landed.")).toBeTruthy();
  expect(screen.getByText(/Acme Steels: landed total = 5950.00/)).toBeTruthy();
  expect(screen.getByText(/out of date/i)).toBeTruthy();
  expect(screen.getByText(/1 statement could not be checked/i)).toBeTruthy();
});

test("notes still being written can be asked for again", async () => {
  const stuck = { status: "processing", error: null, dropped: 0, stale: false, created_at: "2026-12-18T00:00:00Z", statements: [] };
  const calls = fakeApi(
    rfqRoutes("evaluation", {
      "GET /api/v1/rfqs/q1/evaluation/explanation": () => ({ status: 200, body: stuck }),
      "POST /api/v1/rfqs/q1/evaluation/explanation": () => ({ status: 202, body: null }),
    }),
  );
  const user = await openRfq();
  await user.click(await screen.findByRole("button", { name: "Ask again" }));
  await waitFor(() => expect(calls.some((c) => c.key === "POST /api/v1/rfqs/q1/evaluation/explanation")).toBe(true));
});

test("the approval inbox shows what an award is for and decides it", async () => {
  const item = { task_id: "k9", object_type: "award", object_id: "a1", rfq_id: "q1", number: "RFQ-1", title: "Steel for line 2", total_estimate: "5950.00", needed_by: null };
  let items = [item];
  const calls = fakeApi({
    "GET /api/v1/auth/me": () => me(["approvals.read", "rfqs.read"]),
    "GET /api/v1/approvals/inbox": () => ({ status: 200, body: items }),
    "GET /api/v1/rfqs/q1/awards": () => ({ status: 200, body: [award()] }),
    "POST /api/v1/approvals/tasks/k9/approve": () => {
      items = [];
      return { status: 200, body: {} };
    },
  });
  const user = userEvent.setup();
  render(<App />);
  await user.click(await screen.findByRole("button", { name: "Approvals" }));
  expect(await screen.findByText(/Supplier award/)).toBeTruthy();
  expect(await screen.findByText(/Acme Steels/)).toBeTruthy();
  expect(screen.getByText(/Lowest landed cost/)).toBeTruthy();
  await user.click(screen.getByRole("button", { name: "Approve" }));
  expect(await screen.findByText("Nothing is waiting for you.")).toBeTruthy();
  expect(calls.some((c) => c.key === "POST /api/v1/approvals/tasks/k9/approve")).toBe(true);
});

test("an owner sets the criteria and the approval policy", async () => {
  const calls = fakeApi({
    "GET /api/v1/auth/me": () => me(["members.read", "settings.manage", "rfqs.read", "masters.read"]),
    "GET /api/v1/members": () => ({ status: 200, body: [] }),
    "GET /api/v1/settings": () => ({ status: 200, body: { name: "Asha Traders", gstin: null, address: null, timezone: "Asia/Kolkata", financial_year_start_month: 4 } }),
    "GET /api/v1/settings/evaluation-criteria": () => ({ status: 200, body: [{ key: "price", name: "Price", kind: "price", weight: 100 }] }),
    "GET /api/v1/settings/award-policy": () => ({ status: 200, body: { high_value_threshold: "500000.00", high_value_category_ids: [], notify_unsuccessful: true } }),
    "GET /api/v1/item-categories": () => ({ status: 200, body: [{ id: "c1", name: "Critical" }] }),
    "PUT /api/v1/settings/evaluation-criteria": () => ({ status: 200, body: [] }),
    "PUT /api/v1/settings/award-policy": () => ({ status: 200, body: { high_value_threshold: "100.00", high_value_category_ids: ["c1"], notify_unsuccessful: false } }),
  });
  const user = userEvent.setup();
  render(<App />);
  await user.click(await screen.findByRole("button", { name: "Settings" }));
  const weight = await screen.findByLabelText("Weight 1");
  fireEvent.change(weight, { target: { value: "60" } });
  await user.click(screen.getByRole("button", { name: "Add criterion" }));
  await user.type(screen.getByLabelText("Criterion name 2"), "Terms");
  fireEvent.change(screen.getByLabelText("Weight 2"), { target: { value: "40" } });
  await user.click(screen.getByRole("button", { name: "Save criteria" }));
  await waitFor(() => expect(calls.some((c) => c.key === "PUT /api/v1/settings/evaluation-criteria")).toBe(true));
  expect(calls.find((c) => c.key === "PUT /api/v1/settings/evaluation-criteria")?.body).toEqual({
    criteria: [{ name: "Price", kind: "price", weight: 60 }, { name: "Terms", kind: "manual", weight: 40 }],
  });
  fireEvent.change(screen.getByLabelText("High value above (INR)"), { target: { value: "100" } });
  await user.click(screen.getByLabelText("Critical"));
  await user.click(screen.getByLabelText("Tell suppliers who were not selected"));
  await user.click(screen.getByRole("button", { name: "Save approval policy" }));
  await waitFor(() => expect(calls.some((c) => c.key === "PUT /api/v1/settings/award-policy")).toBe(true));
  expect(calls.find((c) => c.key === "PUT /api/v1/settings/award-policy")?.body).toEqual({
    high_value_threshold: "100", high_value_category_ids: ["c1"], notify_unsuccessful: false,
  });
});

test("a supplier is told its own outcome", async () => {
  window.history.pushState({}, "", "/portal");
  const item = { id: "q1", number: "RFQ-1", title: "Steel for line 2", status: "closed", deadline: null, accepting: false, invitation_status: "responded", outcome: "not_selected", buyer_name: "Asha Traders" };
  fakeApi({
    "GET /api/v1/portal/me": () => ({ status: 200, body: { supplier_name: "Acme", buyer_name: "Asha Traders", email: "r@acme.example", full_name: "Ravi" } }),
    "GET /api/v1/portal/rfqs": () => ({ status: 200, body: [item] }),
    "GET /api/v1/portal/rfqs/q1": () => ({ status: 200, body: { ...item, supplier_name: "Acme", specification: null, delivery_terms: null, payment_terms: null, lines: [], attachments: [] } }),
    "GET /api/v1/portal/rfqs/q1/quote": () => ({ status: 200, body: { can_edit: false, versions: [] } }),
    "GET /api/v1/portal/rfqs/q1/clarifications": () => ({ status: 200, body: [] }),
  });
  const user = userEvent.setup();
  render(<App />);
  await user.click(await screen.findByRole("button", { name: /Steel for line 2/ }));
  expect(await screen.findByText("Your quotation was not selected.")).toBeTruthy();
});
