import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";
import Documents from "./pages/Documents";
import Exceptions from "./pages/Exceptions";
import Settings from "./pages/Settings";

type Reply = { status: number; body?: unknown };

function fakeApi(routes: Record<string, () => Reply>) {
  const calls: { key: string; body: any }[] = [];
  vi.stubGlobal("fetch", async (path: string, init: RequestInit = {}) => {
    const key = `${init.method ?? "GET"} ${path}`;
    calls.push({ key, body: typeof init.body === "string" ? JSON.parse(init.body) : init.body });
    const reply = routes[key]?.() ?? { status: 404, body: { detail: `no route ${key}` } };
    return new Response(reply.status === 204 ? null : JSON.stringify(reply.body ?? null), { status: reply.status });
  });
  return calls;
}
const ok = (body: unknown) => () => ({ status: 200, body });

const row = {
  id: "d1", filename: "bill.pdf", content_type: "application/pdf", size_bytes: 10, status: "completed", page_count: 1, error: null,
  created_at: "2026-03-05T10:00:00Z", source: "internal", review_status: "reviewed", supplier_name: "Acme Steels",
  order_number: "PO-1", possible_duplicate: false, match_status: "exception",
};
const item = { line_number: 1, description: "Steel rod", hsn_sac: null, quantity: "100", unit: "KG", unit_price: "60",
  discount: null, tax_rate: "18", line_total: "6000", order_line: null, is_freight: false };
const match = {
  status: "exception", matched_at: "2026-03-06T10:00:00Z", explanation: null,
  order_lines: [{ line_no: 1, description: "Steel rod 12mm", unit: "KG", quantity: "100", price: "55.5" },
    { line_no: 2, description: "Binding wire", unit: "KG", quantity: "10", price: "90" }],
  pairs: [{ order_line: 1, freight: false }],
  exceptions: [{ id: "e1", type: "rate_variance", line: 1, message: "Charged 60 against an agreed 55.50.", acceptable: true,
    team: "purchase", status: "open", decided_note: null }],
};
const detail = {
  document: row, jobs: [], changes: [], checks: [], reading: null,
  invoice: { document_type: "invoice", invoice_number: "INV-1", items: [item] },
  review: { status: "reviewed", note: null, edit_version: 2, order_id: "o1", order_number: "PO-1", supplier_name: "Acme Steels",
    source: "internal" },
  match,
};

async function openDocument(extra: Record<string, () => Reply> = {}) {
  const calls = fakeApi({
    "GET /api/v1/documents": ok([row]),
    "GET /api/v1/documents/d1": ok(detail),
    "GET /api/v1/documents/d1/file": ok({ url: "http://files.example/first" }),
    "GET /api/v1/documents/orders": ok([{ id: "o1", number: "PO-1", supplier_name: "Acme Steels" }]),
    ...extra,
  });
  const user = userEvent.setup();
  render(<Documents canUpload canReview />);
  await user.click(await screen.findByRole("button", { name: "bill.pdf" }));
  await screen.findByRole("heading", { name: "Match against PO-1" });
  return { user, calls };
}

test("shows the match result and each difference", async () => {
  await openDocument();
  expect(screen.getByText("Has differences")).toBeTruthy();
  expect(screen.getByText(/Charged 60 against an agreed 55.50/)).toBeTruthy();
  expect(screen.getByText(/open, with purchase/)).toBeTruthy();
});

test("pairing a line and marking freight is saved", async () => {
  const { user, calls } = await openDocument({ "PUT /api/v1/documents/d1/invoice": ok(detail) });
  await user.selectOptions(screen.getByLabelText("Order line, line 1"), "2");
  await user.click(screen.getByRole("button", { name: "Save changes" }));
  await waitFor(() => expect(calls.find((c) => c.key.startsWith("PUT"))?.body.items[0]).toMatchObject({ order_line: 2, is_freight: false }));
  await user.selectOptions(screen.getByLabelText("Order line, line 1"), "freight");
  await user.click(screen.getByRole("button", { name: "Save changes" }));
  await waitFor(() => expect(calls.filter((c) => c.key.startsWith("PUT"))[1]?.body.items[0]).toMatchObject({ order_line: null, is_freight: true }));
});

test("match again and explain call the API", async () => {
  const explained = { ...detail, match: { ...match, explanation: { status: "ready", error: null,
    statements: [{ text: "The price is higher than agreed.", cites: ["difference1.message"] }] } } };
  const { user, calls } = await openDocument({
    "POST /api/v1/documents/d1/match": ok(detail),
    "POST /api/v1/documents/d1/match/explanation": () => ({ status: 202, body: explained }),
  });
  await user.click(screen.getByRole("button", { name: "Match again" }));
  await user.click(screen.getByRole("button", { name: "Explain with AI" }));
  expect(await screen.findByText("The price is higher than agreed.")).toBeTruthy();
  expect(calls.filter((c) => c.key.startsWith("POST")).map((c) => c.key)).toEqual([
    "POST /api/v1/documents/d1/match", "POST /api/v1/documents/d1/match/explanation"]);
});

const exception = {
  id: "e1", type: "rate_variance", line: 1, message: "Charged 60 against an agreed 55.50.", team: "purchase", status: "open",
  acceptable: true, can_accept: true, fingerprint: "f1", decided_note: null, created_at: "2026-03-06T10:00:00Z", order_number: "PO-1",
  supplier_name: "Acme Steels", invoice_number: "INV-1", document_id: "d1", filename: "bill.pdf",
};

async function openException(found: Record<string, unknown>, permissions: string[], extra: Record<string, () => Reply> = {}) {
  const calls = fakeApi({
    "GET /api/v1/exceptions": ok([found]),
    "GET /api/v1/exceptions/e1": ok({ ...found, notes: [] }),
    ...extra,
  });
  const user = userEvent.setup();
  render(<Exceptions permissions={permissions} />);
  await user.click(await screen.findByRole("button", { name: /PO-1/ }));
  await screen.findByRole("heading", { name: /PO-1/ });
  return { user, calls };
}

test("the queue lets a manager accept with a reason and hides accept from others", async () => {
  const { user, calls } = await openException(exception, ["exceptions.act", "exceptions.accept", "documents.read"], {
    "POST /api/v1/exceptions/e1/accept": ok({ ...exception, status: "accepted", can_accept: false, decided_note: "Agreed.", notes: [] }),
  });
  await user.type(screen.getByLabelText("Why it is accepted"), "Agreed.");
  await user.click(screen.getByRole("button", { name: "Accept the difference" }));
  await waitFor(() => expect(calls.find((c) => c.key.endsWith("/accept"))?.body).toEqual({ note: "Agreed.", fingerprint: "f1" }));
  expect(await screen.findByText("Accepted: Agreed.")).toBeTruthy();
});

test("warehouse queue shows no invoice link", async () => {
  await openException(
    { ...exception, type: "quantity_variance", team: "warehouse", message: "100 invoiced, 0 received.", can_accept: false, document_id: null, filename: null },
    ["exceptions.act"],
  );
  expect(screen.queryByRole("button", { name: "Accept the difference" })).toBeNull();
  expect(screen.queryByRole("button", { name: /Open the invoice/ })).toBeNull();
});

test("an admin edits the matching policy", async () => {
  const policy = { version: 0, mode: "receipt", quantity_pct: "0", price_pct: "0", amount: "1.00", categories: [] };
  const calls = fakeApi({
    "GET /api/v1/settings/match-policy": ok(policy),
    "PUT /api/v1/settings/match-policy": ok({ ...policy, version: 1, mode: "inspection" }),
    "GET /api/v1/item-categories": ok([{ id: "c1", name: "Steel" }]),
    "GET /api/v1/members": ok([]),
  });
  const user = userEvent.setup();
  render(<Settings permissions={["members.read", "settings.manage", "masters.read"]} />);
  const form = (await screen.findByRole("heading", { name: "Invoice matching" })).closest("form")!;
  await user.selectOptions(await within(form).findByLabelText("Compare invoices with"), "inspection");
  await user.click(within(form).getByRole("button", { name: "Add a category rule" }));
  await user.selectOptions(within(form).getByLabelText("Category, rule 1"), "c1");
  await user.clear(within(form).getByLabelText("Price %, rule 1"));
  await user.type(within(form).getByLabelText("Price %, rule 1"), "2");
  await user.click(within(form).getByRole("button", { name: "Save matching policy" }));
  await waitFor(() => expect(calls.find((c) => c.key.startsWith("PUT"))?.body).toEqual({
    mode: "inspection", quantity_pct: "0", price_pct: "0", amount: "1.00",
    categories: [{ category_id: "c1", mode: "receipt", quantity_pct: "0", price_pct: "2" }],
  }));
  expect(await within(form).findByRole("status")).toBeTruthy();
});

test("an invoice matched with an accepted difference does not read as differing", async () => {
  const approved = { ...detail, match: { ...match, status: "approved",
    exceptions: [{ ...match.exceptions[0], status: "accepted", decided_note: "Agreed." }] } };
  await openDocument({ "GET /api/v1/documents/d1": ok(approved) });
  expect(screen.getByText("Matched, with accepted differences")).toBeTruthy();
  expect(screen.queryByText("Has differences")).toBeNull();
});
