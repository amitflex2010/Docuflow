import { useCallback, useEffect, useState, type FormEvent } from "react";
import { documentsApi, matchApi, type MatchItem, type MatchItemDetail } from "../services/api";

export const TEAMS: Record<string, string> = { accounts: "accounts", purchase: "purchase", warehouse: "warehouse", qc: "quality" };
const QUANTITY = ["over_invoiced", "quantity_variance", "missing_qc", "unit_mismatch"];
export const kind = (type: string) => type.replace(/_/g, " ").replace("qc", "inspection");

/** Differences between invoices and what was ordered and received, waiting for someone. */
export default function Exceptions({ permissions }: { permissions: string[] }) {
  const can = (permission: string) => permissions.includes(permission);
  const [rows, setRows] = useState<MatchItem[] | null>(null);
  const [every, setEvery] = useState(false);
  const [detail, setDetail] = useState<MatchItemDetail | null>(null);
  const [error, setError] = useState("");

  const report = (problem: unknown) => setError((problem as Error).message);
  const refresh = useCallback(() => matchApi.queue(every).then(setRows, report), [every]);
  useEffect(() => {
    refresh();
  }, [refresh]);

  const open = (id: string) => {
    setError("");
    matchApi.exception(id).then(setDetail, report);
  };

  return (
    <section>
      <h2>Invoice differences</h2>
      {error && <p role="alert">{error}</p>}
      <label className="check">
        <input type="checkbox" checked={every} onChange={(e) => setEvery(e.target.checked)} />
        Include accepted ones
      </label>
      {rows?.length === 0 && <p>Nothing is waiting.</p>}
      {rows && rows.length > 0 && (
        <table>
          <thead>
            <tr>
              <th>Order and supplier</th>
              <th>Invoice</th>
              <th>Difference</th>
              <th>With</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.id}>
                <td>
                  <button type="button" className="link" onClick={() => open(row.id)}>
                    {row.order_number} · {row.supplier_name}
                  </button>
                </td>
                <td>{row.invoice_number}</td>
                <td>{row.message}</td>
                <td>{TEAMS[row.team] ?? row.team}</td>
                <td>{row.status}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {detail && (
        <Difference
          key={`${detail.id}:${detail.fingerprint}`}
          found={detail}
          can={can}
          onChanged={(next) => {
            setDetail(next);
            refresh();
          }}
        />
      )}
    </section>
  );
}

function Difference({ found, can, onChanged }: { found: MatchItemDetail; can: (p: string) => boolean; onChanged: (next: MatchItemDetail) => void }) {
  const [note, setNote] = useState("");
  const [reason, setReason] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function run(action: () => Promise<MatchItemDetail>, done?: () => void) {
    setError("");
    setBusy(true);
    try {
      onChanged(await action());
      done?.();
    } catch (problem) {
      setError((problem as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const openLink = (link: () => Promise<{ url: string }>) =>
    link().then(({ url }) => window.open(url, "_blank", "noopener"), (problem) => setError((problem as Error).message));

  function addNote(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const file = (form.elements.namedItem("evidence") as HTMLInputElement).files?.[0];
    run(() => matchApi.note(found.id, note, file), () => {
      setNote("");
      form.reset();
    });
  }

  // Price and money differences never go where prices are hidden.
  const teams = Object.entries(TEAMS).filter(([team]) => QUANTITY.includes(found.type) || (team !== "warehouse" && team !== "qc"));

  return (
    <article>
      <h2>
        {found.order_number} · {kind(found.type)}
      </h2>
      {error && <p role="alert">{error}</p>}
      <p>{found.message}</p>
      {found.status === "accepted" && <p role="status">Accepted: {found.decided_note}</p>}
      {!found.acceptable && (
        <p>This cannot be accepted away. Correct the invoice, fix the order or receipt, or reject the invoice.</p>
      )}
      {found.document_id && can("documents.read") && (
        <button type="button" className="link" onClick={() => openLink(() => documentsApi.fileLink(found.document_id!))}>
          Open the invoice file ({found.filename})
        </button>
      )}
      {can("exceptions.act") && (
        <label>
          Assigned to
          <select value={found.team} disabled={busy} onChange={(e) => run(() => matchApi.assign(found.id, e.target.value))}>
            {teams.map(([team, name]) => (
              <option key={team} value={team}>
                {name}
              </option>
            ))}
          </select>
        </label>
      )}
      <h3>Notes and evidence</h3>
      {found.notes.length === 0 && <p>None yet.</p>}
      <ul>
        {found.notes.map((n) => (
          <li key={n.id}>
            {new Date(n.at).toLocaleString()} {n.by ?? "Someone"}: {n.kind === "assigned" ? `assigned to ${TEAMS[n.note] ?? n.note}` : n.note}
            {n.filename && (
              <button type="button" className="link" onClick={() => openLink(() => matchApi.noteFile(found.id, n.id))}>
                {n.filename}
              </button>
            )}
          </li>
        ))}
      </ul>
      {can("exceptions.act") && (
        <form onSubmit={addNote}>
          <label>
            Note
            <input value={note} maxLength={2000} required onChange={(e) => setNote(e.target.value)} />
          </label>
          <label>
            Evidence file (optional)
            <input type="file" name="evidence" accept=".pdf,.png,.jpg,.jpeg" />
          </label>
          <button type="submit" disabled={busy}>
            Add note
          </button>
        </form>
      )}
      {found.can_accept && (
        <form
          onSubmit={(event) => {
            event.preventDefault();
            run(() => matchApi.accept(found.id, { note: reason, fingerprint: found.fingerprint }));
          }}
        >
          <label>
            Why it is accepted
            <input value={reason} maxLength={2000} required onChange={(e) => setReason(e.target.value)} />
          </label>
          <button type="submit" disabled={busy}>
            Accept the difference
          </button>
        </form>
      )}
    </article>
  );
}
