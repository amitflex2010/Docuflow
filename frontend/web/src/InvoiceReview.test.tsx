import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";
import Documents from "./pages/Documents";

type Reply = { status: number; body?: unknown };

function fakeApi(routes: Record<string, () => Reply>) {
  const calls: { key: string; body: any }[] = [];
  vi.stubGlobal("fetch", async (path: string, init: RequestInit = {}) => {
    const key = `${init.method ?? "GET"} ${path}`;
    calls.push({ key, body: typeof init.body === "string" ? JSON.parse(init.body) : undefined });
    const reply = routes[key]?.() ?? { status: 404, body: { detail: `no route ${key}` } };
    return new Response(reply.status === 204 ? null : JSON.stringify(reply.body ?? null), { status: reply.status });
  });
  return calls;
}

const ok = (body: unknown) => () => ({ status: 200, body });
const row = (extra: Record<string, unknown> = {}) => ({
  id: "d1", filename: "bill.pdf", content_type: "application/pdf", size_bytes: 10, status: "completed", page_count: 1, error: null,
  created_at: "2026-03-05T10:00:00Z", source: "internal", review_status: "pending", supplier_name: null, order_number: null,
  possible_duplicate: false, ...extra,
});
const invoice = {
  document_type: "invoice", supplier_name: "Acme Steels", supplier_gstin: null, supplier_address: null, supplier_state: null,
  buyer_name: null, buyer_gstin: null, buyer_address: null, buyer_state: null, invoice_number: "INV-2041", invoice_date: "2026-03-05",
  due_date: null, po_number: null, currency: "INR", taxable_amount: "2500.00", discount: null, round_off: null, cgst: "225.00",
  sgst: "225.00", igst: null, cess: null, total: "2950.00",
  items: [{ line_number: 1, description: "Copper wire", hsn_sac: null, quantity: "10.0000", unit: "KG", unit_price: "250.0000",
    discount: null, tax_rate: "18.0000", line_total: "2500.00" }],
};
const detail = (extra: Record<string, unknown> = {}, review: Record<string, unknown> = {}) => ({
  document: row(), jobs: [], invoice, original: { total: "2950" }, changes: [],
  checks: [{ code: "no_order", message: "Choose the purchase order this invoice is for.", blocking: true }],
  review: { status: "pending", note: null, edit_version: 3, order_id: null, order_number: null, supplier_name: null,
    source: "internal", ...review },
  reading: { model: "m-1", prompt_version: "2", duration_ms: 4200, input_tokens: 900, output_tokens: 300, cost_usd: "0.002100" },
  ...extra,
});

function routes(extra: Record<string, () => Reply> = {}, body = detail()) {
  return {
    "GET /api/v1/documents": ok([row({ possible_duplicate: true })]),
    "GET /api/v1/documents/d1": ok(body),
    "GET /api/v1/documents/d1/file": ok({ url: "http://files.example/first" }),
    "GET /api/v1/documents/orders": ok([{ id: "o1", number: "PO-1", supplier_name: "Acme Steels" }]),
    ...extra,
  };
}

async function open(props: { canReview?: boolean } = { canReview: true }) {
  const user = userEvent.setup();
  const view = render(<Documents canUpload {...props} />);
  await user.click(await screen.findByRole("button", { name: "bill.pdf" }));
  await screen.findByRole("heading", { name: "bill.pdf" });
  return { user, ...view };
}

test("the list marks a possible duplicate and the review shows the checks beside the original", async () => {
  fakeApi(routes());
  const { container } = await open();
  expect(screen.getByText("Possible duplicate")).toBeTruthy();
  expect(await screen.findByText(/Choose the purchase order/)).toBeTruthy();
  await waitFor(() => expect(container.querySelector("iframe")?.getAttribute("src")).toBe("http://files.example/first"));
  expect(screen.getByText(/m-1/).textContent).toContain("$0.002100");
});

test("an image is shown as an image", async () => {
  fakeApi(routes({}, detail({ document: { ...row(), content_type: "image/png" } })));
  const { container } = await open();
  await waitFor(() => expect(container.querySelector("img")?.getAttribute("src")).toBe("http://files.example/first"));
  expect(container.querySelector("iframe")).toBeNull();
});

test("saving sends the version, the chosen order and the edited values", async () => {
  const saved = detail({ checks: [] }, { edit_version: 4, order_id: "o1", order_number: "PO-1" });
  const calls = fakeApi(routes({ "PUT /api/v1/documents/d1/invoice": ok(saved) }));
  const { user } = await open();
  const total = await screen.findByLabelText("Total");
  await user.clear(total);
  await user.type(total, "3000");
  await user.selectOptions(screen.getByLabelText("Purchase order"), await screen.findByRole("option", { name: "PO-1 · Acme Steels" }));
  expect(screen.getByRole("button", { name: "Confirm invoice" })).toHaveProperty("disabled", true);
  await user.click(screen.getByRole("button", { name: "Save changes" }));
  await screen.findByText("No problems found.");
  const body = calls.find((c) => c.key === "PUT /api/v1/documents/d1/invoice")!.body;
  expect([body.edit_version, body.order_id, body.total, body.due_date, body.items[0].unit]).toEqual([3, "o1", "3000", null, "KG"]);
});

test("confirming sends the note and a conflict is shown", async () => {
  const calls = fakeApi(routes({
    "POST /api/v1/documents/d1/confirm": () => ({ status: 409, body: { detail: "Someone else changed this invoice." } }),
  }));
  const { user } = await open();
  await user.type(await screen.findByLabelText("Note"), "Agreed by phone.");
  await user.click(screen.getByRole("button", { name: "Confirm invoice" }));
  expect((await screen.findByRole("alert")).textContent).toContain("Someone else changed this invoice.");
  expect(calls.find((c) => c.key === "POST /api/v1/documents/d1/confirm")!.body).toEqual({ edit_version: 3, note: "Agreed by phone." });
});

test("rejecting needs a reason in the note", async () => {
  const calls = fakeApi(routes({ "POST /api/v1/documents/d1/reject": ok(detail({}, { status: "rejected", note: "Not ours." })) }));
  const { user } = await open();
  await user.click(await screen.findByRole("button", { name: "Reject" }));
  expect((await screen.findByRole("alert")).textContent).toContain("Say why");
  await user.type(screen.getByLabelText("Note"), "Not ours.");
  await user.click(screen.getByRole("button", { name: "Reject" }));
  expect(await screen.findByText(/Rejected: Not ours\./)).toBeTruthy();
  expect(calls.find((c) => c.key === "POST /api/v1/documents/d1/reject")!.body).toEqual({ edit_version: 3, reason: "Not ours." });
  expect(screen.queryByRole("button", { name: "Save changes" })).toBeNull();
});

test("lines can be added and removed", async () => {
  const calls = fakeApi(routes({ "PUT /api/v1/documents/d1/invoice": ok(detail()) }));
  const { user } = await open();
  await user.click(await screen.findByRole("button", { name: "Add line" }));
  await user.type(screen.getByLabelText("Description, line 2"), "Freight");
  await user.click(screen.getByRole("button", { name: "Remove line 1" }));
  await user.click(screen.getByRole("button", { name: "Save changes" }));
  await waitFor(() => expect(calls.some((c) => c.key === "PUT /api/v1/documents/d1/invoice")).toBe(true));
  const body = calls.find((c) => c.key === "PUT /api/v1/documents/d1/invoice")!.body;
  expect(body.items.map((i: any) => [i.description, i.quantity])).toEqual([["Freight", null]]);
});

test("the history says who changed what", async () => {
  fakeApi(routes({}, detail({ changes: [{ field: "total", before: "2950.00", after: "3000.00", by: "Ravi", at: "2026-03-06T10:00:00Z" }] })));
  await open();
  const history = (await screen.findByRole("heading", { name: "Corrections" })).nextElementSibling as HTMLElement;
  expect(within(history).getByText(/Ravi/).textContent).toContain("Total: 2950.00 → 3000.00");
});

test("an invoice sent by the supplier keeps its order", async () => {
  fakeApi(routes({}, detail({}, { source: "portal", order_id: "o1", order_number: "PO-1", supplier_name: "Acme Steels" })));
  await open();
  expect(await screen.findByText(/Sent by the supplier against PO-1/)).toBeTruthy();
  expect(screen.queryByLabelText("Purchase order")).toBeNull();
  expect(screen.getByText(/the supplier sees the reason/i)).toBeTruthy();
});

test("without the permission nothing can be changed", async () => {
  const calls = fakeApi(routes());
  await open({ canReview: false });
  expect(await screen.findByText("INV-2041")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Save changes" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Confirm invoice" })).toBeNull();
  expect(calls.some((c) => c.key === "GET /api/v1/documents/orders")).toBe(false);
});

test("the preview keeps its first link when the link is refreshed", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  let url = "http://files.example/first";
  fakeApi(routes({ "GET /api/v1/documents/d1/file": () => ({ status: 200, body: { url } }) }));
  const { container } = await open();
  await waitFor(() => expect(container.querySelector("iframe")).toBeTruthy());
  url = "http://files.example/second";
  await vi.advanceTimersByTimeAsync(4 * 60 * 1000 + 100);
  await waitFor(() => expect(screen.getByRole("link", { name: "Open original" }).getAttribute("href")).toBe(url));
  expect(container.querySelector("iframe")!.getAttribute("src")).toBe("http://files.example/first");
  vi.useRealTimers();
});
