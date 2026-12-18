import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import App from "./App";
import { poll } from "./pages/PortalQuote";

type Reply = { status: number; body?: unknown };

function fakeApi(routes: Record<string, () => Reply>) {
  const calls: { key: string; body: unknown }[] = [];
  vi.stubGlobal("fetch", async (path: string, init: RequestInit = {}) => {
    const key = `${init.method ?? "GET"} ${path}`;
    calls.push({ key, body: init.body instanceof FormData ? "form" : init.body ? JSON.parse(init.body as string) : undefined });
    const reply = routes[key]?.() ?? { status: 404, body: { detail: `no route ${key}` } };
    return new Response(reply.status === 204 ? null : JSON.stringify(reply.body), { status: reply.status });
  });
  return calls;
}

beforeEach(() => {
  poll.ms = 20;
});
afterEach(() => window.history.pushState({}, "", "/"));

// ---- supplier --------------------------------------------------------------------------------------------------
const portalMe = { status: 200, body: { email: "a@acme.example", full_name: "Ravi", supplier_name: "Acme Steels", buyer_name: "Asha Traders" } };
const portalRfq = (over = {}) => ({
  id: "q1", number: "RFQ-2026-27-0001", title: "Steel for line 2", status: "published", deadline: "2099-01-10T04:30:00Z", accepting: true,
  invitation_status: "invited", buyer_name: "Asha Traders", supplier_name: "Acme Steels", specification: null, delivery_terms: null, payment_terms: null,
  lines: [{ line_no: 1, description: "Steel rod", quantity: "100.0000", unit_code: "KG", specification: null }], attachments: [], ...over,
});
const version = (over = {}) => ({
  id: "v1", version_no: 1, status: "draft", valid_until: null, delivery_days: null, warranty_months: null, payment_terms: null, freight: "0.0000",
  notes: null, edit_version: 1, subtotal: null, tax_total: null, grand_total: null, submitted_at: null, lines: [], attachments: [], preview: null, ...over,
});
const line = (over = {}) => ({
  rfq_line_no: 1, description: "Steel rod", spec_response: null, quantity: "100.0000", unit_code: "KG", unit_price: "55.5000", discount_pct: "10.0000",
  tax_rate: "18.0000", line_delivery_days: null, no_bid: false, ...over,
});
const view = (over = {}) => ({ rfq_id: "q1", can_edit: true, can_revise: false, declined: false, versions: [], ...over });
const submitted = (over = {}) =>
  version({
    status: "submitted", valid_until: "2099-03-31", delivery_days: 14, freight: "50.0000", edit_version: 3, subtotal: "4995.00", tax_total: "899.10",
    grand_total: "5944.10", submitted_at: "2026-12-20T10:00:00Z", lines: [line()], ...over,
  });

function portalRoutes(extra: Record<string, () => Reply> = {}) {
  return {
    "GET /api/v1/portal/me": () => portalMe,
    "GET /api/v1/portal/rfqs": () => ({
      status: 200,
      body: [{ id: "q1", number: "RFQ-2026-27-0001", title: "Steel for line 2", status: "published", deadline: "2099-01-10T04:30:00Z", accepting: true, invitation_status: "invited", buyer_name: "Asha Traders" }],
    }),
    "GET /api/v1/portal/rfqs/q1": () => ({ status: 200, body: portalRfq() }),
    "GET /api/v1/portal/rfqs/q1/quote": () => ({ status: 200, body: view() }),
    "GET /api/v1/portal/rfqs/q1/quote/extractions": () => ({ status: 200, body: [] }),
    "GET /api/v1/portal/rfqs/q1/clarifications": () => ({ status: 200, body: [] }),
    ...extra,
  };
}

async function openRfq() {
  window.history.pushState({}, "", "/portal");
  const user = userEvent.setup();
  render(<App />);
  await user.click(await screen.findByRole("button", { name: /Steel for line 2/ }));
  return user;
}

const fill = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });

test("a supplier fills a quote, sees live totals, saves a draft and submits after being told it is final", async () => {
  let current = view();
  const calls = fakeApi(
    portalRoutes({
      "GET /api/v1/portal/rfqs/q1/quote": () => ({ status: 200, body: current }),
      "PUT /api/v1/portal/rfqs/q1/quote": () => {
        current = view({ versions: [version({ edit_version: 2, valid_until: "2099-03-31", delivery_days: 14, freight: "50.0000", lines: [line()] })] });
        return { status: 200, body: current };
      },
      "POST /api/v1/portal/rfqs/q1/quote/submit": () => {
        current = view({ can_edit: false, can_revise: false, versions: [submitted()] });
        return { status: 200, body: current };
      },
    }),
  );
  const user = await openRfq();
  await screen.findByRole("heading", { name: "Your quote" });
  fill("Valid until", "2099-03-31");
  fill("Delivery days", "14");
  fill("Freight", "50");
  fill("Unit price, line 1", "55.50");
  fill("Discount %, line 1", "10");
  fill("Tax %, line 1", "18");
  expect(screen.getByLabelText("Quantity, line 1")).toHaveProperty("value", "100"); // prefilled from the request
  expect(screen.getByText("5944.10")).toBeTruthy(); // the same rounding as the server
  await user.click(screen.getByRole("button", { name: "Save draft" }));
  await waitFor(() => expect(calls.some((c) => c.key === "PUT /api/v1/portal/rfqs/q1/quote")).toBe(true));
  const saved = calls.find((c) => c.key === "PUT /api/v1/portal/rfqs/q1/quote")!.body as Record<string, any>;
  expect(saved).toMatchObject({ valid_until: "2099-03-31", delivery_days: 14, freight: "50", edit_version: null });
  expect(saved.lines[0]).toMatchObject({ rfq_line_no: 1, unit_price: "55.50", discount_pct: "10", tax_rate: "18", no_bid: false });

  await user.click(screen.getByRole("button", { name: "Submit quote" }));
  expect(screen.getByText(/cannot be edited afterwards/i)).toBeTruthy();
  expect(screen.getByText(/revised version while the request is open/i)).toBeTruthy();
  expect(calls.some((c) => c.key === "POST /api/v1/portal/rfqs/q1/quote/submit")).toBe(false); // not yet
  await user.click(screen.getByRole("button", { name: "Yes, submit" }));
  await waitFor(() => expect(screen.getByText(/Submitted/)).toBeTruthy());
  expect(screen.queryByRole("button", { name: "Save draft" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Submit quote" })).toBeNull();
  expect(screen.queryByLabelText("Unit price, line 1")).toBeNull();
});

test("a refused submit shows the reason in words", async () => {
  fakeApi(
    portalRoutes({
      "GET /api/v1/portal/rfqs/q1/quote": () => ({ status: 200, body: view({ versions: [version({ lines: [line()] })] }) }),
      "PUT /api/v1/portal/rfqs/q1/quote": () => ({ status: 200, body: view({ versions: [version({ lines: [line()] })] }) }),
      "POST /api/v1/portal/rfqs/q1/quote/submit": () => ({ status: 422, body: { detail: "Enter the delivery days and the date until which your prices are valid." } }),
    }),
  );
  const user = await openRfq();
  await user.click(await screen.findByRole("button", { name: "Submit quote" }));
  await user.click(screen.getByRole("button", { name: "Yes, submit" }));
  expect((await screen.findByRole("alert")).textContent).toContain("Enter the delivery days");
});

test("a stale save shows the conflict message and keeps what was typed", async () => {
  fakeApi(
    portalRoutes({
      "GET /api/v1/portal/rfqs/q1/quote": () => ({ status: 200, body: view({ versions: [version({ lines: [line()] })] }) }),
      "PUT /api/v1/portal/rfqs/q1/quote": () => ({ status: 409, body: { detail: "Your quote was changed in another window. Reload and try again." } }),
    }),
  );
  const user = await openRfq();
  await screen.findByRole("heading", { name: "Your quote" });
  fill("Delivery days", "21");
  await user.click(screen.getByRole("button", { name: "Save draft" }));
  expect((await screen.findByRole("alert")).textContent).toContain("changed in another window");
  expect(screen.getByLabelText("Delivery days")).toHaveProperty("value", "21");
});

test("a submitted version is read-only and Revise appears only when it is allowed", async () => {
  fakeApi(portalRoutes({ "GET /api/v1/portal/rfqs/q1/quote": () => ({ status: 200, body: view({ can_edit: false, can_revise: false, versions: [submitted({ warranty_months: 6, payment_terms: "Net 45", notes: "Ex-works Pune" })] }) }) }));
  await openRfq();
  expect(await screen.findByText(/Version 1/)).toBeTruthy();
  expect(screen.getByText("Total").parentElement!.textContent).toBe("Total5944.10"); // label and figure stay together
  expect(screen.getByText("Freight").parentElement!.textContent).toBe("Freight50.0000");
  expect(screen.getByText("Warranty").parentElement!.textContent).toBe("Warranty6 months");
  expect(screen.getByText("Payment").parentElement!.textContent).toBe("PaymentNet 45");
  expect(screen.getByText("Notes").parentElement!.textContent).toBe("NotesEx-works Pune");
  expect(screen.queryByRole("button", { name: "Revise" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Save draft" })).toBeNull();
});

test("Revise starts a new draft beside the submitted version", async () => {
  let current = view({ can_edit: true, can_revise: true, versions: [submitted()] });
  const calls = fakeApi(
    portalRoutes({
      "GET /api/v1/portal/rfqs/q1/quote": () => ({ status: 200, body: current }),
      "POST /api/v1/portal/rfqs/q1/quote/revise": () => {
        current = view({ versions: [submitted(), version({ id: "v2", version_no: 2, edit_version: 1, delivery_days: 14, lines: [line()] })] });
        return { status: 200, body: current };
      },
    }),
  );
  const user = await openRfq();
  expect(screen.queryByRole("button", { name: "Save draft" })).toBeNull();
  await user.click(await screen.findByRole("button", { name: "Revise" }));
  expect(await screen.findByRole("button", { name: "Save draft" })).toBeTruthy();
  expect(calls.some((c) => c.key === "POST /api/v1/portal/rfqs/q1/quote/revise")).toBe(true);
  expect(screen.getByText(/Version 1/)).toBeTruthy(); // the first stays visible
});

test("a closed request shows no edit actions", async () => {
  fakeApi(
    portalRoutes({
      "GET /api/v1/portal/rfqs/q1": () => ({ status: 200, body: portalRfq({ accepting: false, status: "closed" }) }),
      "GET /api/v1/portal/rfqs/q1/quote": () => ({ status: 200, body: view({ can_edit: false }) }),
    }),
  );
  await openRfq();
  expect(await screen.findByText(/not accepting quotes/i)).toBeTruthy();
  expect(screen.queryByRole("button", { name: /save draft|submit quote|revise|upload|decline|ask/i })).toBeNull();
});

test("a file is uploaded, read, shown beside the draft with its issues, and applied only after the click", async () => {
  let current = view({ versions: [version({ lines: [line()] })] });
  let polls = 0;
  const reading = (status: string, extra = {}) => ({
    id: "e1", attachment_id: "a1", filename: "q.pdf", status, error: null, issues: [], normalized: null, ...extra,
  });
  const calls = fakeApi(
    portalRoutes({
      "GET /api/v1/portal/rfqs/q1/quote": () => ({ status: 200, body: current }),
      "POST /api/v1/portal/rfqs/q1/quote/attachments": () => ({ status: 201, body: { attachments: [{ id: "a1", filename: "q.pdf" }], rejected: [] } }),
      "GET /api/v1/portal/rfqs/q1/quote/extractions": () => {
        polls += 1;
        if (polls < 3) return { status: 200, body: [reading("queued")] };
        return {
          status: 200,
          body: [
            reading("needs_review", {
              issues: [{ code: "unmatched_item", message: "“Hydraulic jack” could not be matched to one line of the request, so it was left out." }],
              normalized: {
                header: { valid_until: "2099-01-31", delivery_days: 10, warranty_months: 12, payment_terms: "Net 45", freight: "100" },
                lines: [{ rfq_line_no: 1, description: "Steel rod", quantity: "100", unit_code: "KG", unit_price: "50", discount_pct: "0", tax_rate: "18" }],
              },
            }),
          ],
        };
      },
      "POST /api/v1/portal/rfqs/q1/quote/extractions/e1/apply": () => {
        current = view({ versions: [version({ edit_version: 2, delivery_days: 10, valid_until: "2099-01-31", lines: [line({ unit_price: "50.0000", discount_pct: "0.0000" })] })] });
        return { status: 200, body: current };
      },
    }),
  );
  const user = await openRfq();
  await screen.findByRole("heading", { name: "Your quote" });
  await user.upload(screen.getByLabelText("Upload a quote file"), new File(["%PDF"], "q.pdf", { type: "application/pdf" }));
  expect(await screen.findByText(/reading q\.pdf/i)).toBeTruthy(); // progress while it is read
  expect(await screen.findByText(/Hydraulic jack/)).toBeTruthy(); // each issue in words
  expect(screen.getByLabelText("Delivery days")).toHaveProperty("value", ""); // nothing is filled yet
  expect(calls.some((c) => c.key.endsWith("/apply"))).toBe(false);
  await user.click(screen.getByRole("button", { name: "Use these values" }));
  await waitFor(() => expect(screen.getByLabelText("Delivery days")).toHaveProperty("value", "10"));
  expect(calls.find((c) => c.key.endsWith("/apply"))!.body).toEqual({ edit_version: 1 });
  expect(screen.getByLabelText("Unit price, line 1")).toHaveProperty("value", "50.0000");
});

test("files attached to a draft are listed, can be opened and can be removed before submitting", async () => {
  const file = { id: "a1", filename: "wrong-customer.pdf", content_type: "application/pdf", size_bytes: 10 };
  let current = view({ versions: [version({ attachments: [file] })] });
  const open = vi.fn();
  vi.stubGlobal("open", open);
  const calls = fakeApi(
    portalRoutes({
      "GET /api/v1/portal/rfqs/q1/quote": () => ({ status: 200, body: current }),
      "GET /api/v1/portal/rfqs/q1/quote/attachments/a1/file": () => ({ status: 200, body: { url: "http://files.test/a1" } }),
      "DELETE /api/v1/portal/rfqs/q1/quote/attachments/a1": () => {
        current = view({ versions: [version()] });
        return { status: 204 };
      },
    }),
  );
  const user = await openRfq();
  await user.click(await screen.findByRole("button", { name: "Open wrong-customer.pdf" }));
  await waitFor(() => expect(open).toHaveBeenCalledWith("http://files.test/a1", "_blank", "noopener"));
  await user.click(screen.getByRole("button", { name: "Remove wrong-customer.pdf" }));
  await waitFor(() => expect(screen.queryByRole("button", { name: "Remove wrong-customer.pdf" })).toBeNull());
  expect(calls.some((c) => c.key === "DELETE /api/v1/portal/rfqs/q1/quote/attachments/a1")).toBe(true);
});

test("declining asks first, because it cannot be undone", async () => {
  const calls = fakeApi(portalRoutes({ "POST /api/v1/portal/rfqs/q1/decline": () => ({ status: 204 }) }));
  const declined = () => calls.some((c) => c.key === "POST /api/v1/portal/rfqs/q1/decline");
  const user = await openRfq();
  await user.click(await screen.findByRole("button", { name: "Decline to quote" }));
  expect(screen.getByText(/cannot be undone/i)).toBeTruthy();
  expect(declined()).toBe(false);
  await user.click(screen.getByRole("button", { name: "Keep the request" }));
  expect(screen.queryByText(/cannot be undone/i)).toBeNull();
  await user.click(screen.getByRole("button", { name: "Decline to quote" }));
  await user.click(screen.getByRole("button", { name: "Yes, decline" }));
  await waitFor(() => expect(declined()).toBe(true));
});

test("a supplier answers the specification of a line and it is saved", async () => {
  const specified = portalRfq({ lines: [{ line_no: 1, description: "Steel rod", quantity: "100.0000", unit_code: "KG", specification: "Grade Fe500" }] });
  const calls = fakeApi(
    portalRoutes({
      "GET /api/v1/portal/rfqs/q1": () => ({ status: 200, body: specified }),
      "GET /api/v1/portal/rfqs/q1/quote": () => ({ status: 200, body: view({ versions: [version({ lines: [line({ spec_response: "Fe500D" })] })] }) }),
      "PUT /api/v1/portal/rfqs/q1/quote": () => ({ status: 200, body: view({ versions: [version({ lines: [line()] })] }) }),
    }),
  );
  const user = await openRfq();
  const input = await screen.findByLabelText("Your specification, line 1");
  expect(input).toHaveProperty("value", "Fe500D");
  expect(screen.getByText(/Grade Fe500/)).toBeTruthy();
  fireEvent.change(input, { target: { value: "Fe550" } });
  await user.click(screen.getByRole("button", { name: "Save draft" }));
  await waitFor(() => expect(calls.some((c) => c.key === "PUT /api/v1/portal/rfqs/q1/quote")).toBe(true));
  expect((calls.find((c) => c.key === "PUT /api/v1/portal/rfqs/q1/quote")!.body as any).lines[0].spec_response).toBe("Fe550");
});

test("after submitting, declining is no longer offered", async () => {
  let status = "viewed";
  let current = view({ versions: [version({ lines: [line()] })] });
  fakeApi(
    portalRoutes({
      "GET /api/v1/portal/rfqs/q1": () => ({ status: 200, body: portalRfq({ invitation_status: status }) }),
      "GET /api/v1/portal/rfqs/q1/quote": () => ({ status: 200, body: current }),
      "PUT /api/v1/portal/rfqs/q1/quote": () => ({ status: 200, body: current }),
      "POST /api/v1/portal/rfqs/q1/quote/submit": () => {
        status = "responded";
        current = view({ can_edit: false, versions: [submitted()] });
        return { status: 200, body: current };
      },
    }),
  );
  const user = await openRfq();
  expect(await screen.findByRole("button", { name: "Decline to quote" })).toBeTruthy();
  await user.click(await screen.findByRole("button", { name: "Submit quote" }));
  await user.click(screen.getByRole("button", { name: "Yes, submit" }));
  await waitFor(() => expect(screen.queryByRole("button", { name: "Decline to quote" })).toBeNull());
});

test("a supplier asks a question and sees it listed", async () => {
  let rows: unknown[] = [];
  const calls = fakeApi(
    portalRoutes({
      "GET /api/v1/portal/rfqs/q1/clarifications": () => ({ status: 200, body: rows }),
      "POST /api/v1/portal/rfqs/q1/clarifications": () => {
        rows = [{ id: "c1", question: "Is galvanizing included?", asked_at: "2026-12-20T10:00:00Z", answer: null, answered_at: null, mine: true }];
        return { status: 201, body: rows[0] };
      },
    }),
  );
  const user = await openRfq();
  await user.type(await screen.findByLabelText("Your question"), "Is galvanizing included?");
  await user.click(screen.getByRole("button", { name: "Ask" }));
  expect(await screen.findByText("Is galvanizing included?")).toBeTruthy();
  expect(calls.find((c) => c.key === "POST /api/v1/portal/rfqs/q1/clarifications")!.body).toEqual({ question: "Is galvanizing included?" });
});

test("a shared answer is shown without naming anyone", async () => {
  fakeApi(
    portalRoutes({
      "GET /api/v1/portal/rfqs/q1/clarifications": () => ({
        status: 200,
        body: [{ id: "c1", question: "Delivery by road?", asked_at: "2026-12-20T10:00:00Z", answer: "Yes, ex works.", answered_at: "2026-12-20T11:00:00Z", mine: false }],
      }),
    }),
  );
  await openRfq();
  expect(await screen.findByText("Yes, ex works.")).toBeTruthy();
  expect(screen.getByText(/another supplier/i)).toBeTruthy();
});

// ---- buyer ---------------------------------------------------------------------------------------------------
const me = {
  status: 200,
  body: {
    user: { id: "u1", email: "a@x.com", full_name: "Asha" },
    active_tenant_id: "t1",
    organizations: [{ id: "t1", name: "Asha Traders", roles: ["purchase_manager"] }],
    permissions: ["documents.read", "rfqs.read", "rfqs.manage", "suppliers.read"],
  },
};
const rfq = (status: string, invitations: unknown[] = []) => ({
  id: "q1", number: "RFQ-2026-27-0001", requisition_id: "r1", title: "Steel for line 2", specification: null, delivery_terms: null, payment_terms: null,
  deadline: "2027-01-10T04:30:00Z", status, version: 1, published_at: null, closed_at: null,
  lines: [{ line_no: 1, source_line_no: 1, item_id: null, description: "Steel rod", quantity: "100.0000", unit_id: "un1", unit_code: "KG", specification: null }],
  invitations,
});
const invitation = (over = {}) => ({
  id: "i1", supplier_id: "s1", supplier_name: "Acme Steels", contact_id: "c1", contact_email: "a@acme.example", status: "responded", invited_at: null,
  viewed_at: null, reminded_at: null, revision_until: null, ...over,
});
function buyerRoutes(status: string, extra: Record<string, () => Reply> = {}, invitations: unknown[] = [invitation()]) {
  const current = rfq(status, invitations);
  return {
    "GET /api/v1/auth/me": () => me,
    "GET /api/v1/documents": () => ({ status: 200, body: [] }),
    "GET /api/v1/rfqs": () => ({ status: 200, body: [current] }),
    "GET /api/v1/rfqs/q1/quotes": () => ({ status: 200, body: { sealed: true, submitted_count: 0, quotes: [] } }),
    "GET /api/v1/rfqs/q1/clarifications": () => ({ status: 200, body: [] }),
    ...extra,
  };
}
async function openBuyerRfq() {
  const user = userEvent.setup();
  render(<App />);
  await user.click(await screen.findByRole("button", { name: "RFQs" }));
  await user.click(await screen.findByRole("button", { name: /Steel for line 2/ }));
  return user;
}

test("before the RFQ closes the buyer sees only how many quotes came in", async () => {
  fakeApi(buyerRoutes("published", { "GET /api/v1/rfqs/q1/quotes": () => ({ status: 200, body: { sealed: true, submitted_count: 2, quotes: [] } }) }));
  await openBuyerRfq();
  expect(await screen.findByText(/sealed/i)).toBeTruthy();
  expect(screen.getByText(/2 suppliers have submitted/i)).toBeTruthy();
  expect(screen.queryByText(/total/i)).toBeNull();
});

test("after the RFQ closes the buyer sees each supplier's latest quote and older versions", async () => {
  const review = {
    sealed: false,
    submitted_count: 1,
    quotes: [
      {
        quote_id: "z1", supplier_id: "s1", supplier_name: "Acme Steels",
        latest: { version_no: 2, valid_until: "2099-03-31", delivery_days: 7, warranty_months: 12, payment_terms: "Net 30", freight: "50.0000", notes: "Ex-works Pune", subtotal: "4000.00", tax_total: "720.00", grand_total: "4770.00", submitted_at: "2026-12-21T10:00:00Z", lines: [], attachments: [] },
        history: [
          { version_no: 1, submitted_at: "2026-12-20T10:00:00Z", grand_total: "5944.10" },
          { version_no: 2, submitted_at: "2026-12-21T10:00:00Z", grand_total: "4770.00" },
        ],
      },
    ],
  };
  fakeApi(buyerRoutes("closed", { "GET /api/v1/rfqs/q1/quotes": () => ({ status: 200, body: review }) }));
  await openBuyerRfq();
  const section = (await screen.findByRole("heading", { name: "Quotes" })).closest("section")!;
  expect(await within(section).findByText("4770.00", { selector: "strong" })).toBeTruthy();
  expect(within(section).getByText(/latest: version 2/i)).toBeTruthy();
  expect(within(section).getByText(/version 1/i)).toBeTruthy();
  expect(within(section).getByText("5944.10")).toBeTruthy();
  const shown = (label: string) => screen.getByText(label).parentElement!.textContent;
  expect(shown("Total")).toBe("Total4770.00");
  // Every term the supplier committed to, not only the total.
  expect(shown("Subtotal")).toBe("Subtotal4000.00");
  expect(shown("Tax")).toBe("Tax720.00");
  expect(shown("Freight")).toBe("Freight50.0000");
  expect(shown("Warranty")).toBe("Warranty12 months");
  expect(shown("Notes")).toBe("NotesEx-works Pune");
});

test("the buyer allows one supplier to revise, with a reason", async () => {
  const calls = fakeApi(
    buyerRoutes("closed", {
      "POST /api/v1/rfqs/q1/invitations/i1/allow-revision": () => ({ status: 200, body: rfq("closed", [invitation({ revision_until: "2099-01-05T10:00:00Z" })]) }),
    }),
  );
  const user = await openBuyerRfq();
  await user.click(await screen.findByRole("button", { name: "Allow revision" }));
  expect(screen.getByLabelText("Days (1 to 7)")).toHaveProperty("value", "2");
  await user.click(screen.getByRole("button", { name: "Allow" }));
  expect(calls.some((c) => c.key.endsWith("allow-revision"))).toBe(false); // a reason is required first
  await user.type(screen.getByLabelText("Reason"), "Corrected specification");
  await user.click(screen.getByRole("button", { name: "Allow" }));
  await waitFor(() => expect(calls.some((c) => c.key.endsWith("allow-revision"))).toBe(true));
  expect(calls.find((c) => c.key.endsWith("allow-revision"))!.body).toEqual({ days: 2, reason: "Corrected specification" });
  expect(await screen.findByText(/may revise until/i)).toBeTruthy();
});

test("the buyer answers a question and chooses whether everyone sees the answer", async () => {
  let rows: unknown[] = [
    { id: "c1", supplier_id: "s1", supplier_name: "Acme Steels", question: "Is galvanizing included?", asked_at: "2026-12-20T10:00:00Z", answer: null, answered_at: null, share_with_all: false },
  ];
  const calls = fakeApi(
    buyerRoutes("published", {
      "GET /api/v1/rfqs/q1/clarifications": () => ({ status: 200, body: rows }),
      "POST /api/v1/rfqs/q1/clarifications/c1/answer": () => {
        rows = [{ ...(rows[0] as object), answer: "Yes, hot-dip.", answered_at: "2026-12-20T11:00:00Z", share_with_all: true }];
        return { status: 200, body: rows[0] };
      },
    }),
  );
  const user = await openBuyerRfq();
  expect(await screen.findByText("Is galvanizing included?")).toBeTruthy();
  expect(screen.getByText(/Acme Steels asked/)).toBeTruthy();
  await user.type(screen.getByLabelText("Answer"), "Yes, hot-dip.");
  await user.click(screen.getByLabelText("Share this answer with all suppliers"));
  await user.click(screen.getByRole("button", { name: "Send answer" }));
  await waitFor(() => expect(screen.queryByRole("button", { name: "Send answer" })).toBeNull());
  expect(calls.find((c) => c.key.endsWith("/answer"))!.body).toEqual({ answer: "Yes, hot-dip.", share_with_all: true });
  expect(screen.getByText("Yes, hot-dip.")).toBeTruthy();
  expect(screen.getByText(/shared with all suppliers/i)).toBeTruthy();
});
