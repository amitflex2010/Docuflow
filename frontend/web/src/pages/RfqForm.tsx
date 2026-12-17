import { useEffect, useState, type FormEvent } from "react";
import { rfqApi, type Requisition, type Rfq, type SupplierDetail } from "../services/api";

// A datetime-local value is the buyer's own clock; the server wants an unambiguous instant.
const toInstant = (local: string) => (local ? new Date(local).toISOString() : null);
const toLocal = (instant: string | null) => {
  if (!instant) return "";
  const d = new Date(instant);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
};

type Props = {
  requisition?: Requisition; // creating from this requisition
  initial?: Rfq; // editing this draft
  onSaved: (rfq: Rfq) => void;
  onCancel: () => void;
};

export default function RfqForm({ requisition, initial, onSaved, onCancel }: Props) {
  const [suppliers, setSuppliers] = useState<SupplierDetail[]>([]);
  const [title, setTitle] = useState(initial?.title ?? requisition?.title ?? "");
  const [specification, setSpecification] = useState(initial?.specification ?? "");
  const [delivery, setDelivery] = useState(initial?.delivery_terms ?? "");
  const [payment, setPayment] = useState(initial?.payment_terms ?? "");
  const [deadline, setDeadline] = useState(toLocal(initial?.deadline ?? null));
  const [lines, setLines] = useState<number[]>(requisition?.lines.map((l) => l.line_no) ?? []);
  const [chosen, setChosen] = useState<Record<string, string>>(
    Object.fromEntries((initial?.invitations ?? []).filter((i) => i.contact_id).map((i) => [i.supplier_id, i.contact_id as string])),
  );
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    rfqApi.suppliers().then(
      (rows) => setSuppliers(rows.filter((s) => s.status === "active")),
      (problem) => setError((problem as Error).message),
    );
  }, []);

  const emailed = (s: SupplierDetail) => s.contacts.filter((c) => c.email);
  const toggleSupplier = (s: SupplierDetail) =>
    setChosen((now) => {
      const next = { ...now };
      if (s.id in next) delete next[s.id];
      else {
        const contacts = emailed(s);
        const pick = contacts.find((c) => c.is_primary) ?? contacts[0];
        if (pick) next[s.id] = pick.id;
      }
      return next;
    });

  async function save(event: FormEvent) {
    event.preventDefault();
    setError("");
    setBusy(true);
    try {
      const text = (v: string) => v.trim() || null;
      const body = {
        title: title.trim(),
        specification: text(specification),
        delivery_terms: text(delivery),
        payment_terms: text(payment),
        deadline: toInstant(deadline),
      };
      let rfq = initial
        ? await rfqApi.update(initial.id, { ...body, version: initial.version })
        : await rfqApi.create(requisition!.id, { ...body, line_nos: lines });
      rfq = await rfqApi.invite(
        rfq.id,
        Object.entries(chosen).map(([supplier_id, contact_id]) => ({ supplier_id, contact_id })),
      );
      onSaved(rfq);
    } catch (problem) {
      setError((problem as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={save}>
      <h2>{initial ? "Edit RFQ" : "New RFQ"}</h2>
      {requisition && <p>From {requisition.number}</p>}
      <label>
        Title
        <input value={title} onChange={(e) => setTitle(e.target.value)} required maxLength={200} />
      </label>
      <label>
        Deadline
        <input type="datetime-local" value={deadline} onChange={(e) => setDeadline(e.target.value)} />
      </label>
      <label>
        Specification
        <textarea value={specification} onChange={(e) => setSpecification(e.target.value)} maxLength={1000} />
      </label>
      <label>
        Delivery terms
        <input value={delivery} onChange={(e) => setDelivery(e.target.value)} maxLength={1000} />
      </label>
      <label>
        Payment terms
        <input value={payment} onChange={(e) => setPayment(e.target.value)} maxLength={1000} />
      </label>
      {requisition && (
        <fieldset>
          <legend>Lines to ask about</legend>
          {requisition.lines.map((l) => (
            <label key={l.line_no} className="check">
              <input
                type="checkbox"
                aria-label={`Line ${l.line_no}: ${l.description}`}
                checked={lines.includes(l.line_no)}
                onChange={() => setLines((now) => (now.includes(l.line_no) ? now.filter((n) => n !== l.line_no) : [...now, l.line_no]))}
              />
              {l.description} ({Number(l.quantity)})
            </label>
          ))}
        </fieldset>
      )}
      <fieldset>
        <legend>Suppliers to invite</legend>
        {suppliers.length === 0 && <p>No active suppliers yet.</p>}
        {suppliers.map((s) => {
          const contacts = emailed(s);
          return (
            <div key={s.id}>
              <label className="check">
                <input
                  type="checkbox"
                  aria-label={`Supplier: ${s.name}`}
                  checked={s.id in chosen}
                  disabled={contacts.length === 0}
                  onChange={() => toggleSupplier(s)}
                />
                {s.name}
                {contacts.length === 0 && " (no contact with an email)"}
              </label>
              {s.id in chosen && contacts.length > 1 && (
                <label>
                  {`Contact at ${s.name}`}
                  <select value={chosen[s.id]} onChange={(e) => setChosen((now) => ({ ...now, [s.id]: e.target.value }))}>
                    {contacts.map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.name}
                      </option>
                    ))}
                  </select>
                </label>
              )}
            </div>
          );
        })}
      </fieldset>
      {error && <p role="alert">{error}</p>}
      <button type="submit" disabled={busy || (!initial && lines.length === 0)}>
        Save draft
      </button>
      <button type="button" onClick={onCancel}>
        Cancel
      </button>
    </form>
  );
}
