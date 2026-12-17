import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";
import Documents from "./pages/Documents";

type Reply = { status: number; body?: unknown };

function fakeApi(routes: Record<string, () => Reply>) {
  const calls: { key: string; body: unknown }[] = [];
  vi.stubGlobal("fetch", async (path: string, init: RequestInit = {}) => {
    const key = `${init.method ?? "GET"} ${path}`;
    calls.push({ key, body: init.body });
    const reply = routes[key]?.() ?? { status: 404, body: { detail: `no route ${key}` } };
    return new Response(reply.status === 204 ? null : JSON.stringify(reply.body ?? null), { status: reply.status });
  });
  return calls;
}

const doc = (status: string, error: string | null = null) => ({
  id: "d1", filename: "bill.pdf", content_type: "application/pdf", size_bytes: 10, status, page_count: 1, error,
  created_at: "2026-03-05T10:00:00Z",
});

const invoice = {
  invoice_number: "INV-2041", supplier_name: "Sharma Electricals", total: "2950.00", cgst: null,
  items: [{ line_number: 1, description: "Copper wire", quantity: "10.0000", unit_price: "250.0000", line_total: "2500.00" }],
};

function routes(status: string, extra: Record<string, () => Reply> = {}, inv: unknown = null, error: string | null = null) {
  return {
    "GET /api/v1/documents": () => ({ status: 200, body: [doc(status, error)] }),
    "GET /api/v1/documents/d1": () => ({
      status: 200,
      body: {
        document: doc(status, error),
        jobs: [{ id: "j1", status: "failed", attempts: 3, error: "OpenAI is busy or unreachable.", created_at: "2026-03-05T10:00:00Z", updated_at: "2026-03-05T10:01:00Z" }],
        invoice: inv,
      },
    }),
    "GET /api/v1/documents/d1/file": () => ({ status: 200, body: { url: "http://files.example/signed" } }),
    ...extra,
  };
}

const file = (name: string) => new File(["%PDF-1"], name, { type: "application/pdf" });

test("uploading sends the chosen files and shows why one was refused", async () => {
  const calls = fakeApi(
    routes("queued", {
      "POST /api/v1/documents": () => ({
        status: 422,
        body: { documents: [], rejected: [{ filename: "x.pdf", reason: "Only PDF, PNG and JPEG files are accepted." }] },
      }),
    }),
  );
  const user = userEvent.setup();
  render(<Documents canUpload />);
  await user.upload(await screen.findByLabelText("Invoice files"), [file("a.pdf"), file("x.pdf")]);
  await user.click(screen.getByRole("button", { name: "Upload" }));
  expect((await screen.findByRole("alert")).textContent).toContain("x.pdf: Only PDF, PNG and JPEG files are accepted.");
  const sent = calls.find((c) => c.key === "POST /api/v1/documents")!.body as FormData;
  expect(sent.getAll("files").map((f) => (f as File).name)).toEqual(["a.pdf", "x.pdf"]);
});

test("the list refreshes while a document is still being processed", async () => {
  let status = "processing";
  fakeApi({ "GET /api/v1/documents": () => ({ status: 200, body: [doc(status)] }) });
  render(<Documents canUpload pollMs={20} />);
  expect(await screen.findByText("Processing")).toBeTruthy();
  status = "completed";
  expect(await screen.findByText("Completed")).toBeTruthy();
});

test("opening a document shows history, fields, line items and the original", async () => {
  fakeApi(routes("completed", {}, invoice));
  const user = userEvent.setup();
  render(<Documents canUpload />);
  await user.click(await screen.findByRole("button", { name: "bill.pdf" }));
  expect(await screen.findByText("INV-2041")).toBeTruthy();
  expect(screen.getByText("Sharma Electricals")).toBeTruthy();
  expect(screen.getByText("Copper wire")).toBeTruthy();
  expect(screen.getByText(/OpenAI is busy or unreachable/)).toBeTruthy();
  const link = await screen.findByRole("link", { name: "Open original" });
  expect(link.getAttribute("href")).toBe("http://files.example/signed");
  expect(screen.queryByRole("button", { name: "Process again" })).toBeNull();
});

test("a failed document can be processed again", async () => {
  const calls = fakeApi(routes("failed", { "POST /api/v1/documents/d1/retry": () => ({ status: 202, body: null }) }, null, "Nope."));
  const user = userEvent.setup();
  render(<Documents canUpload />);
  await user.click(await screen.findByRole("button", { name: "bill.pdf" }));
  await user.click(await screen.findByRole("button", { name: "Process again" }));
  await waitFor(() => expect(calls.some((c) => c.key === "POST /api/v1/documents/d1/retry")).toBe(true));
});

test("an approver sees neither upload nor retry", async () => {
  fakeApi(routes("failed"));
  const user = userEvent.setup();
  render(<Documents canUpload={false} />);
  await user.click(await screen.findByRole("button", { name: "bill.pdf" }));
  await screen.findByRole("link", { name: "Open original" });
  expect(screen.queryByLabelText("Invoice files")).toBeNull();
  expect(screen.queryByRole("button", { name: "Process again" })).toBeNull();
});

test("a failed refresh clears its message once a later refresh succeeds", async () => {
  let calls = 0;
  let recovered = false;
  fakeApi({
    "GET /api/v1/documents": () => {
      calls += 1;
      if (calls > 1 && !recovered) return { status: 500, body: { detail: "The server had a problem." } };
      return { status: 200, body: [doc(recovered ? "completed" : "processing")] };
    },
  });
  render(<Documents canUpload pollMs={20} />);
  expect(await screen.findByRole("alert")).toHaveProperty("textContent", "The server had a problem.");
  recovered = true;
  await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
});
