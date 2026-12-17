import { useCallback, useEffect, useState } from "react";
import Dashboard from "./pages/Dashboard";
import Login from "./pages/Login";
import Register from "./pages/Register";
import AcceptInvite from "./pages/AcceptInvite";
import ResetPassword from "./pages/ResetPassword";
import Portal from "./pages/Portal";
import { api, ApiError, type Me } from "./services/api";

type State = { kind: "loading" } | { kind: "signed-out" } | { kind: "error"; message: string } | { kind: "ready"; me: Me };

export default function App() {
  const link = new URLSearchParams(window.location.search).get("token");
  if (window.location.pathname === "/portal" || window.location.pathname.startsWith("/portal/")) return <Portal />;
  if (link && window.location.pathname === "/reset-password") return <ResetPassword token={link} />;
  if (link && window.location.pathname === "/accept-invitation") return <AcceptInvite token={link} />;
  return <Main />;
}

function Main() {
  const [state, setState] = useState<State>({ kind: "loading" });
  const [registering, setRegistering] = useState(false);

  const load = useCallback(async () => {
    try {
      setState({ kind: "ready", me: await api.me() });
    } catch (problem) {
      // Only a 401 means "signed out"; anything else is a fault to report.
      if (problem instanceof ApiError && problem.status === 401) {
        setRegistering(false);
        setState({ kind: "signed-out" });
      } else {
        setState({ kind: "error", message: (problem as Error).message });
      }
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  if (state.kind === "loading") return <p className="page">Loading…</p>;
  if (state.kind === "error")
    return (
      <main className="card">
        <p role="alert">{state.message}</p>
        <button type="button" onClick={load}>
          Try again
        </button>
      </main>
    );
  if (state.kind === "ready") return <Dashboard me={state.me} onChange={load} />;
  return registering ? (
    <Register onDone={load} onSwitch={() => setRegistering(false)} />
  ) : (
    <Login onDone={load} onSwitch={() => setRegistering(true)} />
  );
}
