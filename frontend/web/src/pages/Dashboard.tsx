import { useState } from "react";
import { api, type Me } from "../services/api";
import Documents from "./Documents";
import Settings from "./Settings";

export default function Dashboard({ me, onChange }: { me: Me; onChange: () => Promise<void> }) {
  const [error, setError] = useState("");
  const [showSettings, setShowSettings] = useState(false);
  const active = me.organizations.find((o) => o.id === me.active_tenant_id);

  async function run(action: () => Promise<void>) {
    setError("");
    try {
      await action();
      await onChange();
    } catch (problem) {
      setError((problem as Error).message);
    }
  }

  return (
    <>
      <header>
        <p className="brand">DocuFlow AI</p>
        {(me.organizations.length > 1 || !active) && (
          <label>
            Organization
            <select value={active?.id ?? ""} onChange={(e) => run(() => api.switchOrganization(e.target.value))}>
              {!active && <option value="">Choose one</option>}
              {me.organizations.map((o) => (
                <option key={o.id} value={o.id}>
                  {o.name}
                </option>
              ))}
            </select>
          </label>
        )}
        {(me.permissions.includes("members.read")) && active && (
          <button type="button" onClick={() => setShowSettings(!showSettings)}>
            Settings
          </button>
        )}
        <span>{me.user.full_name}</span>
        <button type="button" onClick={() => run(api.logout)}>
          Sign out
        </button>
      </header>
      <main className="page">
        {error && <p role="alert">{error}</p>}
        {active ? (
          <>
            <h1>{active.name}</h1>
            <p>Your role: {active.roles.map((r) => r.replace(/_/g, " ")).join(", ")}</p>
            {showSettings ? (
              <Settings key={active.id} permissions={me.permissions} />
            ) : (
              <Documents key={active.id} canUpload={me.permissions.includes("documents.upload")} />
            )}
          </>
        ) : (
          <p>Choose an organization to continue.</p>
        )}
      </main>
    </>
  );
}
