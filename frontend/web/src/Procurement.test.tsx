import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";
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

const me = (permissions: string[]) => ({
  status: 200,
  body: {
    user: { id: "u1", email: "a@x.com", full_name: "Asha" },
    active_tenant_id: "t1",
    organizations: [{ id: "t1", name: "Asha Traders", roles: ["owner"] }],
    permissions,
  },
});
const ALL = [
  "documents.read",
  "members.read",
  "masters.read",
  "masters.manage",
  "suppliers.read",
  "suppliers.manage",
  "requisitions.create",
  "approvals.read",
  "members.manage",
  "settings.manage",
];
const reqRow = (status = "draft", extra = {}) => ({
  id: "r1",
  number: status === "draft" ? null : "PR-2026-27-0001",
  title: "Steel for line 2",
  requester_id: "u1",
  department_id: "d1",
  cost_centre_id: null,
  needed_by: "2027-01-10",
  priority: "normal",
  justification: null,
  status,
  version: 1,
  lines: [{ line_no: 1, item_id: null, description: "Steel rod", quantity: "100.0000", unit_id: "un1", estimated_unit_price: "55.50", specification: null }],
  total_estimate: "5550.00",
  ...extra,
});
const lookups = {
  "GET /api/v1/departments": () => ({ status: 200, body: [{ id: "d1", name: "Stores", head_user_id: null, member_ids: ["u1"] }] }),
  "GET /api/v1/units": () => ({ status: 200, body: [{ id: "un1", code: "KG", name: "Kilogram" }] }),
  "GET /api/v1/cost-centres": () => ({ status: 200, body: [] }),
  "GET /api/v1/items": () => ({ status: 200, body: [] }),
};

test("a requester creates a draft with two lines", async () => {
  const calls = fakeApi({
    "GET /api/v1/auth/me": () => me(ALL),
    "GET /api/v1/requisitions": () => ({ status: 200, body: [] }),
    ...lookups,
    "POST /api/v1/requisitions": () => ({ status: 201, body: reqRow() }),
  });
  const user = userEvent.setup();
  render(<App />);
  await user.click(await screen.findByRole("button", { name: "Requisitions" }));
  await user.click(await screen.findByRole("button", { name: "New requisition" }));
  await user.type(screen.getByLabelText("Title"), "Steel for line 2");
  await user.selectOptions(screen.getByLabelText("Department"), "d1");
  await user.type(screen.getByLabelText("Needed by"), "2027-01-10");
  await user.type(screen.getByLabelText("Description 1"), "Steel rod");
  await user.type(screen.getByLabelText("Quantity 1"), "100");
  await user.selectOptions(screen.getByLabelText("Unit 1"), "un1");
  await user.type(screen.getByLabelText("Estimated price 1"), "55.50");
  await user.click(screen.getByRole("button", { name: "Add line" }));
  await user.type(screen.getByLabelText("Description 2"), "Bolts");
  await user.type(screen.getByLabelText("Quantity 2"), "40");
  await user.selectOptions(screen.getByLabelText("Unit 2"), "un1");
  await user.click(screen.getByRole("button", { name: "Save draft" }));
  expect(await screen.findByText("Steel for line 2")).toBeTruthy();
  expect(calls.find((c) => c.key === "POST /api/v1/requisitions")?.body).toEqual({
    title: "Steel for line 2",
    department_id: "d1",
    cost_centre_id: null,
    needed_by: "2027-01-10",
    priority: "normal",
    justification: null,
    lines: [
      { description: "Steel rod", quantity: "100", unit_id: "un1", estimated_unit_price: "55.50" },
      { description: "Bolts", quantity: "40", unit_id: "un1", estimated_unit_price: null },
    ],
  });
});

test("a draft is submitted from its detail view", async () => {
  let status = "draft";
  const calls = fakeApi({
    "GET /api/v1/auth/me": () => me(ALL),
    "GET /api/v1/requisitions": () => ({ status: 200, body: [reqRow(status)] }),
    "POST /api/v1/requisitions/r1/submit": () => {
      status = "submitted";
      return { status: 200, body: reqRow("submitted") };
    },
    "GET /api/v1/requisitions/r1/comments": () => ({ status: 200, body: [] }),
    "GET /api/v1/requisitions/r1/approval": () => ({ status: 200, body: [] }),
    ...lookups,
  });
  const user = userEvent.setup();
  render(<App />);
  await user.click(await screen.findByRole("button", { name: "Requisitions" }));
  await user.click(await screen.findByRole("button", { name: /Steel for line 2/ }));
  await user.click(await screen.findByRole("button", { name: "Submit for approval" }));
  expect(await screen.findByText(/PR-2026-27-0001/)).toBeTruthy();
  expect(calls.some((c) => c.key === "POST /api/v1/requisitions/r1/submit")).toBe(true);
});

test("an approver approves from the inbox, and reject needs a reason", async () => {
  let items = [{ task_id: "k1", requisition_id: "r1", number: "PR-2026-27-0001", title: "Steel for line 2", total_estimate: "5550.00", needed_by: "2027-01-10" }];
  const calls = fakeApi({
    "GET /api/v1/auth/me": () => me(ALL),
    "GET /api/v1/approvals/inbox": () => ({ status: 200, body: items }),
    "POST /api/v1/approvals/tasks/k1/approve": () => {
      items = [];
      return { status: 200, body: { detail: "Done." } };
    },
  });
  const user = userEvent.setup();
  render(<App />);
  await user.click(await screen.findByRole("button", { name: "Approvals" }));
  const row = await screen.findByRole("listitem");
  await user.click(within(row).getByRole("button", { name: "Reject" }));
  expect(await screen.findByRole("alert")).toHaveProperty("textContent", "Give a reason for rejecting or returning.");
  expect(calls.some((c) => c.key.includes("/reject"))).toBe(false);
  await user.click(within(row).getByRole("button", { name: "Approve" }));
  expect(await screen.findByText("Nothing is waiting for you.")).toBeTruthy();
  expect(calls.find((c) => c.key === "POST /api/v1/approvals/tasks/k1/approve")?.body).toEqual({ reason: null });
});

test("navigation shows only what the person may use", async () => {
  fakeApi({ "GET /api/v1/auth/me": () => me(["documents.read", "masters.read"]) });
  render(<App />);
  await screen.findByRole("heading", { name: "Asha Traders" });
  expect(screen.queryByRole("button", { name: "Approvals" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Settings" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Requisitions" })).toBeNull();
  expect(screen.getByRole("button", { name: "Masters" })).toBeTruthy();
});

test("masters creates a supplier and an item", async () => {
  const suppliers: unknown[] = [];
  const items: unknown[] = [];
  const calls = fakeApi({
    "GET /api/v1/auth/me": () => me(ALL),
    ...lookups,
    "GET /api/v1/suppliers": () => ({ status: 200, body: suppliers }),
    "GET /api/v1/items": () => ({ status: 200, body: items }),
    "POST /api/v1/suppliers": () => {
      suppliers.push({ id: "s1", name: "Shree Steel", status: "pending", gstin: null });
      return { status: 201, body: suppliers[0] };
    },
    "POST /api/v1/items": () => {
      items.push({ id: "i1", code: "RM-1", name: "Steel rod" });
      return { status: 201, body: items[0] };
    },
  });
  const user = userEvent.setup();
  render(<App />);
  await user.click(await screen.findByRole("button", { name: "Masters" }));
  await user.type(await screen.findByLabelText("Supplier name"), "Shree Steel");
  await user.click(screen.getByRole("button", { name: "Add supplier" }));
  expect(await screen.findByText("Shree Steel")).toBeTruthy();
  expect(calls.find((c) => c.key === "POST /api/v1/suppliers")?.body).toEqual({ name: "Shree Steel", gstin: null });
  await user.type(screen.getByLabelText("Item code"), "RM-1");
  await user.type(screen.getByLabelText("Item name"), "Steel rod");
  await user.selectOptions(screen.getByLabelText("Item unit"), "un1");
  await user.click(screen.getByRole("button", { name: "Add item" }));
  expect(await screen.findByText("Steel rod")).toBeTruthy();
  expect(calls.find((c) => c.key === "POST /api/v1/items")?.body).toEqual({ code: "RM-1", name: "Steel rod", unit_id: "un1" });
});

test("settings can change a person's roles and remove them", async () => {
  const members = [
    { user_id: "u1", email: "a@x.com", full_name: "Asha", roles: ["owner"] },
    { user_id: "u2", email: "b@x.com", full_name: "Bala", roles: ["auditor"] },
  ];
  const calls = fakeApi({
    "GET /api/v1/auth/me": () => me(ALL),
    "GET /api/v1/members": () => ({ status: 200, body: members }),
    "GET /api/v1/settings": () => ({ status: 200, body: { name: "Asha Traders", gstin: null, address: null, timezone: "Asia/Kolkata", financial_year_start_month: 4 } }),
    "PUT /api/v1/members/u2/roles": () => ({ status: 200, body: { ...members[1], roles: ["auditor", "requester"] } }),
    "DELETE /api/v1/members/u2": () => ({ status: 204 }),
  });
  const user = userEvent.setup();
  render(<App />);
  await user.click(await screen.findByRole("button", { name: "Settings" }));
  const row = (await screen.findByText("b@x.com")).closest("li")!;
  await user.click(within(row).getByLabelText("b@x.com: requester"));
  await user.click(within(row).getByRole("button", { name: "Save roles" }));
  await screen.findByText("Roles saved.");
  expect(calls.find((c) => c.key === "PUT /api/v1/members/u2/roles")?.body).toEqual({ roles: ["auditor", "requester"] });
  await user.click(within(row).getByRole("button", { name: "Remove" }));
  await vi.waitFor(() => expect(calls.some((c) => c.key === "DELETE /api/v1/members/u2")).toBe(true));
});

test("a returned requisition can be edited and saved again", async () => {
  const returned = reqRow("returned", { number: "PR-2026-27-0001", version: 3 });
  const calls = fakeApi({
    "GET /api/v1/auth/me": () => me(ALL),
    "GET /api/v1/requisitions": () => ({ status: 200, body: [returned] }),
    "GET /api/v1/requisitions/r1/comments": () => ({ status: 200, body: [] }),
    "GET /api/v1/requisitions/r1/approval": () => ({
      status: 200,
      body: [{ id: "a1", status: "returned", tasks: [{ id: "k1", status: "returned", reason: "Add quotes" }] }],
    }),
    "PUT /api/v1/requisitions/r1": () => ({ status: 200, body: { ...returned, title: "Steel with quotes", version: 4 } }),
    ...lookups,
  });
  const user = userEvent.setup();
  render(<App />);
  await user.click(await screen.findByRole("button", { name: "Requisitions" }));
  await user.click(await screen.findByRole("button", { name: /Steel for line 2/ }));
  expect(await screen.findByText("Add quotes")).toBeTruthy();
  await user.click(screen.getByRole("button", { name: "Edit" }));
  const title = await screen.findByLabelText("Title");
  await user.clear(title);
  await user.type(title, "Steel with quotes");
  await user.click(screen.getByRole("button", { name: "Save draft" }));
  expect(await screen.findByRole("heading", { name: "Steel with quotes" })).toBeTruthy();
  expect(calls.find((c) => c.key === "PUT /api/v1/requisitions/r1")?.body).toMatchObject({ title: "Steel with quotes", version: 3 });
});

test("masters creates a department with a head and members", async () => {
  const departments: unknown[] = [];
  const calls = fakeApi({
    "GET /api/v1/auth/me": () => me(ALL),
    ...lookups,
    "GET /api/v1/departments": () => ({ status: 200, body: departments }),
    "GET /api/v1/suppliers": () => ({ status: 200, body: [] }),
    "GET /api/v1/members": () => ({
      status: 200,
      body: [
        { user_id: "u1", email: "a@x.com", full_name: "Asha", roles: ["owner"] },
        { user_id: "u2", email: "b@x.com", full_name: "Bala", roles: ["requester"] },
        { user_id: "u3", email: "c@x.com", full_name: "Chitra", roles: ["department_head"] },
      ],
    }),
    "POST /api/v1/departments": () => {
      const row = { id: "d9", name: "Stores", head_user_id: "u3", member_ids: [] };
      departments.push(row);
      return { status: 201, body: row };
    },
    "PUT /api/v1/departments/d9/members": () => {
      departments[0] = { id: "d9", name: "Stores", head_user_id: "u3", member_ids: ["u2", "u3"] };
      return { status: 200, body: departments[0] };
    },
  });
  const user = userEvent.setup();
  render(<App />);
  await user.click(await screen.findByRole("button", { name: "Masters" }));
  await user.type(await screen.findByLabelText("Department name"), "Stores");
  await user.selectOptions(screen.getByLabelText("Department head"), "u3");
  await user.click(screen.getByLabelText("Member: b@x.com"));
  await user.click(screen.getByRole("button", { name: "Add department" }));
  expect(await screen.findByText(/Stores/)).toBeTruthy();
  expect(calls.find((c) => c.key === "POST /api/v1/departments")?.body).toEqual({ name: "Stores", head_user_id: "u3" });
  // The head always belongs to the department, so people raising requisitions there can be approved.
  expect(calls.find((c) => c.key === "PUT /api/v1/departments/d9/members")?.body).toEqual({ user_ids: ["u2", "u3"] });
});
