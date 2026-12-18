import { useEffect, useState, type FormEvent } from "react";
import { documentsApi, type DocumentDetail, type Invoice, type InvoiceInput, type Item, type OrderChoice } from "../services/api";

export const FIELDS: [string, string][] = [
  ["invoice_number", "Invoice number"],
  ["invoice_date", "Invoice date"],
  ["due_date", "Due date"],
  ["po_number", "PO number"],
  ["supplier_name", "Supplier"],
  ["supplier_gstin", "Supplier GSTIN"],
  ["supplier_address", "Supplier address"],
  ["supplier_state", "Supplier state"],
  ["buyer_name", "Buyer"],
  ["buyer_gstin", "Buyer GSTIN"],
  ["buyer_address", "Buyer address"],
  ["buyer_state", "Buyer state"],
  ["currency", "Currency"],
  ["taxable_amount", "Taxable amount"],
  ["discount", "Discount"],
  ["cgst", "CGST"],
  ["sgst", "SGST"],
  ["igst", "IGST"],
  ["cess", "Cess"],
  ["round_off", "Round-off"],
  ["total", "Total"],
];
const DATES = ["invoice_date", "due_date"];
const COLUMNS: [keyof Item, string][] = [
  ["description", "Description"],
  ["hsn_sac", "HSN/SAC"],
  ["quantity", "Quantity"],
  ["unit", "Unit"],
  ["unit_price", "Unit price"],
  ["discount", "Discount"],
  ["tax_rate", "Tax %"],
  ["line_total", "Line total"],
];
const label = (field: string) => FIELDS.find(([key]) => key === field)?.[1] ?? { items: "Line items", order: "Purchase order", document_type: "Kind of document" }[field] ?? field;

type Line = Record<string, string>;
const text = (value: unknown) => (value == null ? "" : String(value));
const orNull = (value: string) => value.trim() || null;

function initial(invoice: Invoice | null) {
  const values: Record<string, string> = { document_type: text(invoice?.document_type) };
  FIELDS.forEach(([key]) => (values[key] = text(invoice?.[key])));
  const lines: Line[] = (invoice?.items ?? []).map((item) => Object.fromEntries(COLUMNS.map(([key]) => [key, text(item[key])])));
  return { values, lines };
}

/** The values beside the original: correct them, then confirm or reject. Remounted whenever the invoice changes. */
export default function InvoiceReview({ detail, onChanged }: { detail: DocumentDetail; onChanged: (next: DocumentDetail) => void }) {
  const { review } = detail;
  const id = detail.document.id;
  const [start] = useState(() => initial(detail.invoice));
  const [values, setValues] = useState(start.values);
  const [lines, setLines] = useState(start.lines);
  const [orderId, setOrderId] = useState(review.order_id ?? "");
  const [orders, setOrders] = useState<OrderChoice[]>([]);
  const [note, setNote] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const fixedOrder = review.source === "portal";

  useEffect(() => {
    if (fixedOrder) return;
    documentsApi.orders().then(setOrders, (problem) => setError((problem as Error).message));
  }, [fixedOrder]);

  const dirty = orderId !== (review.order_id ?? "") || JSON.stringify({ values, lines }) !== JSON.stringify(start);

  async function run(action: () => Promise<DocumentDetail>) {
    setError("");
    setBusy(true);
    try {
      onChanged(await action());
    } catch (problem) {
      setError((problem as Error).message);
    } finally {
      setBusy(false);
    }
  }

  function save(event: FormEvent) {
    event.preventDefault();
    const body = {
      edit_version: review.edit_version,
      order_id: orderId || null,
      ...Object.fromEntries(Object.entries(values).map(([key, value]) => [key, orNull(value)])),
      items: lines.map((line) => Object.fromEntries(Object.entries(line).map(([key, value]) => [key, orNull(value)]))),
    };
    run(() => documentsApi.correct(id, body as InvoiceInput));
  }

  function reject() {
    if (!note.trim()) {
      setError("Say why in the note.");
      return;
    }
    run(() => documentsApi.reject(id, { edit_version: review.edit_version, reason: note.trim() }));
  }

  if (review.status === "rejected") return <p role="status">Rejected: {review.note}</p>;

  const current = review.order_id && !orders.some((o) => o.id === review.order_id);

  return (
    <>
      {review.status === "reviewed" && <p role="status">Confirmed{review.note ? `: ${review.note}` : "."}</p>}
      {error && <p role="alert">{error}</p>}
      <form onSubmit={save}>
        {fixedOrder ? (
          <p>
            Sent by the supplier against {review.order_number} ({review.supplier_name}).
          </p>
        ) : (
          <label>
            Purchase order
            <select value={orderId} onChange={(e) => setOrderId(e.target.value)}>
              <option value="">Not chosen</option>
              {current && <option value={review.order_id!}>{review.order_number}</option>}
              {orders.map((o) => (
                <option key={o.id} value={o.id}>
                  {o.number} · {o.supplier_name}
                </option>
              ))}
            </select>
          </label>
        )}
        <label>
          Kind of document
          <select value={values.document_type} onChange={(e) => setValues({ ...values, document_type: e.target.value })}>
            <option value="">Not stated</option>
            <option value="invoice">Invoice</option>
            <option value="credit_note">Credit note</option>
            <option value="other">Something else</option>
          </select>
        </label>
        <div className="fields">
          {FIELDS.map(([key, name]) => (
            <label key={key}>
              {name}
              <input type={DATES.includes(key) ? "date" : "text"} value={values[key]} onChange={(e) => setValues({ ...values, [key]: e.target.value })} />
            </label>
          ))}
        </div>
        <div className="scroll">
          <table>
            <thead>
              <tr>
                {COLUMNS.map(([key, name]) => (
                  <th key={key}>{name}</th>
                ))}
                <th />
              </tr>
            </thead>
            <tbody>
              {lines.map((line, index) => (
                <tr key={index}>
                  {COLUMNS.map(([key, name]) => (
                    <td key={key}>
                      <input
                        aria-label={`${name}, line ${index + 1}`}
                        value={line[key]}
                        onChange={(e) => setLines(lines.map((l, i) => (i === index ? { ...l, [key]: e.target.value } : l)))}
                      />
                    </td>
                  ))}
                  <td>
                    <button type="button" className="link" aria-label={`Remove line ${index + 1}`} onClick={() => setLines(lines.filter((_, i) => i !== index))}>
                      Remove
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <button type="button" className="link" onClick={() => setLines([...lines, Object.fromEntries(COLUMNS.map(([key]) => [key, ""]))])}>
          Add line
        </button>
        <button type="submit" disabled={busy || (!dirty && detail.invoice !== null)}>
          Save changes
        </button>
      </form>
      <label>
        Note
        <input value={note} maxLength={2000} onChange={(e) => setNote(e.target.value)} />
      </label>
      <p>
        {review.status === "pending" && (
          <button
            type="button"
            disabled={busy || dirty}
            onClick={() => run(() => documentsApi.confirm(id, { edit_version: review.edit_version, note: note.trim() || null }))}
          >
            Confirm invoice
          </button>
        )}{" "}
        <button type="button" disabled={busy || dirty} onClick={reject}>
          Reject
        </button>
        {fixedOrder && <small> If you reject it, the supplier sees the reason you give.</small>}
        {dirty && <small> Save your changes first.</small>}
      </p>
    </>
  );
}

const shownValue = (value: unknown) => (Array.isArray(value) ? `${value.length} lines` : value == null ? "empty" : String(value));

/** Who changed what, and what the reading cost. */
export function InvoiceHistory({ detail }: { detail: DocumentDetail }) {
  const { reading, changes } = detail;
  return (
    <>
      {changes.length > 0 && (
        <>
          <h3>Corrections</h3>
          <ul>
            {changes.map((change, index) => (
              <li key={index}>
                {new Date(change.at).toLocaleString()} {change.by ?? "Someone"}: {label(change.field)}: {shownValue(change.before)} →{" "}
                {shownValue(change.after)}
              </li>
            ))}
          </ul>
        </>
      )}
      {reading && (
        <p>
          <small>
            Read by {reading.model} (instructions {reading.prompt_version}) in {(reading.duration_ms / 1000).toFixed(1)} s,{" "}
            {reading.input_tokens ?? "?"} tokens in, {reading.output_tokens ?? "?"} out
            {reading.cost_usd && `, about $${reading.cost_usd}`}.
          </small>
        </p>
      )}
    </>
  );
}
