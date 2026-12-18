import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test, vi } from "vitest";
import App from "./App";

type Reply = { status: number; body?: unknown };

function fakeApi(routes: Record<string, () => Reply>) {
  const calls: { key: string; body: any }[] = [];
  vi.stubGlobal("fetch", async (path: string, init: RequestInit = {}) => {
    const key = `${init.method ?? "GET"} ${path}`;
    calls.push({ key, body: typeof init.body === "string" ? JSON.parse(init.body) : undefined });
    const reply = routes[key]?.() ?? { status: 404, body: { detail: `no route ${key}` } };
    return new Response(reply.status === 204 ? null : JSON.stringify(reply.body), { status: reply.status });
  });
  return calls;
}

afterEach(() => window.history.pushState({}, "", "/"));

const ok = (body: unknown) => () => ({ status: 200, body });
const me = (permissions: string[], role: string) =>
  ok({
    user: { id: "u1", email: "a@x.com", full_name: "Asha" },
    active_tenant_id: "t1",
    organizations: [{ id: "t1", name: "Asha Traders", roles: [role] }],
    permissions,
  });
const WAREHOUSE = ["receipts.read", "receipts.record", "masters.read"];
const MANAGER = ["receipts.read", "receipts.override"];
const QUALITY = ["receipts.read", "inspections.record"];

const balance = { rfq_line_no: 1, description: "Steel rod", specification: null, unit_code: "KG", ordered: "100.0000",
  received: "0", balance: "100.0000", accepted: "0", rejected: "0", undecided: "0" };
const open = { id: "p1", number: "PO-2627-0001", supplier_name: "Acme Steels", receipt_status: "none", expected_delivery: "2026-12-23",
  lines: [balance], schedule: [{ rfq_line_no: 1, due_date: "2026-12-23", quantity: "100.0000" }],
  notices: [{ id: "n1", challan_number: "DC-77", dispatched_on: "2026-12-20", expected_on: null, transporter: "VRL", notes: null,
    created_at: "2026-12-20T05:00:00Z", lines: [{ rfq_line_no: 1, description: "Steel rod", unit_code: "KG", quantity: "40.0000" }] }] };
const receipt = (status: string, extra: Record<string, unknown> = {}) => ({
  id: "g1", order_id: "p1", order_number: "PO-2627-0001", supplier_name: "Acme Steels", number: "GRN-2627-0001", status,
  received_on: "2026-12-18", challan_number: "DC-77", notes: null, override_reason: null, created_by: "u2", posted_by: null,
  posted_at: null, reversed_at: null, reversal_reason: null, inspection_status: "awaiting",
  lines: [{ rfq_line_no: 1, description: "Steel rod", unit_code: "KG", quantity: "40.0000", accepted: "0", rejected: "0", undecided: "40.0000" }],
  ...extra,
});

const routes = (permissions: string[], role: string, extra: Record<string, () => Reply> = {}) => ({
  "GET /api/v1/auth/me": me(permissions, role),
  "GET /api/v1/receipts/orders": ok([open]),
  "GET /api/v1/receipts": ok([]),
  "GET /api/v1/receipts/g1/attachments": ok([]),
  "GET /api/v1/inspections?receipt_id=g1": ok([]),
  ...extra,
});

async function openReceipt(status: string, permissions: string[], role: string, extra: Record<string, () => Reply> = {},
  data: Record<string, unknown> = {}) {
  const calls = fakeApi(routes(permissions, role, {
    "GET /api/v1/receipts": ok([receipt(status, data)]),
    "GET /api/v1/receipts/g1": ok(receipt(status, data)),
    ...extra,
  }));
  const user = userEvent.setup();
  render(<App />);
  await user.click(await screen.findByRole("button", { name: "GRN-2627-0001" }));
  return { calls, user };
}

test("the warehouse lands on receiving, with no orders tab and no prices", async () => {
  fakeApi(routes(WAREHOUSE, "warehouse_executive"));
  const user = userEvent.setup();
  render(<App />);
  await user.click(await screen.findByRole("button", { name: "PO-2627-0001" }));
  expect(await screen.findByText(/DC-77/)).toBeTruthy();
  expect(screen.getByText(/100 of Steel rod by/)).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Orders" })).toBeNull();
  expect(screen.queryByText(/INR|Rate|GST/)).toBeNull();
});

test("receiving sends the quantities entered and posts them", async () => {
  const calls = fakeApi(routes(WAREHOUSE, "warehouse_executive", {
    "POST /api/v1/receipts": () => ({ status: 201, body: receipt("draft") }),
    "POST /api/v1/receipts/g1/post": ok(receipt("posted")),
    "GET /api/v1/receipts/g1": ok(receipt("posted")),
  }));
  const user = userEvent.setup();
  render(<App />);
  await user.click(await screen.findByRole("button", { name: "PO-2627-0001" }));
  await user.type(screen.getByLabelText("Challan number"), "DC-77");
  await user.type(screen.getByLabelText("Quantity of Steel rod"), "40");
  await user.click(screen.getByRole("button", { name: "Receive goods" }));
  expect(await screen.findByRole("heading", { name: /GRN-2627-0001/ })).toBeTruthy();
  const created = calls.find((c) => c.key === "POST /api/v1/receipts")!.body;
  expect([created.order_id, created.challan_number, created.lines]).toEqual(["p1", "DC-77", [{ rfq_line_no: 1, quantity: "40" }]]);
  expect(calls.some((c) => c.key === "POST /api/v1/receipts/g1/post")).toBe(true);
});

test("only someone who may override is asked why more is being kept", async () => {
  await openReceipt("draft", WAREHOUSE, "warehouse_executive");
  expect(await screen.findByRole("button", { name: "Post receipt" })).toBeTruthy();
  expect(screen.queryByLabelText(/more than ordered/)).toBeNull();
});

test("a manager posts an over-receipt with a reason", async () => {
  const { calls, user } = await openReceipt("draft", MANAGER, "purchase_manager", {
    "POST /api/v1/receipts/g1/post": ok(receipt("posted")),
  });
  await user.type(await screen.findByLabelText(/more than ordered/), "Keep the extra");
  await user.click(screen.getByRole("button", { name: "Post receipt" }));
  expect(calls.find((c) => c.key === "POST /api/v1/receipts/g1/post")!.body).toEqual({ override_reason: "Keep the extra" });
});

test("quality records what it accepts and rejects, with a reason", async () => {
  const { calls, user } = await openReceipt("posted", QUALITY, "qc_executive", {
    "POST /api/v1/inspections": () => ({ status: 201, body: {} }),
  });
  await user.type(await screen.findByLabelText("Accepted of Steel rod"), "35");
  await user.type(screen.getByLabelText("Rejected of Steel rod"), "5");
  await user.type(screen.getByLabelText("Why rejected, Steel rod"), "Rust");
  await user.click(screen.getByRole("button", { name: "Record inspection" }));
  expect(calls.find((c) => c.key === "POST /api/v1/inspections")!.body).toEqual({
    receipt_id: "g1", notes: null,
    lines: [{ rfq_line_no: 1, inspected: "40", accepted: "35", rejected: "5", pending: "0", rejection_reason: "Rust" }],
  });
});

test("an inspection names the item, not a line number", async () => {
  const past = { id: "i1", status: "posted", notes: null, inspected_at: "2026-12-18T05:00:00Z", reversal_reason: null,
    lines: [{ rfq_line_no: 1, inspected: "25.0000", accepted: "20.0000", rejected: "5.0000", pending: "0", rejection_reason: "Rust" }] };
  await openReceipt("posted", QUALITY, "qc_executive", {
    "GET /api/v1/inspections?receipt_id=g1": ok([past]),
    "GET /api/v1/inspections/i1/attachments": ok([]),
  });
  expect(await screen.findByText(/Steel rod: inspected 25, accepted 20, rejected 5/)).toBeTruthy();
});

test("a reversed receipt stays in the history and offers nothing to do", async () => {
  await openReceipt("reversed", [...WAREHOUSE, ...QUALITY], "owner", {}, { reversal_reason: "Wrong pallet" });
  expect(await screen.findByText(/Wrong pallet/)).toBeTruthy();
  for (const name of ["Post receipt", "Reverse receipt", "Record inspection"]) expect(screen.queryByRole("button", { name })).toBeNull();
});

test("the buyer sees what arrived and saves a delivery schedule", async () => {
  const sent = { version_no: 1, status: "sent", delivery_address: "Plot 4", delivery_terms: null, payment_terms: null,
    expected_delivery: "2026-12-23", notes: null, freight: "0.00", net_total: "1.00", tax_total: "0.00", total: "1.00",
    change_reason: null, edit_version: 1, sent_at: null, approvals: [],
    lines: [{ line_no: 1, rfq_line_no: 1, description: "Steel rod", specification: null, quantity: "100", unit_code: "KG",
      unit_price: "1", discount_pct: "0", tax_rate: "0", amount: "100.00" }] };
  const order = { id: "p1", number: "PO-2627-0001", status: "acknowledged", supplier_name: "Acme Steels", current_version: 1,
    sent_version: 1, total: "1.00", expected_delivery: "2026-12-23", receipt_status: "partial", differences: [], email_problem: false,
    responses: [], closed_reason: null, versions: [sent], balances: [{ ...balance, received: "40", accepted: "35", rejected: "5" }] };
  const calls = fakeApi({
    "GET /api/v1/auth/me": me(["purchase_orders.read", "purchase_orders.manage", "purchase_orders.approve"], "purchase_manager"),
    "GET /api/v1/purchase-orders": ok([order]),
    "GET /api/v1/purchase-orders/p1": ok(order),
    "GET /api/v1/purchase-orders/p1/schedule": ok([{ rfq_line_no: 1, due_date: "2027-01-02", quantity: "50.0000" }]),
    "GET /api/v1/purchase-orders/p1/notices": ok(open.notices),
    "PUT /api/v1/purchase-orders/p1/schedule": ok([{ rfq_line_no: 1, due_date: "2027-01-10", quantity: "60" }]),
  });
  const user = userEvent.setup();
  render(<App />);
  await user.click(await screen.findByRole("button", { name: "PO-2627-0001" }));
  expect(await screen.findByText(/Partly received/)).toBeTruthy();
  const row = within(await screen.findByRole("table", { name: "Received so far" })).getByText("Steel rod").closest("tr")!;
  expect(within(row).getByText("35")).toBeTruthy();
  expect(await screen.findByText(/DC-77/)).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Cancel order" })).toBeNull();
  await user.click(screen.getByRole("button", { name: "Add a date" }));
  expect((screen.getByLabelText("Due quantity 1") as HTMLInputElement).value).toBe("50");
  await user.type(screen.getByLabelText("Due date 2"), "2027-01-10");
  await user.type(screen.getByLabelText("Due quantity 2"), "60");
  await user.click(screen.getByRole("button", { name: "Save schedule" }));
  expect(calls.find((c) => c.key === "PUT /api/v1/purchase-orders/p1/schedule")!.body)
    .toEqual({ rows: [{ rfq_line_no: 1, due_date: "2027-01-02", quantity: "50" }, { rfq_line_no: 1, due_date: "2027-01-10", quantity: "60" }] });
});

test("a supplier announces a dispatch", async () => {
  const sent = { version_no: 1, status: "sent", delivery_address: "Plot 4", delivery_terms: null, payment_terms: null,
    expected_delivery: "2026-12-23", notes: null, freight: "0.00", net_total: "1.00", tax_total: "0.00", total: "1.00",
    change_reason: null, sent_at: "2026-12-18T05:00:00Z",
    lines: [{ line_no: 1, description: "Steel rod", specification: null, quantity: "100", unit_code: "KG", unit_price: "1",
      discount_pct: "0", tax_rate: "0", amount: "100.00" }] };
  const order = { id: "p1", number: "PO-2627-0001", status: "acknowledged", sent_version: 1, acknowledged_version: 1, total: "1.00",
    expected_delivery: "2026-12-23", sent_at: "2026-12-18T05:00:00Z", buyer_name: "Asha Traders", versions: [sent], notices: [],
    receipts: [{ rfq_line_no: 1, description: "Steel rod", unit_code: "KG", received: "40", rejected: "5" }] };
  window.history.pushState({}, "", "/portal");
  const calls = fakeApi({
    "GET /api/v1/portal/me": ok({ full_name: "Sales", email: "s@x.com", supplier_name: "Acme Steels" }),
    "GET /api/v1/portal/rfqs": ok([]),
    "GET /api/v1/portal/orders": ok([order]),
    "GET /api/v1/portal/orders/p1": ok(order),
    "POST /api/v1/portal/orders/p1/notices": () => ({ status: 201, body: order }),
  });
  const user = userEvent.setup();
  render(<App />);
  await user.click(await screen.findByRole("button", { name: "PO-2627-0001" }));
  expect(await screen.findByText(/received 40 KG, rejected 5/)).toBeTruthy();
  await user.type(screen.getByLabelText("Challan number"), "DC-9");
  await user.type(screen.getByLabelText("Dispatched on"), "2027-01-05");
  await user.type(screen.getByLabelText("Sending of Steel rod"), "40");
  await user.click(screen.getByRole("button", { name: "Send dispatch notice" }));
  expect(calls.find((c) => c.key === "POST /api/v1/portal/orders/p1/notices")!.body).toEqual({
    challan_number: "DC-9", dispatched_on: "2027-01-05", expected_on: null, transporter: null, notes: null,
    lines: [{ line_no: 1, quantity: "40" }],
  });
});
