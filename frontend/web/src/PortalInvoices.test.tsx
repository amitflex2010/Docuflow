import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test, vi } from "vitest";
import App from "./App";

type Reply = { status: number; body?: unknown };

function fakeApi(routes: Record<string, () => Reply>) {
  const calls: { key: string; body: unknown }[] = [];
  vi.stubGlobal("fetch", async (path: string, init: RequestInit = {}) => {
    const key = `${init.method ?? "GET"} ${path}`;
    calls.push({ key, body: init.body });
    const reply = routes[key]?.() ?? { status: 404, body: { detail: `no route ${key}` } };
    return new Response(reply.status === 204 ? null : JSON.stringify(reply.body), { status: reply.status });
  });
  return calls;
}

afterEach(() => window.history.pushState({}, "", "/"));

const ok = (body: unknown) => () => ({ status: 200, body });
const version = { version_no: 1, status: "sent", delivery_address: "Plot 4", delivery_terms: null, payment_terms: null,
  expected_delivery: "2026-12-23", notes: null, freight: "0.00", net_total: "1.00", tax_total: "0.00", total: "1.00",
  change_reason: null, sent_at: "2026-12-18T05:00:00Z", lines: [] };
const order = (extra: Record<string, unknown> = {}) => ({
  id: "p1", number: "PO-2627-0001", status: "acknowledged", sent_version: 1, acknowledged_version: 1, total: "1.00",
  expected_delivery: "2026-12-23", sent_at: "2026-12-18T05:00:00Z", buyer_name: "Asha Traders", versions: [version], notices: [],
  receipts: [], invoices: [], can_invoice: true, ...extra,
});
const sent = (state: string, extra: Record<string, unknown> = {}) => ({
  id: state, filename: `${state}.pdf`, submitted_at: "2026-12-18T05:00:00Z", state, invoice_number: null, total: null, reason: null, ...extra,
});

async function open(body: unknown, extra: Record<string, () => Reply> = {}) {
  window.history.pushState({}, "", "/portal");
  const calls = fakeApi({
    "GET /api/v1/portal/me": ok({ full_name: "Sales", email: "s@x.com", supplier_name: "Acme Steels" }),
    "GET /api/v1/portal/rfqs": ok([]),
    "GET /api/v1/portal/orders": ok([body]),
    "GET /api/v1/portal/orders/p1": ok(body),
    ...extra,
  });
  const user = userEvent.setup();
  render(<App />);
  await user.click(await screen.findByRole("button", { name: "PO-2627-0001" }));
  return { user, calls };
}

const pdf = new File(["%PDF-1"], "bill.pdf", { type: "application/pdf" });

test("a supplier sends an invoice file and sees it listed", async () => {
  const after = order({ invoices: [sent("received", { filename: "bill.pdf" })] });
  const { user, calls } = await open(order(), { "POST /api/v1/portal/orders/p1/invoices": () => ({ status: 201, body: after }) });
  await user.upload(await screen.findByLabelText("Invoice file"), pdf);
  await user.click(screen.getByRole("button", { name: "Send invoice" }));
  expect(await screen.findByText(/bill\.pdf/)).toBeTruthy();
  expect(screen.getByText(/Received/)).toBeTruthy();
  const body = calls.find((c) => c.key === "POST /api/v1/portal/orders/p1/invoices")!.body as FormData;
  expect((body.get("file") as File).name).toBe("bill.pdf");
});

test("each invoice says where it stands", async () => {
  await open(order({ invoices: [
    sent("under_review"), sent("accepted", { invoice_number: "S-1", total: "2950.00" }), sent("rejected", { reason: "Wrong buyer." })] }));
  expect((await screen.findByText(/under_review\.pdf/)).textContent).toContain("Being checked");
  expect(screen.getByText(/accepted\.pdf/).textContent).toContain("Accepted · S-1 · INR 2950.00");
  expect(screen.getByText(/rejected\.pdf/).textContent).toContain("Rejected: Wrong buyer.");
});

test("an order that cannot be invoiced offers no upload", async () => {
  await open(order({ status: "sent", can_invoice: false }));
  await screen.findByRole("heading", { name: "PO-2627-0001" });
  expect(screen.queryByLabelText("Invoice file")).toBeNull();
});

test("the server's refusal is shown", async () => {
  const { user } = await open(order(), {
    "POST /api/v1/portal/orders/p1/invoices": () => ({ status: 409, body: { detail: "This order already has as many invoices as it can take." } }),
  });
  await user.upload(await screen.findByLabelText("Invoice file"), pdf);
  await user.click(screen.getByRole("button", { name: "Send invoice" }));
  expect((await screen.findByRole("alert")).textContent).toContain("as many invoices");
});
