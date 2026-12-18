import { useCallback, useEffect, useState, type FormEvent } from "react";
import { portalApi, type NoticeInput, type PortalInvoice, type PortalOrder, type PortalOrderItem } from "../services/api";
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
          {order.receipts?.length > 0 && (
            <>
              <h3>What the buyer has received</h3>
              <ul>
                {order.receipts.map((r) => (
                  <li key={r.rfq_line_no}>
                    {r.description}: received {Number(r.received)} {r.unit_code ?? ""}, rejected {Number(r.rejected)}
                  </li>
                ))}
              </ul>
            </>
          )}
          {order.notices?.length > 0 && <h3>Your dispatch notices</h3>}
          {(order.notices ?? []).map((n) => (
            <p key={n.id}>
              {n.challan_number}: {n.lines.map((l) => `${Number(l.quantity)} ${l.unit_code ?? ""} ${l.description}`).join(", ")}
            </p>
          ))}
          {order.status === "acknowledged" && (
            <Dispatch
              key={order.notices?.length ?? 0}
              lines={sent.lines}
              onSend={async (body) => {
                setError("");
                try {
                  setOrder(await portalApi.notify(id, body));
                } catch (problem) {
                  setError((problem as Error).message);
                }
              }}
            />
          )}
          <Invoices
            invoices={order.invoices ?? []}
            canSend={order.can_invoice}
            onSend={async (file) => {
              setError("");
              try {
                setOrder(await portalApi.sendInvoice(id, file));
                return true;
              } catch (problem) {
                setError((problem as Error).message);
                return false;
              }
            }}
          />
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

function standing(invoice: PortalInvoice) {
  if (invoice.state === "rejected") return `Rejected: ${invoice.reason}`;
  if (invoice.state === "accepted") return ["Accepted", invoice.invoice_number, invoice.total && `INR ${invoice.total}`].filter(Boolean).join(" · ");
  return invoice.state === "received" ? "Received" : "Being checked";
}

function Invoices({ invoices, canSend, onSend }: { invoices: PortalInvoice[]; canSend: boolean; onSend: (file: File) => Promise<boolean> }) {
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const file = (form.elements.namedItem("invoice") as HTMLInputElement).files?.[0];
    if (!file) return;
    setBusy(true);
    if (await onSend(file)) form.reset();
    setBusy(false);
  }

  if (!canSend && invoices.length === 0) return null;
  return (
    <>
      <h3>Your invoices</h3>
      <ul>
        {invoices.map((invoice) => (
          <li key={invoice.id}>
            {invoice.filename} — {standing(invoice)}
          </li>
        ))}
      </ul>
      {canSend && (
        <form className="upload" onSubmit={submit}>
          <label>
            Invoice file
            <input type="file" name="invoice" accept=".pdf,.png,.jpg,.jpeg" />
          </label>
          <button type="submit" disabled={busy}>
            Send invoice
          </button>
          <small>PDF, PNG or JPEG, up to 10 MB and 20 pages.</small>
        </form>
      )}
    </>
  );
}

function Dispatch({ lines, onSend }: { lines: { line_no: number; description: string }[]; onSend: (body: NoticeInput) => Promise<void> }) {
  const [head, setHead] = useState({ challan_number: "", dispatched_on: "", expected_on: "", transporter: "", notes: "" });
  const [quantity, setQuantity] = useState<Record<number, string>>({});
  const [busy, setBusy] = useState(false);
  const set = (key: keyof typeof head) => (e: { target: { value: string } }) => setHead({ ...head, [key]: e.target.value });

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true); // one click is one notice
    await onSend({
      challan_number: head.challan_number, dispatched_on: head.dispatched_on, expected_on: head.expected_on || null,
      transporter: head.transporter || null, notes: head.notes || null,
      lines: lines.filter((l) => Number(quantity[l.line_no]) > 0).map((l) => ({ line_no: l.line_no, quantity: quantity[l.line_no] })),
    });
    setBusy(false);
  }

  return (
    <form onSubmit={submit}>
      <h3>Tell the buyer goods are on the way</h3>
      <label>
        Challan number
        <input value={head.challan_number} maxLength={100} required onChange={set("challan_number")} />
      </label>
      <label>
        Dispatched on
        <input type="date" value={head.dispatched_on} required onChange={set("dispatched_on")} />
      </label>
      <label>
        Expected to arrive
        <input type="date" value={head.expected_on} min={head.dispatched_on} onChange={set("expected_on")} />
      </label>
      <label>
        Transporter
        <input value={head.transporter} maxLength={1000} onChange={set("transporter")} />
      </label>
      <label>
        Note
        <input value={head.notes} maxLength={1000} onChange={set("notes")} />
      </label>
      {lines.map((l) => (
        <label key={l.line_no}>
          Sending of {l.description}
          <input type="number" min={0} step="any" value={quantity[l.line_no] ?? ""} onChange={(e) => setQuantity({ ...quantity, [l.line_no]: e.target.value })} />
        </label>
      ))}
      <button type="submit" disabled={busy}>
        Send dispatch notice
      </button>
    </form>
  );
}
