import { useCallback, useEffect, useState } from "react";
import { portalApi, type PortalOrder, type PortalOrderItem } from "../services/api";
import { VersionView } from "./PurchaseOrders";

const STATE: Record<string, string> = {
  sent: "Waiting for your answer",
  acknowledged: "You accepted",
  change_requested: "You asked for a change",
  rejected_by_supplier: "You rejected it",
  revision_pending: "The buyer is revising it",
  cancelled: "Cancelled",
  closed: "Closed",
};
const NOTICE: Record<string, string> = {
  acknowledged: "You accepted this order.",
  change_requested: "You asked for a change.",
  rejected_by_supplier: "You rejected this order.",
  revision_pending: "The buyer is revising this order. Wait for the new version.",
  cancelled: "This order was cancelled. Do not act on it.",
  closed: "This order is closed.",
};

export function PortalOrderList({ onOpen }: { onOpen: (id: string) => void }) {
  const [rows, setRows] = useState<PortalOrderItem[] | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    portalApi.orders().then(setRows, (problem) => setError((problem as Error).message));
  }, []);
  return (
    <section>
      <h2>Purchase orders</h2>
      {error && <p role="alert">{error}</p>}
      {rows && rows.length === 0 && <p>No purchase orders yet.</p>}
      <ul>
        {(rows ?? []).map((r) => (
          <li key={r.id}>
            <button type="button" className="link" onClick={() => onOpen(r.id)}>
              {r.number}
            </button>{" "}
            <small>
              {r.buyer_name} · {STATE[r.status] ?? r.status} · INR {r.total}
            </small>
          </li>
        ))}
      </ul>
    </section>
  );
}

export function PortalOrderDetail({ id, onBack }: { id: string; onBack: () => void }) {
  const [order, setOrder] = useState<PortalOrder | null>(null);
  const [note, setNote] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => portalApi.order(id).then(setOrder, (problem) => setError((problem as Error).message)), [id]);
  useEffect(() => {
    load();
  }, [load]);

  async function answer(decision: "accepted" | "rejected" | "change_requested") {
    if (decision !== "accepted" && !note.trim()) {
      setError("Say why in the note.");
      return;
    }
    setError("");
    setBusy(true);
    try {
      setOrder(await portalApi.answerOrder(id, { version_no: order!.sent_version, decision, note: note.trim() || null }));
    } catch (problem) {
      setError((problem as Error).message);
      await load(); // the order has moved on: show where it stands now
    } finally {
      setBusy(false);
    }
  }

  async function download(version: number) {
    try {
      window.open((await portalApi.orderPdf(id, version)).url, "_blank", "noopener");
    } catch (problem) {
      setError((problem as Error).message);
    }
  }

  const sent = order?.versions.find((v) => v.version_no === order.sent_version);

  return (
    <section>
      <button type="button" className="link" onClick={onBack}>
        Back
      </button>
      {error && <p role="alert">{error}</p>}
      {order && sent && (
        <>
          <h2>{order.number}</h2>
          <p>
            {order.buyer_name} · version {sent.version_no}
          </p>
          {NOTICE[order.status] && <p role="status">{NOTICE[order.status]}</p>}
          {sent.change_reason && <p>What changed: {sent.change_reason}</p>}
          <VersionView version={sent} />
          {order.status === "sent" && (
            <div>
              <label>
                Note to the buyer
                <input value={note} maxLength={1000} onChange={(e) => setNote(e.target.value)} />
              </label>
              <button type="button" disabled={busy} onClick={() => answer("accepted")}>
                Accept order
              </button>{" "}
              <button type="button" disabled={busy} onClick={() => answer("change_requested")}>
                Request a change
              </button>{" "}
              <button type="button" disabled={busy} onClick={() => answer("rejected")}>
                Reject order
              </button>
            </div>
          )}
          <h3>Documents</h3>
          <ul>
            {order.versions.map((v) => (
              <li key={v.version_no}>
                <button type="button" className="link" onClick={() => download(v.version_no)}>
                  PDF of version {v.version_no}
                </button>{" "}
                {v.status === "superseded" && <small>replaced</small>}
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}
