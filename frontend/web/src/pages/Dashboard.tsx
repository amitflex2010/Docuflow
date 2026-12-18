import { useState } from "react";
import { api, type Me, type Rfq } from "../services/api";
import Documents from "./Documents";
import Exceptions from "./Exceptions";
import Approvals from "./Approvals";
import Masters from "./Masters";
import PurchaseOrders from "./PurchaseOrders";
import Receipts from "./Receipts";
import Requisitions from "./Requisitions";
import Rfqs from "./Rfqs";
import Settings from "./Settings";

export default function Dashboard({ me, onChange }: { me: Me; onChange: () => Promise<void> }) {
  const [error, setError] = useState("");
  const [picked, setView] = useState("");
  const [fresh, setFresh] = useState<Rfq | null>(null); // an RFQ just drafted, to open straight away
  const active = me.organizations.find((o) => o.id === me.active_tenant_id);

  const can = (permission: string) => me.permissions.includes(permission);
  const tabs: [string, string][] = [
    ...(can("documents.read") ? [["documents", "Documents"] as [string, string]] : []),
    ...(can("requisitions.create") || can("requisitions.read_all") ? [["requisitions", "Requisitions"] as [string, string]] : []),
    ...(can("rfqs.read") ? [["rfqs", "RFQs"] as [string, string]] : []),
    ...(can("purchase_orders.read") ? [["orders", "Orders"] as [string, string]] : []),
    ...(can("receipts.read") ? [["receiving", "Receiving"] as [string, string]] : []),
    ...(can("exceptions.read") ? [["exceptions", "Differences"] as [string, string]] : []),
    ...(can("approvals.read") ? [["approvals", "Approvals"] as [string, string]] : []),
    ...(can("masters.read") ? [["masters", "Masters"] as [string, string]] : []),
    ...(can("members.read") ? [["settings", "Settings"] as [string, string]] : []),
  ];

  const view = picked || (tabs[0]?.[0] ?? ""); // until a tab is clicked, the first one this person can open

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
        <span>{me.user.full_name}</span>
        <button type="button" onClick={() => run(api.logout)}>
          Sign out
        </button>
      </header>
      <main className="page">
        {error && <p role="alert">{error}</p>}
        {active && (
          <nav>
            {tabs.map(([key, name]) => (
              <button key={key} type="button" aria-pressed={view === key} onClick={() => {
                  setFresh(null); // a tab click opens the list, not the RFQ just drafted
                  setView(key);
                }}>
                {name}
              </button>
            ))}
          </nav>
        )}
        {active ? (
          <>
            <h1>{active.name}</h1>
            <p>Your role: {active.roles.map((r) => r.replace(/_/g, " ")).join(", ")}</p>
            {view === "requisitions" && (
              <Requisitions
                key={active.id}
                userId={me.user.id}
                canCreate={can("requisitions.create")}
                onRfqCreated={
                  can("rfqs.manage")
                    ? (rfq) => {
                        setFresh(rfq);
                        setView("rfqs");
                      }
                    : undefined
                }
              />
            )}
            {view === "rfqs" && <Rfqs key={`${active.id}:${fresh?.id ?? ""}`} canManage={can("rfqs.manage")} canRecommend={can("awards.recommend")} start={fresh} onOrders={can("purchase_orders.manage") ? () => setView("orders") : undefined} />}
            {view === "orders" && <PurchaseOrders key={active.id} permissions={me.permissions} />}
            {view === "receiving" && <Receipts key={active.id} permissions={me.permissions} />}
            {view === "exceptions" && <Exceptions key={active.id} permissions={me.permissions} />}
            {view === "approvals" && <Approvals key={active.id} />}
            {view === "masters" && <Masters key={active.id} canManage={can("masters.manage")} />}
            {view === "settings" && <Settings key={active.id} permissions={me.permissions} />}
            {view === "documents" && <Documents key={active.id} canUpload={can("documents.upload")} canReview={can("invoices.review")} />}
          </>
        ) : (
          <p>Choose an organization to continue.</p>
        )}
      </main>
    </>
  );
}
