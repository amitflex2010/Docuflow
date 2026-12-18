import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test, vi } from "vitest";
import App from "./App";

type Reply = { status: number; body?: unknown };

function fakeApi(routes: Record<string, () => Reply>) {
  const calls: { key: string; body: any }[] = [];
  vi.stubGlobal("fetch", async (path: string, init: RequestInit = {}) => {
    const key = `${init.method ?? "GET"} ${path}`;
    calls.push({ key, body: init.body ? JSON.parse(init.body as string) : undefined });
    const reply = routes[key]?.() ?? { status: 404, body: { detail: `no route ${key}` } };
    return new Response(reply.status === 204 ? null : JSON.stringify(reply.body), { status: reply.status });
  });
  return calls;
}

afterEach(() => window.history.pushState({}, "", "/"));

const ok = (body: unknown) => () => ({ status: 200, body });
const me = (permissions: string[]) =>
  ok({
    user: { id: "u1", email: "a@x.com", full_name: "Asha" },
    active_tenant_id: "t1",
    organizations: [{ id: "t1", name: "Asha Traders", roles: ["purchase_manager"] }],
    permissions,
  });
const MANAGER = ["purchase_orders.read", "purchase_orders.manage", "purchase_orders.approve"];
const AUDITOR = ["purchase_orders.read"];

const version = (status: string, extra = {}) => ({
  version_no: 1, status, delivery_address: "Plot 4, Pune", delivery_terms: "Ex works", payment_terms: "Net 30",
  expected_delivery: "2026-12-23", notes: null, freight: "500.00", net_total: "4995.00", tax_total: "899.10", total: "6394.10",
  change_reason: null, edit_version: 1, sent_at: null, approvals: [],
  lines: [{ line_no: 1, rfq_line_no: 1, description: "Steel rod", specification: "12mm TMT", quantity: "100.0000", unit_code: "KG",
    unit_price: "55.5000", discount_pct: "10.0000", tax_rate: "18.0000", amount: "5894.10" }],
  ...extra,
});
const order = (status: string, extra: Record<string, unknown> = {}) => ({
  id: "p1", number: "PO-2627-0001", status, rfq_id: "q1", award_id: "a1", supplier_id: "s1", supplier_name: "Acme Steels",
  current_version: 1, sent_version: null, acknowledged_version: null, total: "6394.10", expected_delivery: "2026-12-23",
  created_at: "2026-12-18T05:00:00Z", differences: [], email_problem: false, responses: [], closed_reason: null, receipt_status: "none", balances: [],
  versions: [version(status === "sent" || status === "acknowledged" ? "sent" : "draft")], ...extra,
});

const routes = (found: ReturnType<typeof order>, permissions = MANAGER, extra: Record<string, () => Reply> = {}) => ({
  "GET /api/v1/auth/me": me(permissions),
  "GET /api/v1/purchase-orders": ok([found]),
  "GET /api/v1/purchase-orders/p1": ok(found),
  "GET /api/v1/purchase-orders/p1/schedule": ok([]),
  "GET /api/v1/purchase-orders/p1/notices": ok([]),
  ...extra,
});

async function openOrder() {
  const user = userEvent.setup();
  render(<App />);
  await user.click(await screen.findByRole("button", { name: "Orders" }));
  await user.click(await screen.findByRole("button", { name: "PO-2627-0001" }));
  return user;
}

test("orders are listed with where they stand, and can be filtered", async () => {
  const calls = fakeApi(routes(order("sent", { sent_version: 1 }), MANAGER, {
    "GET /api/v1/purchase-orders?status=draft": ok([]),
  }));
  const user = userEvent.setup();
  render(<App />);
  await user.click(await screen.findByRole("button", { name: "Orders" }));
  const row = (await screen.findByRole("button", { name: "PO-2627-0001" })).closest("tr")!;
  expect(within(row).getByText("Acme Steels")).toBeTruthy();
  expect(within(row).getByText("Waiting for the supplier")).toBeTruthy();
  await user.selectOptions(screen.getByLabelText("Status"), "draft");
  expect(await screen.findByText("No purchase orders.")).toBeTruthy();
  expect(calls.some((c) => c.key === "GET /api/v1/purchase-orders?status=draft")).toBe(true);
});

test("a draft shows how it differs from the award, is saved, then submitted", async () => {
  const draft = order("draft", { differences: ["Freight changed from 500.00 to 600.00."] });
  const calls = fakeApi(routes(draft, MANAGER, {
    "PUT /api/v1/purchase-orders/p1/draft": ok(draft),
    "POST /api/v1/purchase-orders/p1/submit": ok(order("approval_pending")),
  }));
  const user = await openOrder();
  expect(await screen.findByText("Freight changed from 500.00 to 600.00.")).toBeTruthy();
  const quantity = screen.getByLabelText("Quantity for line 1");
  await user.clear(quantity);
  await user.type(quantity, "90");
  expect((screen.getByRole("button", { name: "Submit" }) as HTMLButtonElement).disabled).toBe(true);
  await user.click(screen.getByRole("button", { name: "Save changes" }));
  await waitFor(() => expect(calls.find((c) => c.key === "PUT /api/v1/purchase-orders/p1/draft")?.body).toEqual({
    delivery_address: "Plot 4, Pune", delivery_terms: "Ex works", payment_terms: "Net 30", expected_delivery: "2026-12-23",
    notes: null, freight: "500.00", edit_version: 1,
    lines: [{ line_no: 1, quantity: "90", unit_price: "55.5", discount_pct: "10", tax_rate: "18" }],
  }));
  await user.click(await screen.findByRole("button", { name: "Submit" }));
  expect(await screen.findByText("Waiting for approval")).toBeTruthy();
});

test("an approved order is sent", async () => {
  const calls = fakeApi(routes(order("approved", { versions: [version("approved")] }), MANAGER, {
    "POST /api/v1/purchase-orders/p1/send": ok(order("sent", { sent_version: 1 })),
  }));
  const user = await openOrder();
  await user.click(await screen.findByRole("button", { name: "Send to supplier" }));
  expect(await screen.findByText("Waiting for the supplier")).toBeTruthy();
  expect(calls.some((c) => c.key === "POST /api/v1/purchase-orders/p1/send")).toBe(true);
});

test("an answered order shows the answer and history, and can be revised, cancelled or closed with a reason", async () => {
  const found = order("acknowledged", {
    sent_version: 1, acknowledged_version: 1, email_problem: true,
    responses: [{ version_no: 1, decision: "accepted", note: "Will ship Monday", answered_by: "Ravi", created_at: "2026-12-18T06:00:00Z" }],
    versions: [version("sent", { approvals: [{ status: "approved", decided_by: "u2", decided_at: "2026-12-18T05:00:00Z", reason: "Fine by me" }] })],
  });
  const calls = fakeApi(routes(found, MANAGER, {
    "GET /api/v1/purchase-orders/p1/pdf?version=1": ok({ url: "http://files/po.pdf" }),
    "POST /api/v1/purchase-orders/p1/close": ok(order("closed", { sent_version: 1, closed_reason: "All received" })),
  }));
  const opened = vi.spyOn(window, "open").mockImplementation(() => null);
  const user = await openOrder();
  expect(await screen.findByText(/Will ship Monday/)).toBeTruthy();
  expect(screen.getByText(/Fine by me/)).toBeTruthy();
  expect(screen.getByRole("alert").textContent).toContain("email");
  await user.click(screen.getByRole("button", { name: "PDF of version 1" }));
  await waitFor(() => expect(opened).toHaveBeenCalledWith("http://files/po.pdf", "_blank", "noopener"));
  expect(screen.getByRole("button", { name: "Revise" })).toBeTruthy();
  expect(screen.getByRole("button", { name: "Cancel order" })).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Send to supplier" })).toBeNull();
  await user.click(screen.getByRole("button", { name: "Close order" }));
  expect(screen.getByText("Give a reason first.")).toBeTruthy();
  await user.type(screen.getByLabelText("Reason"), "All received");
  await user.click(screen.getByRole("button", { name: "Close order" }));
  expect(await screen.findByText(/Closed: All received/)).toBeTruthy();
  expect(calls.find((c) => c.key === "POST /api/v1/purchase-orders/p1/close")?.body).toEqual({ reason: "All received" });
});

test("an auditor reads an order and can change nothing", async () => {
  fakeApi(routes(order("acknowledged", { sent_version: 1 }), AUDITOR));
  await openOrder();
  expect(await screen.findByRole("heading", { name: /PO-2627-0001/ })).toBeTruthy();
  for (const name of ["Revise", "Cancel order", "Close order", "Send to supplier", "Submit", "Save changes"])
    expect(screen.queryByRole("button", { name })).toBeNull();
});

test("an approved award offers to create purchase orders", async () => {
  const award = { id: "a1", status: "approved", justification: "Best", override_reason: null, decision_reason: null, total: "6394.10", lines: [] };
  const rfq = { id: "q1", number: "RFQ-1", requisition_id: "r1", title: "Steel for line 2", specification: null, delivery_terms: null,
    payment_terms: null, deadline: "2027-01-10T04:30:00Z", status: "awarded", version: 1, published_at: null, closed_at: null, lines: [], invitations: [] };
  const calls = fakeApi({
    "GET /api/v1/auth/me": me([...MANAGER, "rfqs.read"]),
    "GET /api/v1/rfqs": ok([rfq]),
    "GET /api/v1/rfqs/q1/quotes": ok({ sealed: false, submitted_count: 0, quotes: [] }),
    "GET /api/v1/rfqs/q1/clarifications": ok([]),
    "GET /api/v1/rfqs/q1/comparison": ok({ lines: [], criteria: [], terms: {}, quotes: [{ supplier_id: "s1", supplier_name: "Acme Steels", version_no: 1, net_total: "1", tax_total: "0", freight: "0", landed_total: "1", delivery_days: 5, warranty_months: null, payment_terms: null, valid_until: "2099-01-01", notes: null, expired: false, flags: [], scores: {}, total: null, rank: null }] }),
    "GET /api/v1/rfqs/q1/awards": ok([award]),
    "GET /api/v1/rfqs/q1/evaluation/explanation": ok(null),
    "POST /api/v1/purchase-orders/from-award/a1": () => ({ status: 201, body: [order("draft")] }),
    "GET /api/v1/purchase-orders": ok([order("draft")]),
  });
  const user = userEvent.setup();
  render(<App />);
  await user.click(await screen.findByRole("button", { name: "RFQs" }));
  await user.click(await screen.findByRole("button", { name: /Steel for line 2/ }));
  await user.click(await screen.findByRole("button", { name: "Create purchase orders" }));
  expect(await screen.findByRole("button", { name: "PO-2627-0001" })).toBeTruthy();
  expect(calls.some((c) => c.key === "POST /api/v1/purchase-orders/from-award/a1")).toBe(true);
});

test("the approval inbox shows an order with what differs", async () => {
  fakeApi({
    "GET /api/v1/auth/me": me(["approvals.read"]),
    "GET /api/v1/approvals/inbox": ok([{ task_id: "k1", step_no: 1, object_type: "purchase_order", object_id: "v1", order_id: "p1",
      number: "PO-2627-0001", title: "Acme Steels", requester_id: "u2", total_estimate: "6512.10", submitted_at: null,
      differences: ["Line 1: unit price changed from 55.5 to 56."] }]),
  });
  render(<App />);
  expect(await screen.findByText(/Purchase order/)).toBeTruthy();
  expect(screen.getByText("Line 1: unit price changed from 55.5 to 56.")).toBeTruthy();
});

const portalOrder = (status: string) => ({
  id: "p1", number: "PO-2627-0001", status, sent_version: 1, acknowledged_version: null, total: "6394.10",
  expected_delivery: "2026-12-23", sent_at: "2026-12-18T05:00:00Z", buyer_name: "Asha Traders", versions: [version("sent")],
});

test("a supplier reads an order and asks for a change with a note", async () => {
  window.history.pushState({}, "", "/portal");
  let status = "sent";
  const calls = fakeApi({
    "GET /api/v1/portal/me": ok({ email: "s@x.com", full_name: "Ravi", supplier_name: "Acme Steels", buyer_name: "Asha Traders" }),
    "GET /api/v1/portal/rfqs": ok([]),
    "GET /api/v1/portal/orders": ok([portalOrder("sent")]),
    "GET /api/v1/portal/orders/p1": () => ({ status: 200, body: portalOrder(status) }),
    "POST /api/v1/portal/orders/p1/acknowledge": () => {
      status = "change_requested";
      return { status: 200, body: portalOrder(status) };
    },
  });
  const user = userEvent.setup();
  render(<App />);
  await user.click(await screen.findByRole("button", { name: "PO-2627-0001" }));
  expect(await screen.findByText("Steel rod")).toBeTruthy();
  expect(screen.getByRole("button", { name: "Accept order" })).toBeTruthy();
  expect(screen.getByRole("button", { name: "Reject order" })).toBeTruthy();
  await user.click(screen.getByRole("button", { name: "Request a change" }));
  expect(screen.getByText("Say why in the note.")).toBeTruthy();
  await user.type(screen.getByLabelText("Note to the buyer"), "Two weeks later");
  await user.click(screen.getByRole("button", { name: "Request a change" }));
  expect(await screen.findByText("You asked for a change.")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Accept order" })).toBeNull();
  expect(calls.find((c) => c.key.startsWith("POST"))?.body).toEqual({ version_no: 1, decision: "change_requested", note: "Two weeks later" });
});

test("the approval setting for orders is saved", async () => {
  const calls = fakeApi({
    "GET /api/v1/auth/me": me(["members.read", "settings.manage"]),
    "GET /api/v1/members": ok([]),
    "GET /api/v1/settings": ok({ name: "Asha Traders", gstin: null, address: null, timezone: "Asia/Kolkata", financial_year_start_month: 4 }),
    "GET /api/v1/settings/order-policy": ok({ approve_every_order: false }),
    "PUT /api/v1/settings/order-policy": ok({ approve_every_order: true }),
  });
  const user = userEvent.setup();
  render(<App />);
  await user.click(await screen.findByLabelText("Ask for approval of every purchase order"));
  await user.click(screen.getByRole("button", { name: "Save order policy" }));
  await waitFor(() => expect(calls.find((c) => c.key === "PUT /api/v1/settings/order-policy")?.body).toEqual({ approve_every_order: true }));
});
