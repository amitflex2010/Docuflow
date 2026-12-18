import { useCallback, useEffect, useState, type FormEvent } from "react";
import { receiptApi, type Balance, type Inspection, type Receipt, type ReceivableOrder, type StoredFile } from "../services/api";

const STATE: Record<string, string> = { draft: "Draft, not yet posted", posted: "Posted", reversed: "Reversed", discarded: "Discarded" };
const QUALITY: Record<string, string> = { awaiting: "Waiting for inspection", partial: "Partly inspected", complete: "Inspected" };
export const RECEIVED: Record<string, string> = { none: "", partial: "Partly received", full: "Fully received" };

const day = (value: string) => new Date(`${value}T00:00:00`).toLocaleDateString();
const plain = (value: string) => String(Number(value));

const itemName = (lines: { rfq_line_no: number; description: string }[], number: number) =>
  lines.find((l) => l.rfq_line_no === number)?.description ?? `Line ${number}`;

type Open = { order: ReceivableOrder } | { receipt: string; problem?: string } | null;

export default function Receipts({ permissions }: { permissions: string[] }) {
  const [open, setOpen] = useState<Open>(null);
  const back = () => setOpen(null);
  if (open && "order" in open)
    return <Receive order={open.order} permissions={permissions} onBack={back} onSaved={(receipt, problem) => setOpen({ receipt, problem })} />;
  if (open) return <Detail id={open.receipt} problem={open.problem} permissions={permissions} onBack={back} />;
  return <List onOrder={(order) => setOpen({ order })} onReceipt={(receipt) => setOpen({ receipt })} />;
}

function List({ onOrder, onReceipt }: { onOrder: (order: ReceivableOrder) => void; onReceipt: (id: string) => void }) {
  const [orders, setOrders] = useState<ReceivableOrder[] | null>(null);
  const [receipts, setReceipts] = useState<Receipt[] | null>(null);
  const [page, setPage] = useState(1);
  const [error, setError] = useState("");
  useEffect(() => {
    receiptApi.orders().then(setOrders, (problem) => setError((problem as Error).message));
  }, []);
  useEffect(() => {
    receiptApi.list(page).then(setReceipts, (problem) => setError((problem as Error).message));
  }, [page]);
  return (
    <section>
      <h2>Orders to receive against</h2>
      {error && <p role="alert">{error}</p>}
      {orders && orders.length === 0 && <p>No accepted orders.</p>}
      <ul>
        {(orders ?? []).map((o) => (
          <li key={o.id}>
            <button type="button" className="link" onClick={() => onOrder(o)}>
              {o.number}
            </button>{" "}
            <small>
              {o.supplier_name} · expected {day(o.expected_delivery)} {RECEIVED[o.receipt_status]}
            </small>
          </li>
        ))}
      </ul>
      <h2>Goods receipts</h2>
      {receipts && receipts.length === 0 && <p>Nothing received yet.</p>}
      <ul>
        {(receipts ?? []).map((r) => (
          <li key={r.id}>
            <button type="button" className="link" onClick={() => onReceipt(r.id)}>
              {r.number}
            </button>{" "}
            <small>
              {r.order_number} · {r.supplier_name} · {day(r.received_on)} · {STATE[r.status]}
              {r.status === "posted" ? ` · ${QUALITY[r.inspection_status]}` : ""}
            </small>
          </li>
        ))}
      </ul>
      {page > 1 && (
        <button type="button" className="link" onClick={() => setPage(page - 1)}>
          Newer
        </button>
      )}
      {receipts && receipts.length === 50 && (
        <button type="button" className="link" onClick={() => setPage(page + 1)}>
          Older
        </button>
      )}
    </section>
  );
}

export function Balances({ lines }: { lines: Balance[] }) {
  return (
    <div className="scroll">
      <table aria-label="Received so far">
        <thead>
          <tr>
            {["Item", "Ordered", "Received", "Balance", "Accepted", "Rejected", "To inspect"].map((h) => (
              <th key={h}>{h}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {lines.map((l) => (
            <tr key={l.rfq_line_no}>
              <td>
                <span>{l.description}</span>
                {l.unit_code && <small>{l.unit_code}</small>}
              </td>
              {[l.ordered, l.received, l.balance, l.accepted, l.rejected, l.undecided].map((value, i) => (
                <td key={i}>{plain(value)}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Receive({ order, permissions, onBack, onSaved }: {
  order: ReceivableOrder; permissions: string[]; onBack: () => void; onSaved: (id: string, problem?: string) => void;
}) {
  const today = new Date().toLocaleDateString("en-CA"); // yyyy-mm-dd in this computer's time zone
  const [head, setHead] = useState({ received_on: today, challan_number: "", notes: "" });
  const [quantity, setQuantity] = useState<Record<number, string>>({});
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function save(post: boolean) {
    const lines = order.lines
      .filter((l) => Number(quantity[l.rfq_line_no]) > 0)
      .map((l) => ({ rfq_line_no: l.rfq_line_no, quantity: quantity[l.rfq_line_no] }));
    if (!lines.length) return setError("Enter the quantity received.");
    setError("");
    setBusy(true); // one click is one receipt
    let made: Receipt;
    try {
      made = await receiptApi.create({
        order_id: order.id, received_on: head.received_on, challan_number: head.challan_number || null, notes: head.notes || null, lines,
      });
    } catch (problem) {
      setBusy(false);
      return setError((problem as Error).message);
    }
    if (!post) return onSaved(made.id);
    try {
      await receiptApi.post(made.id, null);
      onSaved(made.id);
    } catch (problem) {
      onSaved(made.id, (problem as Error).message); // saved as a draft: show it, and why it was not posted
    }
  }

  return (
    <section>
      <button type="button" className="link" onClick={onBack}>
        Back to receiving
      </button>
      <h2>
        {order.number} · {order.supplier_name}
      </h2>
      {error && <p role="alert">{error}</p>}
      <Balances lines={order.lines} />
      {order.schedule.length > 0 && (
        <p>Expected: {order.schedule.map((s) => `${plain(s.quantity)} of ${itemName(order.lines, s.rfq_line_no)} by ${day(s.due_date)}`).join("; ")}</p>
      )}
      {order.notices.map((n) => (
        <p key={n.id}>
          Dispatch notice {n.challan_number}, sent {day(n.dispatched_on)}
          {n.transporter ? ` by ${n.transporter}` : ""}: {n.lines.map((l) => `${plain(l.quantity)} ${l.unit_code ?? ""} ${l.description}`).join(", ")}
        </p>
      ))}
      {permissions.includes("receipts.record") && (
        <form
          onSubmit={(e: FormEvent) => {
            e.preventDefault();
            save(true);
          }}
        >
          <label>
            Received on
            <input type="date" value={head.received_on} max={today} required onChange={(e) => setHead({ ...head, received_on: e.target.value })} />
          </label>
          <label>
            Challan number
            <input value={head.challan_number} maxLength={100} onChange={(e) => setHead({ ...head, challan_number: e.target.value })} />
          </label>
          <label>
            Remarks
            <input value={head.notes} maxLength={1000} onChange={(e) => setHead({ ...head, notes: e.target.value })} />
          </label>
          {order.lines.map((l) => (
            <label key={l.rfq_line_no}>
              Quantity of {l.description}
              <input type="number" min={0} step="any" value={quantity[l.rfq_line_no] ?? ""} onChange={(e) => setQuantity({ ...quantity, [l.rfq_line_no]: e.target.value })} />
            </label>
          ))}
          <button type="submit" disabled={busy}>
            Receive goods
          </button>{" "}
          <button type="button" disabled={busy} onClick={() => save(false)}>
            Save as draft
          </button>
        </form>
      )}
    </section>
  );
}

/** Files on a receipt or on one of its inspections. */
function Files({ label, list, upload, link, remove }: {
  label: string;
  list: () => Promise<StoredFile[]>;
  upload?: (files: File[]) => Promise<unknown>;
  link: (id: string) => Promise<{ url: string }>;
  remove?: (id: string) => Promise<void>;
}) {
  const [files, setFiles] = useState<StoredFile[]>([]);
  const [error, setError] = useState("");
  const [round, setRound] = useState(0);
  useEffect(() => {
    list().then(setFiles, (problem) => setError((problem as Error).message));
    // list is a new function on every render; it is read again only after a change
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [round]);

  async function act(action: () => Promise<unknown>) {
    setError("");
    try {
      await action();
    } catch (problem) {
      setError((problem as Error).message);
    }
    setRound((n) => n + 1);
  }

  return (
    <div>
      {error && <p role="alert">{error}</p>}
      <ul>
        {files.map((f) => (
          <li key={f.id}>
            <button type="button" className="link" onClick={() => act(async () => window.open((await link(f.id)).url, "_blank", "noopener"))}>
              {f.filename}
            </button>{" "}
            {remove && (
              <button type="button" className="link" onClick={() => act(() => remove(f.id))}>
                Remove
              </button>
            )}
          </li>
        ))}
      </ul>
      {upload && (
        <label>
          {label}
          <input
            type="file"
            multiple
            accept=".pdf,.png,.jpg,.jpeg,.xlsx"
            onChange={(e) => {
              const chosen = Array.from(e.target.files ?? []);
              e.target.value = "";
              if (chosen.length) act(() => upload(chosen));
            }}
          />
        </label>
      )}
    </div>
  );
}

function Detail({ id, problem, permissions, onBack }: { id: string; problem?: string; permissions: string[]; onBack: () => void }) {
  const [receipt, setReceipt] = useState<Receipt | null>(null);
  const [inspections, setInspections] = useState<Inspection[]>([]);
  const [error, setError] = useState(problem ?? "");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const record = permissions.includes("receipts.record");
  const override = permissions.includes("receipts.override");
  const inspect = permissions.includes("inspections.record");

  const load = useCallback(async () => {
    try {
      setReceipt(await receiptApi.get(id));
      setInspections(await receiptApi.inspections(id));
    } catch (failure) {
      setError((failure as Error).message);
    }
  }, [id]);
  useEffect(() => {
    load();
  }, [load]);

  async function act(action: () => Promise<unknown>) {
    setError("");
    setBusy(true);
    try {
      await action();
      setReason("");
      await load();
    } catch (failure) {
      setError((failure as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const live = receipt && (receipt.status === "draft" || receipt.status === "posted");
  const inspected = inspections.some((i) => i.status === "posted");

  return (
    <section>
      <button type="button" className="link" onClick={onBack}>
        Back to receiving
      </button>
      {error && <p role="alert">{error}</p>}
      {receipt && (
        <>
          <h2>
            {receipt.number} · {receipt.supplier_name}
          </h2>
          <p>
            {receipt.order_number} · received {day(receipt.received_on)} · {STATE[receipt.status]}
            {receipt.status === "posted" ? ` · ${QUALITY[receipt.inspection_status]}` : ""}
          </p>
          {receipt.challan_number && <p>Challan: {receipt.challan_number}</p>}
          {receipt.notes && <p>Remarks: {receipt.notes}</p>}
          {receipt.override_reason && <p>More than ordered was kept: {receipt.override_reason}</p>}
          {receipt.reversal_reason && <p role="status">Reversed: {receipt.reversal_reason}</p>}
          <ul>
            {receipt.lines.map((l) => (
              <li key={l.rfq_line_no}>
                {l.description}: {plain(l.quantity)} {l.unit_code ?? ""}
                {receipt.status === "posted" && ` · accepted ${plain(l.accepted)}, rejected ${plain(l.rejected)}, to inspect ${plain(l.undecided)}`}
              </li>
            ))}
          </ul>
          <Files
            label="Add challan or photographs"
            list={() => receiptApi.files(id)}
            upload={record && live ? (files) => receiptApi.upload(`/receipts/${id}`, files) : undefined}
            link={(file) => receiptApi.fileLink(`/receipts/${id}`, file)}
            remove={record && receipt.status === "draft" ? (file) => receiptApi.removeFile(id, file) : undefined}
          />
          {receipt.status === "draft" && (record || override) && (
            <div>
              {override && (
                <label>
                  Reason, if this is more than ordered
                  <input value={reason} maxLength={1000} onChange={(e) => setReason(e.target.value)} />
                </label>
              )}
              <button type="button" disabled={busy} onClick={() => act(() => receiptApi.post(id, reason.trim() || null))}>
                Post receipt
              </button>{" "}
              {record && (
                <button type="button" className="link" disabled={busy} onClick={() => act(() => receiptApi.discard(id))}>
                  Discard draft
                </button>
              )}
            </div>
          )}
          {receipt.status === "posted" && (record || override) && !inspected && (
            <div>
              <label>
                Reason for reversing
                <input value={reason} maxLength={1000} onChange={(e) => setReason(e.target.value)} />
              </label>
              <button
                type="button"
                disabled={busy}
                onClick={() => (reason.trim() ? act(() => receiptApi.reverse(id, reason.trim())) : setError("Give a reason first."))}
              >
                Reverse receipt
              </button>
            </div>
          )}
          {inspections.length > 0 && <h3>Inspections</h3>}
          {inspections.map((i) => (
            <InspectionView key={i.id} inspection={i} lines={receipt.lines} canInspect={inspect} busy={busy} onReverse={(why) => act(() => receiptApi.reverseInspection(i.id, why))} />
          ))}
          {inspect && receipt.status === "posted" && receipt.lines.some((l) => Number(l.undecided) > 0) && (
            <Inspect key={inspections.length} receipt={receipt} busy={busy} onSave={(body) => act(() => receiptApi.inspect(body))} />
          )}
        </>
      )}
    </section>
  );
}

function InspectionView({ inspection, lines, canInspect, busy, onReverse }: {
  inspection: Inspection; lines: Receipt["lines"]; canInspect: boolean; busy: boolean; onReverse: (reason: string) => void;
}) {
  const [reason, setReason] = useState("");
  const posted = inspection.status === "posted";
  return (
    <div>
      <p>
        {new Date(inspection.inspected_at).toLocaleString()} · {posted ? "Posted" : `Reversed: ${inspection.reversal_reason}`}
        {inspection.notes ? ` · ${inspection.notes}` : ""}
      </p>
      <ul>
        {inspection.lines.map((l) => (
          <li key={l.rfq_line_no}>
            {itemName(lines, l.rfq_line_no)}: inspected {plain(l.inspected)}, accepted {plain(l.accepted)}, rejected {plain(l.rejected)}, held{" "}
            {plain(l.pending)}
            {l.rejection_reason ? ` · ${l.rejection_reason}` : ""}
          </li>
        ))}
      </ul>
      <Files
        label="Add evidence (it cannot be removed)"
        list={() => receiptApi.inspectionFiles(inspection.id)}
        upload={canInspect && posted ? (files) => receiptApi.upload(`/inspections/${inspection.id}`, files) : undefined}
        link={(file) => receiptApi.fileLink(`/inspections/${inspection.id}`, file)}
      />
      {canInspect && posted && (
        <div>
          <label>
            Reason for reversing this inspection
            <input value={reason} maxLength={1000} onChange={(e) => setReason(e.target.value)} />
          </label>
          <button type="button" disabled={busy || !reason.trim()} onClick={() => onReverse(reason.trim())}>
            Reverse inspection
          </button>
        </div>
      )}
    </div>
  );
}

type Result = { accepted: string; rejected: string; pending: string; reason: string };
const OUTCOMES = [["accepted", "Accepted"], ["rejected", "Rejected"], ["pending", "Held"]] as const;

function Inspect({ receipt, busy, onSave }: { receipt: Receipt; busy: boolean; onSave: (body: object) => void }) {
  const open = receipt.lines.filter((l) => Number(l.undecided) > 0);
  const [results, setResults] = useState<Record<number, Result>>({});
  const [notes, setNotes] = useState("");
  const [error, setError] = useState("");
  const of = (line: number) => results[line] ?? { accepted: "", rejected: "", pending: "", reason: "" };
  const set = (line: number, change: Partial<Result>) => setResults({ ...results, [line]: { ...of(line), ...change } });

  function submit(event: FormEvent) {
    event.preventDefault();
    const lines = open
      .map((l) => {
        const r = of(l.rfq_line_no);
        const total = Number(r.accepted || 0) + Number(r.rejected || 0) + Number(r.pending || 0);
        return {
          rfq_line_no: l.rfq_line_no, inspected: String(Number(total.toFixed(4))), accepted: r.accepted || "0",
          rejected: r.rejected || "0", pending: r.pending || "0", rejection_reason: r.reason || null,
        };
      })
      .filter((l) => Number(l.inspected) > 0);
    if (!lines.length) return setError("Enter what was accepted, rejected or held.");
    setError("");
    onSave({ receipt_id: receipt.id, notes: notes || null, lines });
  }

  return (
    <form onSubmit={submit}>
      <h3>Inspect</h3>
      {error && <p role="alert">{error}</p>}
      {open.map((l) => (
        <fieldset key={l.rfq_line_no}>
          <legend>
            {l.description}: {plain(l.undecided)} {l.unit_code ?? ""} waiting
          </legend>
          {OUTCOMES.map(([key, name]) => (
            <label key={key}>
              {name} of {l.description}
              <input type="number" min={0} step="any" value={of(l.rfq_line_no)[key]} onChange={(e) => set(l.rfq_line_no, { [key]: e.target.value })} />
            </label>
          ))}
          <label>
            Why rejected, {l.description}
            <input value={of(l.rfq_line_no).reason} maxLength={1000} onChange={(e) => set(l.rfq_line_no, { reason: e.target.value })} />
          </label>
        </fieldset>
      ))}
      <label>
        Inspection notes (not shown to the supplier)
        <input value={notes} maxLength={1000} onChange={(e) => setNotes(e.target.value)} />
      </label>
      <button type="submit" disabled={busy}>
        Record inspection
      </button>
    </form>
  );
}
