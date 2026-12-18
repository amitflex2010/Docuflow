import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";
import App from "./App";

const me = {
  user: { id: "u1", email: "a@x.com", full_name: "Asha" },
  active_tenant_id: "t1",
  organizations: [{ id: "t1", name: "Asha Traders", roles: ["owner"] }],
  permissions: ["documents.upload", "documents.read"],
};

type Reply = { status: number; body?: unknown };

/** Stand-in for the API: each "METHOD path" maps to a function returning the reply. */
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

test("a signed-out visitor sees the sign-in form", async () => {
  fakeApi({ "GET /api/v1/auth/me": () => signedOut });
  render(<App />);
  expect(await screen.findByRole("heading", { name: "Sign in" })).toBeTruthy();
});

test("registering shows the dashboard with the organization name", async () => {
  let registered = false;
  const calls = fakeApi({
    "GET /api/v1/auth/me": () => (registered ? { status: 200, body: me } : signedOut),
    "POST /api/v1/auth/register": () => {
      registered = true;
      return { status: 201, body: { user_id: "u1", tenant_id: "t1" } };
    },
  });
  const user = userEvent.setup();
  render(<App />);
  await user.click(await screen.findByRole("button", { name: "Create an account" }));
  await user.type(screen.getByLabelText("Your name"), "Asha");
  await user.type(screen.getByLabelText("Organization name"), "Asha Traders");
  await user.type(screen.getByLabelText("Email"), "a@x.com");
  await user.type(screen.getByLabelText("Password"), "correct horse battery");
  await user.click(screen.getByRole("button", { name: "Create account" }));
  expect(await screen.findByRole("heading", { name: "Asha Traders" })).toBeTruthy();
  expect(calls.find((c) => c.key === "POST /api/v1/auth/register")?.body).toEqual({
    full_name: "Asha",
    organization_name: "Asha Traders",
    email: "a@x.com",
    password: "correct horse battery",
  });
});

test("a refused sign-in shows the server's message", async () => {
  fakeApi({
    "GET /api/v1/auth/me": () => signedOut,
    "POST /api/v1/auth/login": () => ({ status: 401, body: { detail: "Email or password is incorrect." } }),
  });
  const user = userEvent.setup();
  render(<App />);
  await user.type(await screen.findByLabelText("Email"), "a@x.com");
  await user.type(screen.getByLabelText("Password"), "wrong password");
  await user.click(screen.getByRole("button", { name: "Sign in" }));
  expect((await screen.findByRole("alert")).textContent).toBe("Email or password is incorrect.");
});

test("choosing another organization switches the session", async () => {
  let active = "t1";
  const organizations = [...me.organizations, { id: "t2", name: "Asha Exports", roles: ["owner"] }];
  const calls = fakeApi({
    "GET /api/v1/auth/me": () => ({ status: 200, body: { ...me, active_tenant_id: active, organizations } }),
    "PUT /api/v1/session/tenant": () => {
      active = "t2";
      return { status: 204 };
    },
  });
  const user = userEvent.setup();
  render(<App />);
  await user.selectOptions(await screen.findByLabelText("Organization"), "t2");
  expect(await screen.findByRole("heading", { name: "Asha Exports" })).toBeTruthy();
  expect(calls.find((c) => c.key === "PUT /api/v1/session/tenant")?.body).toEqual({ tenant_id: "t2" });
});

test("signing out returns to the sign-in form", async () => {
  let signedIn = true;
  fakeApi({
    "GET /api/v1/auth/me": () => (signedIn ? { status: 200, body: me } : signedOut),
    "POST /api/v1/auth/logout": () => {
      signedIn = false;
      return { status: 204 };
    },
  });
  const user = userEvent.setup();
  render(<App />);
  await user.click(await screen.findByRole("button", { name: "Sign out" }));
  expect(await screen.findByRole("heading", { name: "Sign in" })).toBeTruthy();
});

test("an unreachable server is reported, not shown as signed out", async () => {
  vi.stubGlobal("fetch", async () => {
    throw new TypeError("network down");
  });
  render(<App />);
  await waitFor(() => expect(screen.getByRole("alert").textContent).toBe("Could not reach the server."));
});

test("someone who cannot read documents starts on a screen they can read", async () => {
  const buyer = { ...me, organizations: [{ id: "t1", name: "Asha Traders", roles: ["purchase_manager"] }], permissions: ["requisitions.create", "rfqs.read"] };
  const calls = fakeApi({
    "GET /api/v1/auth/me": () => ({ status: 200, body: buyer }),
    "GET /api/v1/requisitions": () => ({ status: 200, body: [] }),
  });
  render(<App />);
  const tab = await screen.findByRole("button", { name: "Requisitions" });
  expect(tab.getAttribute("aria-pressed")).toBe("true");
  expect(screen.queryByRole("button", { name: "Documents" })).toBeNull();
  expect(calls.some((c) => c.key === "GET /api/v1/documents")).toBe(false);
});
