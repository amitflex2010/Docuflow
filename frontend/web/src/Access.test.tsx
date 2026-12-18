import { render, screen, within } from "@testing-library/react";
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

const signedOut = { status: 401, body: { detail: "Sign in to continue." } };
const me = (permissions: string[]) => ({
  status: 200,
  body: {
    user: { id: "u1", email: "a@x.com", full_name: "Asha" },
    active_tenant_id: "t1",
    organizations: [{ id: "t1", name: "Asha Traders", roles: ["owner"] }],
    permissions,
  },
});
const settings = {
  name: "Asha Traders",
  gstin: null,
  address: null,
  timezone: "Asia/Kolkata",
  financial_year_start_month: 4,
};

afterEach(() => window.history.pushState({}, "", "/"));

test("forgot password asks for an email and gives the same neutral answer", async () => {
  const calls = fakeApi({
    "GET /api/v1/auth/me": () => signedOut,
    "POST /api/v1/auth/password-reset": () => ({ status: 202, body: { detail: "If that email has an account, a reset link is on its way." } }),
  });
  const user = userEvent.setup();
  render(<App />);
  await user.click(await screen.findByRole("button", { name: "Forgot password?" }));
  await user.type(screen.getByLabelText("Email"), "a@x.com");
  await user.click(screen.getByRole("button", { name: "Send reset link" }));
  expect(await screen.findByText(/reset link is on its way/)).toBeTruthy();
  expect(calls.find((c) => c.key === "POST /api/v1/auth/password-reset")?.body).toEqual({ email: "a@x.com" });
});

test("a reset link sets a new password", async () => {
  window.history.pushState({}, "", "/reset-password?token=abc");
  const calls = fakeApi({ "POST /api/v1/auth/password-reset/confirm": () => ({ status: 204 }) });
  const user = userEvent.setup();
  render(<App />);
  await user.type(await screen.findByLabelText("New password"), "a brand new password");
  await user.click(screen.getByRole("button", { name: "Set password" }));
  expect(await screen.findByText(/password has been changed/i)).toBeTruthy();
  expect(calls.find((c) => c.key === "POST /api/v1/auth/password-reset/confirm")?.body).toEqual({
    token: "abc",
    password: "a brand new password",
  });
});

test("an invitation link for a new person asks for a name and password", async () => {
  window.history.pushState({}, "", "/accept-invitation?token=tok");
  const calls = fakeApi({
    "POST /api/v1/invitations/lookup": () => ({
      status: 200,
      body: { email: "new@x.com", organization: "Asha Traders", account_exists: false },
    }),
    "POST /api/v1/invitations/accept": () => ({ status: 204 }),
  });
  const user = userEvent.setup();
  render(<App />);
  expect(await screen.findByRole("heading", { name: "Join Asha Traders" })).toBeTruthy();
  await user.type(screen.getByLabelText("Your name"), "Nina");
  await user.type(screen.getByLabelText("Choose a password"), "a good long password");
  await user.click(screen.getByRole("button", { name: "Join" }));
  await screen.findByText(/You have joined/);
  expect(calls.find((c) => c.key === "POST /api/v1/invitations/accept")?.body).toEqual({
    token: "tok",
    full_name: "Nina",
    password: "a good long password",
  });
});

test("an expired invitation link says so", async () => {
  window.history.pushState({}, "", "/accept-invitation?token=old");
  fakeApi({ "POST /api/v1/invitations/lookup": () => ({ status: 400, body: { detail: "This invitation link is invalid or has expired. Ask for a new one." } }) });
  render(<App />);
  expect(await screen.findByRole("alert")).toHaveProperty("textContent", "This invitation link is invalid or has expired. Ask for a new one.");
});

const settingsRoutes = (permissions: string[]) => ({
  "GET /api/v1/auth/me": () => me(permissions),
  "GET /api/v1/members": () => ({
    status: 200,
    body: [{ user_id: "u1", email: "a@x.com", full_name: "Asha", roles: ["owner"] }],
  }),
  "GET /api/v1/settings": () => ({ status: 200, body: settings }),
});

test("settings lists members, sends an invitation and saves organization details", async () => {
  const calls = fakeApi({
    ...settingsRoutes(["members.read", "members.manage", "settings.manage", "documents.read"]),
    "POST /api/v1/invitations": () => ({ status: 201, body: { detail: "Invitation sent." } }),
    "PUT /api/v1/settings": () => ({ status: 200, body: { ...settings, gstin: "27ABCDE1234F1Z5" } }),
  });
  const user = userEvent.setup();
  render(<App />);
  await user.click(await screen.findByRole("button", { name: "Settings" }));
  expect(await screen.findByText("a@x.com")).toBeTruthy();

  await user.type(screen.getByLabelText("Invite by email"), "new@x.com");
  await user.click(within(screen.getByRole("group", { name: "Roles" })).getByLabelText("auditor"));
  await user.click(screen.getByRole("button", { name: "Send invitation" }));
  expect(await screen.findByText("Invitation sent.")).toBeTruthy();
  expect(calls.find((c) => c.key === "POST /api/v1/invitations")?.body).toEqual({ email: "new@x.com", roles: ["auditor"] });

  await user.type(screen.getByLabelText("GSTIN"), "27ABCDE1234F1Z5");
  await user.click(screen.getByRole("button", { name: "Save details" }));
  expect(await screen.findByText("Saved.")).toBeTruthy();
  expect(calls.find((c) => c.key === "PUT /api/v1/settings")?.body).toEqual({
    gstin: "27ABCDE1234F1Z5",
    address: null,
    timezone: "Asia/Kolkata",
    financial_year_start_month: 4,
  });
});

test("settings is offered only to people who can use it, and read-only without settings.manage", async () => {
  fakeApi(settingsRoutes(["documents.read"]));
  render(<App />);
  await screen.findByRole("heading", { name: "Asha Traders" });
  expect(screen.queryByRole("button", { name: "Settings" })).toBeNull();
});

test("someone with members.read can view settings but not invite or save", async () => {
  fakeApi(settingsRoutes(["members.read", "documents.read"]));
  const user = userEvent.setup();
  render(<App />);
  await user.click(await screen.findByRole("button", { name: "Settings" }));
  expect(await screen.findByText("a@x.com")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Send invitation" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Save details" })).toBeNull();
});

test("role checkboxes are laid out beside their names", async () => {
  fakeApi({
    "GET /api/v1/auth/me": () => me(["members.read", "members.manage"]),
    "GET /api/v1/members": () => ({ status: 200, body: [{ user_id: "u2", email: "b@x.com", full_name: "Bina", roles: ["requester"] }] }),
    "GET /api/v1/settings": () => ({ status: 200, body: { name: "Asha Traders", gstin: null, address: null, timezone: "Asia/Kolkata", financial_year_start_month: 4 } }),
  });
  const user = userEvent.setup();
  render(<App />);
  await user.click(await screen.findByRole("button", { name: "Settings" }));
  await screen.findByRole("group", { name: "Roles for b@x.com" });
  const boxes = screen.getAllByRole("checkbox");
  expect(boxes.length).toBeGreaterThan(13);
  expect(boxes.filter((b) => !b.closest("label")?.classList.contains("check"))).toEqual([]);
});
