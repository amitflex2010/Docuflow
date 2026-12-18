import { useEffect, useState, type FormEvent } from "react";
import { orderApi, type Notice, type OrderDetail, type OrderDraft, type OrderRow, type OrderVersion, type ScheduleRow } from "../services/api";
import { Balances, RECEIVED } from "./Receipts";

export const ORDER_STATE: Record<string, string> = {
  draft: "Draft",
  approval_pending: "Waiting for approval",
  approved: "Approved, not sent",
  sent: "Waiting for the supplier",
  acknowledged: "Accepted by the supplier",
  change_requested: "Supplier asked for a change",
  rejected_by_supplier: "Rejected by the supplier",
  revision_pending: "Being revised",
  cancelled: "Cancelled",
  closed: "Closed",
};
const DECISION: Record<string, string> = { accepted: "Accepted", rejected: "Rejected", change_requested: "Asked for a change" };
const APPROVAL: Record<string, string> = { pending: "Waiting", approved: "Approved", rejected: "Rejected", returned: "Returned" };
const REVISABLE = ["sent", "acknowledged", "change_requested", "rejected_by_supplier"];
const ENDED = ["cancelled", "closed"];

const day = (value: string) => new Date(`${value}T00:00:00`).toLocaleDateString();
const plain = (value: string) => String(Number(value)); // "90.0000" reads and edits as "90"

export default function PurchaseOrders({ permissions }: { permissions: string[] }) {
  const [openId, setOpenId] = useState<string | null>(null);
  if (openId) return <Detail id={openId} permissions={permissions} onBack={() => setOpenId(null)} />;
  return <List onOpen={setOpenId} />;
}

function List({ onOpen }: { onOpen: (id: string) => void }) {
  const [status, setStatus] = useState("");
  const [page, setPage] = useState(1);
  const [rows, setRows] = useState<OrderRow[] | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    orderApi.list(status, page).then(setRows, (problem) => setError((problem as Error).message));
  }, [status, page]);
  return (
    <section>
      <h2>Purchase orders</h2>
      {error && <p role="alert">{error}</p>}
      <label>
        Status
        <select
          value={status}
          onChange={(e) => {
            setStatus(e.target.value);
            setPage(1);
          }}
        >
          <option value="">All</option>
          {Object.entries(ORDER_STATE).map(([key, name]) => (
            <option key={key} value={key}>
              {name}
            </option>
          ))}
        </select>
      </label>
      {rows && rows.length === 0 && <p>No purchase orders.</p>}
      {rows && rows.length > 0 && (
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th>Order</th>
                <th>Supplier</th>
                <th>Status</th>
                <th>Total (INR)</th>
                <th>Expected</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.id}>
                  <td>
                    <button type="button" className="link" onClick={() => onOpen(row.id)}>
                      {row.number}
                    </button>
                  </td>
                  <td>{row.supplier_name}</td>
                  <td>{ORDER_STATE[row.status] ?? row.status}</td>
                  <td>{row.total}</td>
                  <td>{day(row.expected_delivery)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {page > 1 && (
        <button type="button" className="link" onClick={() => setPage(page - 1)}>
          Newer
        </button>
      )}
      {rows && rows.length === 50 && (
        <button type="button" className="link" onClick={() => setPage(page + 1)}>
          Older
        </button>
      )}
    </section>
  );
}

function Detail({ id, permissions, onBack }: { id: string; permissions: string[]; onBack: () => void }) {
  const [order, setOrder] = useState<OrderDetail | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [dirty, setDirty] = useState(false);
  const [reason, setReason] = useState("");
  const manage = permissions.includes("purchase_orders.manage");
  const approve = permissions.includes("purchase_orders.approve");

  useEffect(() => {
    orderApi.get(id).then(setOrder, (problem) => setError((problem as Error).message));
  }, [id]);

  async function act(action: () => Promise<OrderDetail>) {
    setError("");
    setBusy(true); // one click is one request
    try {
      setOrder(await action());
      setDirty(false);
      setReason("");
    } catch (problem) {
      setError((problem as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const withReason = (action: (why: string) => Promise<OrderDetail>) => () =>
    reason.trim() ? act(() => action(reason.trim())) : setError("Give a reason first.");

  async function download(version: number) {
    try {
      window.open((await orderApi.pdf(id, version)).url, "_blank", "noopener");
    } catch (problem) {
      setError((problem as Error).message);
    }
  }

  const version = order?.versions.find((v) => v.version_no === order.current_version);
  const editable = !!order && manage && ["draft", "revision_pending"].includes(order.status) && version?.status === "draft";
  const unsentRevision = !!order?.sent_version && order.current_version !== order.sent_version;
  const canDiscard = !!order && manage && unsentRevision && ["revision_pending", "approved"].includes(order.status);
  const canRevise = !!order && manage && REVISABLE.includes(order.status);
  const goodsIn = !!order?.receipt_status && order.receipt_status !== "none"; // then it can only be closed
  const canCancel = !!order && !goodsIn && !ENDED.includes(order.status) && (order.sent_version ? approve : manage);
  const canClose = !!order && approve && (order.status === "acknowledged" || (goodsIn && REVISABLE.includes(order.status)));

  return (
    <section>
      <button type="button" className="link" onClick={onBack}>
        Back to purchase orders
      </button>
      {error && <p role="alert">{error}</p>}
      {order && version && (
        <>
          <h2>
            {order.number} · {order.supplier_name}
          </h2>
          <p>
            <span>{ORDER_STATE[order.status] ?? order.status}</span> · version {order.current_version}
            {goodsIn ? ` · ${RECEIVED[order.receipt_status]}` : ""}
          </p>
          {order.email_problem && <p role="alert">The last email to the supplier could not be delivered. Tell them another way.</p>}
          {order.closed_reason && (
            <p role="status">
              {ORDER_STATE[order.status]}: {order.closed_reason}
            </p>
          )}
          {["draft", "revision_pending", "approval_pending"].includes(order.status) && order.differences.length > 0 && (
            <>
              <h3>Different from the award</h3>
              <ul>
                {order.differences.map((line) => (
                  <li key={line}>{line}</li>
                ))}
              </ul>
            </>
          )}
          {editable ? (
            <DraftForm
              key={`${version.version_no}:${version.edit_version}`}
              version={version}
              busy={busy}
              onDirty={() => setDirty(true)}
              onSave={(body) => act(() => orderApi.saveDraft(id, body))}
            />
          ) : (
            <VersionView version={version} />
          )}
          {editable && (
            <p>
              <button type="button" disabled={busy || dirty} onClick={() => act(() => orderApi.submit(id))}>
                Submit
              </button>{" "}
              {dirty && <small>Save your changes first.</small>}
            </p>
          )}
          {manage && order.status === "approved" && (
            <p>
              <button type="button" disabled={busy} onClick={() => act(() => orderApi.send(id))}>
                Send to supplier
              </button>
            </p>
          )}
          {(canRevise || canCancel || canClose) && (
            <div>
              <label>
                Reason
                <input value={reason} maxLength={1000} onChange={(e) => setReason(e.target.value)} />
              </label>
              <p>
                <small>A revision reason is printed on the new order. A cancel or close reason is not shown to the supplier.</small>
              </p>
              {canRevise && (
                <button type="button" disabled={busy} onClick={withReason((why) => orderApi.revise(id, why))}>
                  Revise
                </button>
              )}{" "}
              {canCancel && (
                <button type="button" disabled={busy} onClick={withReason((why) => orderApi.cancel(id, why))}>
                  Cancel order
                </button>
              )}{" "}
              {canClose && (
                <button type="button" disabled={busy} onClick={withReason((why) => orderApi.close(id, why))}>
                  Close order
                </button>
              )}
            </div>
          )}
          {canDiscard && (
            <p>
              <button type="button" className="link" disabled={busy} onClick={() => act(() => orderApi.discard(id))}>
                Discard this revision
              </button>
            </p>
          )}
          {order.responses.length > 0 && (
            <>
              <h3>Supplier's answers</h3>
              <ul>
                {order.responses.map((r) => (
                  <li key={r.version_no}>
                    Version {r.version_no}: {DECISION[r.decision] ?? r.decision}
                    {r.answered_by ? ` by ${r.answered_by}` : ""} on {new Date(r.created_at).toLocaleString()}
                    {r.note ? ` · ${r.note}` : ""}
                  </li>
                ))}
              </ul>
            </>
          )}
          {!!order.sent_version && <Delivery order={order} canSchedule={manage && !ENDED.includes(order.status)} />}
          <h3>Versions</h3>
          <ul>
            {order.versions.map((v) => (
              <li key={v.version_no}>
                Version {v.version_no}: {v.status.replace(/_/g, " ")} · INR {v.total}
                {v.change_reason ? ` · ${v.change_reason}` : ""}{" "}
                {(v.status === "sent" || v.status === "superseded") && (
                  <button type="button" className="link" onClick={() => download(v.version_no)}>
                    PDF of version {v.version_no}
                  </button>
                )}
                {v.approvals.map((a, i) => (
                  <small key={i}>
                    {" "}
                    {APPROVAL[a.status] ?? a.status}
                    {a.reason ? `: ${a.reason}` : ""}
                  </small>
                ))}
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}

export function VersionView({ version }: { version: Omit<OrderVersion, "approvals" | "edit_version"> }) {
  return (
    <>
      <p>
        Deliver to: {version.delivery_address} · expected {day(version.expected_delivery)}
      </p>
      {version.delivery_terms && <p>Delivery: {version.delivery_terms}</p>}
      {version.payment_terms && <p>Payment: {version.payment_terms}</p>}
      {version.notes && <p>Notes: {version.notes}</p>}
      <div className="scroll">
        <table>
          <thead>
            <tr>
              <th>Item</th>
              <th>Quantity</th>
              <th>Rate (INR)</th>
              <th>Disc %</th>
              <th>GST %</th>
              <th>Amount (INR)</th>
            </tr>
          </thead>
          <tbody>
            {version.lines.map((l) => (
              <tr key={l.line_no}>
                <td>
                  <span>{l.description}</span>
                  {l.specification && <small>{l.specification}</small>}
                </td>
                <td>
                  {plain(l.quantity)} {l.unit_code ?? ""}
                </td>
                <td>{plain(l.unit_price)}</td>
                <td>{plain(l.discount_pct)}</td>
                <td>{plain(l.tax_rate)}</td>
                <td>{l.amount}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p>
        Net {version.net_total} · GST {version.tax_total} · Freight {version.freight} · Total INR {version.total}
      </p>
    </>
  );
}

const FIGURES = [
  ["quantity", "Quantity"],
  ["unit_price", "Rate"],
  ["discount_pct", "Discount %"],
  ["tax_rate", "GST %"],
] as const;

function DraftForm({ version, busy, onDirty, onSave }: { version: OrderVersion; busy: boolean; onDirty: () => void; onSave: (body: OrderDraft) => void }) {
  const [head, setHead] = useState({
    delivery_address: version.delivery_address,
    delivery_terms: version.delivery_terms ?? "",
    payment_terms: version.payment_terms ?? "",
    expected_delivery: version.expected_delivery,
    notes: version.notes ?? "",
    freight: version.freight,
  });
  const [lines, setLines] = useState(() =>
    version.lines.map((l) => ({
      line_no: l.line_no,
      description: l.description,
      keep: true,
      quantity: plain(l.quantity),
      unit_price: plain(l.unit_price),
      discount_pct: plain(l.discount_pct),
      tax_rate: plain(l.tax_rate),
    })),
  );

  const set = (key: keyof typeof head) => (e: { target: { value: string } }) => {
    setHead({ ...head, [key]: e.target.value });
    onDirty();
  };
  const setLine = (line_no: number, change: object) => {
    setLines(lines.map((l) => (l.line_no === line_no ? { ...l, ...change } : l)));
    onDirty();
  };

  function submit(event: FormEvent) {
    event.preventDefault();
    onSave({
      ...head,
      delivery_terms: head.delivery_terms || null,
      payment_terms: head.payment_terms || null,
      notes: head.notes || null,
      edit_version: version.edit_version,
      lines: lines.filter((l) => l.keep).map(({ keep: _keep, description: _description, ...l }) => l),
    });
  }

  return (
    <form onSubmit={submit}>
      <label>
        Delivery address
        <input value={head.delivery_address} onChange={set("delivery_address")} />
      </label>
      <label>
        Expected delivery
        <input type="date" value={head.expected_delivery} onChange={set("expected_delivery")} required />
      </label>
      <label>
        Delivery terms
        <input value={head.delivery_terms} onChange={set("delivery_terms")} />
      </label>
      <label>
        Payment terms
        <input value={head.payment_terms} onChange={set("payment_terms")} />
      </label>
      <label>
        Notes to the supplier
        <input value={head.notes} onChange={set("notes")} />
      </label>
      <label>
        Freight (INR)
        <input type="number" min={0} step="any" value={head.freight} onChange={set("freight")} required />
      </label>
      <div className="scroll">
        <table>
          <thead>
            <tr>
              <th>Item</th>
              {FIGURES.map(([key, name]) => (
                <th key={key}>{name}</th>
              ))}
              <th>Keep</th>
            </tr>
          </thead>
          <tbody>
            {lines.map((l) => (
              <tr key={l.line_no}>
                <td>{l.description}</td>
                {FIGURES.map(([key, name]) => (
                  <td key={key}>
                    <input
                      type="number"
                      min={0}
                      step="any"
                      aria-label={`${name} for line ${l.line_no}`}
                      value={l[key]}
                      required={l.keep}
                      onChange={(e) => setLine(l.line_no, { [key]: e.target.value })}
                    />
                  </td>
                ))}
                <td>
                  <input type="checkbox" aria-label={`Keep line ${l.line_no}`} checked={l.keep} onChange={(e) => setLine(l.line_no, { keep: e.target.checked })} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <button type="submit" disabled={busy}>
        Save changes
      </button>
    </form>
  );
}

const tidy = (rows: ScheduleRow[]) => rows.map((r) => ({ ...r, quantity: plain(r.quantity) })); // 50.0000 reads as 50

/** What has arrived, what the supplier says is coming, and when the buyer expects it. */
function Delivery({ order, canSchedule }: { order: OrderDetail; canSchedule: boolean }) {
  const sent = order.versions.find((v) => v.version_no === order.sent_version)!;
  const [rows, setRows] = useState<ScheduleRow[]>([]);
  const [notices, setNotices] = useState<Notice[]>([]);
  const [message, setMessage] = useState("");
  useEffect(() => {
    const failed = (problem: unknown) => setMessage((problem as Error).message);
    orderApi.schedule(order.id).then((found) => setRows(tidy(found)), failed);
    orderApi.notices(order.id).then(setNotices, failed);
  }, [order.id]);

  const set = (at: number, change: Partial<ScheduleRow>) => setRows(rows.map((r, i) => (i === at ? { ...r, ...change } : r)));

  async function save(event: FormEvent) {
    event.preventDefault();
    try {
      setRows(tidy(await orderApi.saveSchedule(order.id, rows)));
      setMessage("Schedule saved.");
    } catch (problem) {
      setMessage((problem as Error).message);
    }
  }

  return (
    <>
      <h3>Delivery</h3>
      {message && <p role="status">{message}</p>}
      {(order.balances ?? []).some((l) => Number(l.received) > 0) && <Balances lines={order.balances} />}
      {notices.map((n) => (
        <p key={n.id}>
          Dispatch notice {n.challan_number}, sent {day(n.dispatched_on)}
          {n.expected_on ? `, due ${day(n.expected_on)}` : ""}
          {n.transporter ? ` by ${n.transporter}` : ""}: {n.lines.map((l) => `${plain(l.quantity)} ${l.unit_code ?? ""} ${l.description}`).join(", ")}
          {n.notes ? ` · ${n.notes}` : ""}
        </p>
      ))}
      <form onSubmit={save}>
        {rows.map((r, at) => (
          <p key={at}>
            <select aria-label={`Due item ${at + 1}`} value={r.rfq_line_no} disabled={!canSchedule} onChange={(e) => set(at, { rfq_line_no: Number(e.target.value) })}>
              {sent.lines.map((l) => (
                <option key={l.rfq_line_no} value={l.rfq_line_no}>
                  {l.description}
                </option>
              ))}
            </select>{" "}
            <input type="date" aria-label={`Due date ${at + 1}`} value={r.due_date} required disabled={!canSchedule} onChange={(e) => set(at, { due_date: e.target.value })} />{" "}
            <input type="number" min={0} step="any" aria-label={`Due quantity ${at + 1}`} value={r.quantity} required disabled={!canSchedule} onChange={(e) => set(at, { quantity: e.target.value })} />{" "}
            {canSchedule && (
              <button type="button" className="link" onClick={() => setRows(rows.filter((_, i) => i !== at))}>
                Remove
              </button>
            )}
          </p>
        ))}
        {canSchedule && (
          <p>
            <button type="button" className="link" onClick={() => setRows([...rows, { rfq_line_no: sent.lines[0].rfq_line_no, due_date: "", quantity: "" }])}>
              Add a date
            </button>{" "}
            <button type="submit">Save schedule</button>
          </p>
        )}
      </form>
    </>
  );
}
