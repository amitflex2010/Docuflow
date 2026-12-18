import { useCallback, useEffect, useState } from "react";
import {
  portalApi,
  type Extraction,
  type PortalClarification,
  type PortalRfq,
  type QuoteInput,
  type QuoteVersion,
  type QuoteView,
} from "../services/api";

// How often a file being read is checked again; tests make it short.
export const poll = { ms: 2000 };

const when = (instant: string | null) => (instant ? new Date(instant).toLocaleString() : "");

// ---- the same rounding as the server: each line to 2 decimals (half up), then its tax, then freight -----------------
const TEN = BigInt(10);
function scaled(text: string): bigint | null {
  const found = /^\s*(\d+)(?:\.(\d+))?\s*$/.exec(text);
  if (!found) return null;
  const fraction = found[2] ?? "";
  let value = BigInt(found[1]) * BigInt(10000) + BigInt((fraction + "0000").slice(0, 4));
  if (fraction.length > 4 && fraction[4] >= "5") value += BigInt(1);
  return value;
}
const halfUp = (numerator: bigint, divisor: bigint) => (numerator * BigInt(2) + divisor) / (divisor * BigInt(2));
const cents = (value: bigint) => `${value / BigInt(100)}.${(value % BigInt(100)).toString().padStart(2, "0")}`;

export type FormLine = { quantity: string; unit_price: string; discount_pct: string; tax_rate: string; no_bid: boolean };

export function totals(lines: FormLine[], freight: string) {
  let subtotal = BigInt(0);
  let tax = BigInt(0);
  for (const line of lines) {
    if (line.no_bid) continue;
    const q = scaled(line.quantity);
    const p = scaled(line.unit_price);
    const d = line.discount_pct.trim() === "" ? BigInt(0) : scaled(line.discount_pct);
    const r = line.tax_rate.trim() === "" ? BigInt(0) : scaled(line.tax_rate);
    if (q === null || p === null || d === null || r === null || q === BigInt(0) || d > BigInt(1000000) || r > BigInt(1000000)) continue;
    const net = halfUp(q * p * (BigInt(1000000) - d), TEN ** BigInt(12));
    subtotal += net;
    tax += halfUp(net * r, BigInt(1000000));
  }
  const shipping = scaled(freight.trim() === "" ? "0" : freight) ?? BigInt(0);
  const grand = halfUp((subtotal + tax) * BigInt(100) + shipping, BigInt(100));
  return { subtotal: cents(subtotal), tax: cents(tax), grand: cents(grand) };
}

type Props = { rfq: PortalRfq; onChanged?: () => void };

export default function PortalQuote({ rfq, onChanged }: Props) {
  const [view, setView] = useState<QuoteView | null>(null);
  const [error, setError] = useState("");
  const load = useCallback(async () => {
    try {
      setView(await portalApi.quote(rfq.id));
    } catch (problem) {
      setError((problem as Error).message);
    }
  }, [rfq.id]);
  useEffect(() => {
    load();
  }, [load]);

  if (!view) return <section>{error ? <p role="alert">{error}</p> : <p>Loading your quote…</p>}</section>;
  const draft = view.versions.find((v) => v.status === "draft") ?? null;
  const done = view.versions.filter((v) => v.status === "submitted");
  return (
    <section>
      <h3>Your quote</h3>
      {error && <p role="alert">{error}</p>}
      {view.declined && <p role="status">You declined to quote on this request.</p>}
      {!view.can_edit && !view.declined && <p role="status">This request is not accepting quotes.</p>}
      {done.map((v) => (
        <Submitted key={v.id} version={v} />
      ))}
      {view.can_revise && (
        <button
          type="button"
          onClick={async () => {
            setError("");
            try {
              setView(await portalApi.reviseQuote(rfq.id));
            } catch (problem) {
              setError((problem as Error).message);
            }
          }}
        >
          Revise
        </button>
      )}
      {view.can_edit && (draft || done.length === 0) && (
        <Draft
          key={`${draft?.id ?? "new"}:${draft?.edit_version ?? 0}`}
          rfq={rfq}
          draft={draft}
          onView={setView}
          onError={setError}
          onSubmitted={onChanged}
        />
      )}
    </section>
  );
}

function Submitted({ version }: { version: QuoteVersion }) {
  return (
    <article>
      <h4>Version {version.version_no}</h4>
      <p>Submitted {when(version.submitted_at)}. This version can no longer be edited.</p>
      <dl>
        <div>
          <dt>Valid until</dt>
          <dd>{version.valid_until}</dd>
        </div>
        <div>
          <dt>Delivery</dt>
          <dd>{version.delivery_days} days</dd>
        </div>
        <div>
          <dt>Freight</dt>
          <dd>{version.freight}</dd>
        </div>
        <div>
          <dt>Warranty</dt>
          <dd>{version.warranty_months === null ? "not stated" : `${version.warranty_months} months`}</dd>
        </div>
        <div>
          <dt>Payment</dt>
          <dd>{version.payment_terms ?? "not stated"}</dd>
        </div>
        <div>
          <dt>Notes</dt>
          <dd>{version.notes ?? "none"}</dd>
        </div>
        <div>
          <dt>Subtotal</dt>
          <dd>{version.subtotal}</dd>
        </div>
        <div>
          <dt>Tax</dt>
          <dd>{version.tax_total}</dd>
        </div>
        <div>
          <dt>Total</dt>
          <dd>
            <strong>{version.grand_total}</strong>
          </dd>
        </div>
      </dl>
      <ul>
        {version.lines.map((l) => (
          <li key={l.rfq_line_no}>
            {l.no_bid ? `${l.description}: no bid` : `${l.description}: ${Number(l.quantity)} ${l.unit_code ?? ""} at ${l.unit_price}`}
          </li>
        ))}
      </ul>
      {version.attachments.length > 0 && <p>Files: {version.attachments.map((a) => a.filename).join(", ")}</p>}
    </article>
  );
}

const plain = (value: string | null | undefined) => (value === null || value === undefined ? "" : value);

function Draft({
  rfq,
  draft,
  onView,
  onError,
  onSubmitted,
}: {
  rfq: PortalRfq;
  draft: QuoteVersion | null;
  onView: (view: QuoteView) => void;
  onError: (message: string) => void;
  onSubmitted?: () => void;
}) {
  const [header, setHeader] = useState({
    valid_until: plain(draft?.valid_until),
    delivery_days: plain(draft?.delivery_days?.toString()),
    warranty_months: plain(draft?.warranty_months?.toString()),
    payment_terms: plain(draft?.payment_terms),
    freight: draft ? draft.freight : "0",
    notes: plain(draft?.notes),
  });
  const [lines, setLines] = useState(() =>
    rfq.lines.map((l) => {
      const saved = draft?.lines.find((s) => s.rfq_line_no === l.line_no);
      return {
        quantity: saved?.quantity ?? String(Number(l.quantity)),
        unit_price: plain(saved?.unit_price),
        discount_pct: saved ? saved.discount_pct : "0",
        tax_rate: saved ? saved.tax_rate : "0",
        line_delivery_days: plain(saved?.line_delivery_days?.toString()),
        no_bid: saved?.no_bid ?? false,
        spec_response: plain(saved?.spec_response),
      };
    }),
  );
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const sums = totals(lines, header.freight);

  const body = (): QuoteInput => ({
    valid_until: header.valid_until || null,
    delivery_days: header.delivery_days === "" ? null : Number(header.delivery_days),
    warranty_months: header.warranty_months === "" ? null : Number(header.warranty_months),
    payment_terms: header.payment_terms || null,
    freight: header.freight || "0",
    notes: header.notes || null,
    edit_version: draft?.edit_version ?? null,
    lines: rfq.lines.map((l, i) => ({
      rfq_line_no: l.line_no,
      quantity: lines[i].quantity || null,
      unit_code: l.unit_code,
      unit_price: lines[i].unit_price || null,
      discount_pct: lines[i].discount_pct || "0",
      tax_rate: lines[i].tax_rate || "0",
      line_delivery_days: lines[i].line_delivery_days === "" ? null : Number(lines[i].line_delivery_days),
      no_bid: lines[i].no_bid,
      spec_response: lines[i].spec_response.trim() || null,
    })),
  });

  async function guard(work: () => Promise<void>) {
    onError("");
    setBusy(true); // one click is one request
    try {
      await work();
    } catch (problem) {
      onError((problem as Error).message);
      setConfirming(false);
    } finally {
      setBusy(false);
    }
  }
  const save = () => guard(async () => onView(await portalApi.saveQuote(rfq.id, body())));
  const submit = () =>
    guard(async () => {
      onView(await portalApi.saveQuote(rfq.id, body())); // what is on screen is what gets submitted
      onView(await portalApi.submitQuote(rfq.id));
      onSubmitted?.(); // the request itself changed: this supplier has now responded
    });
  const set = (name: keyof typeof header) => (event: { target: { value: string } }) => setHeader({ ...header, [name]: event.target.value });
  const setLine = (index: number, change: Partial<(typeof lines)[number]>) => setLines(lines.map((l, i) => (i === index ? { ...l, ...change } : l)));

  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        save();
      }}
    >
      <h4>{draft ? `Version ${draft.version_no} (draft)` : "New quote (not saved yet)"}</h4>
      <label>
        Valid until
        <input type="date" value={header.valid_until} onChange={set("valid_until")} />
      </label>
      <label>
        Delivery days
        <input type="number" min={0} value={header.delivery_days} onChange={set("delivery_days")} />
      </label>
      <label>
        Warranty (months)
        <input type="number" min={0} value={header.warranty_months} onChange={set("warranty_months")} />
      </label>
      <label>
        Payment terms
        <input value={header.payment_terms} onChange={set("payment_terms")} />
      </label>
      <label>
        Freight
        <input inputMode="decimal" value={header.freight} onChange={set("freight")} />
      </label>
      <table className="quote-lines">
        <thead>
          <tr>
            <th>Item</th>
            <th>Quantity</th>
            <th>Price per unit</th>
            <th>Discount %</th>
            <th>Tax %</th>
            <th>Delivery days</th>
            <th>No bid</th>
          </tr>
        </thead>
        <tbody>
          {rfq.lines.map((l, i) => (
            <tr key={l.line_no}>
              <td>
                {l.description} <small>({Number(l.quantity)} {l.unit_code ?? ""} requested)</small>
                {l.specification && (
                  <label>
                    <small>Asked: {l.specification}</small>
                    <input aria-label={`Your specification, line ${l.line_no}`} value={lines[i].spec_response} maxLength={500} placeholder="Your answer" onChange={(e) => setLine(i, { spec_response: e.target.value })} />
                  </label>
                )}
              </td>
              <td>
                <input aria-label={`Quantity, line ${l.line_no}`} inputMode="decimal" value={lines[i].quantity} onChange={(e) => setLine(i, { quantity: e.target.value })} />
              </td>
              <td>
                <input aria-label={`Unit price, line ${l.line_no}`} inputMode="decimal" value={lines[i].unit_price} onChange={(e) => setLine(i, { unit_price: e.target.value })} />
              </td>
              <td>
                <input aria-label={`Discount %, line ${l.line_no}`} inputMode="decimal" value={lines[i].discount_pct} onChange={(e) => setLine(i, { discount_pct: e.target.value })} />
              </td>
              <td>
                <input aria-label={`Tax %, line ${l.line_no}`} inputMode="decimal" value={lines[i].tax_rate} onChange={(e) => setLine(i, { tax_rate: e.target.value })} />
              </td>
              <td>
                <input aria-label={`Delivery days, line ${l.line_no}`} type="number" min={0} value={lines[i].line_delivery_days} onChange={(e) => setLine(i, { line_delivery_days: e.target.value })} />
              </td>
              <td>
                <input aria-label={`No bid, line ${l.line_no}`} type="checkbox" checked={lines[i].no_bid} onChange={(e) => setLine(i, { no_bid: e.target.checked })} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <label>
        Notes
        <input value={header.notes} onChange={set("notes")} />
      </label>
      <p>
        Subtotal <span>{sums.subtotal}</span> · Tax <span>{sums.tax}</span> · Total <strong>{sums.grand}</strong>
      </p>
      {!confirming && (
        <p>
          <button type="submit" disabled={busy}>
            Save draft
          </button>{" "}
          <button type="button" disabled={busy} onClick={() => setConfirming(true)}>
            Submit quote
          </button>
        </p>
      )}
      {confirming && (
        <div role="group" aria-label="Confirm submit">
          <p>Once submitted, this version cannot be edited afterwards. You can send a revised version while the request is open, or later if the buyer allows it.</p>
          <button type="button" disabled={busy} onClick={submit}>
            Yes, submit
          </button>{" "}
          <button type="button" disabled={busy} onClick={() => setConfirming(false)}>
            Keep editing
          </button>
        </div>
      )}
      <Files rfq={rfq} draft={draft} onView={onView} onError={onError} />
    </form>
  );
}

const ACTIVE = ["queued", "processing"];

function Files({ rfq, draft, onView, onError }: { rfq: PortalRfq; draft: QuoteVersion | null; onView: (v: QuoteView) => void; onError: (m: string) => void }) {
  const [readings, setReadings] = useState<Extraction[]>([]);
  const [notes, setNotes] = useState<string[]>([]);
  const refresh = useCallback(async () => {
    try {
      setReadings(await portalApi.extractions(rfq.id));
    } catch {
      /* the next check will try again */
    }
  }, [rfq.id]);
  useEffect(() => {
    refresh();
  }, [refresh]);
  useEffect(() => {
    if (!readings.some((r) => ACTIVE.includes(r.status))) return;
    const timer = setTimeout(refresh, poll.ms);
    return () => clearTimeout(timer);
  }, [readings, refresh]);

  async function upload(files: FileList | null) {
    if (!files || files.length === 0) return;
    onError("");
    try {
      const result = await portalApi.uploadQuoteFiles(rfq.id, Array.from(files));
      setNotes(result.rejected.map((r) => `${r.filename}: ${r.reason}`));
      onView(await portalApi.quote(rfq.id));
      await refresh();
    } catch (problem) {
      onError((problem as Error).message);
    }
  }

  async function open(attachmentId: string) {
    onError("");
    try {
      window.open((await portalApi.quoteFileLink(rfq.id, attachmentId)).url, "_blank", "noopener");
    } catch (problem) {
      onError((problem as Error).message);
    }
  }

  async function remove(attachmentId: string) {
    onError("");
    try {
      await portalApi.removeQuoteFile(rfq.id, attachmentId);
      onView(await portalApi.quote(rfq.id));
      await refresh();
    } catch (problem) {
      onError((problem as Error).message);
    }
  }

  async function apply(reading: Extraction) {
    if (!draft) return;
    onError("");
    try {
      onView(await portalApi.applyExtraction(rfq.id, reading.id, draft.edit_version));
      await refresh();
    } catch (problem) {
      onError((problem as Error).message);
    }
  }

  return (
    <div>
      <h4>Quote files</h4>
      {draft ? (
        <label>
          Upload a quote file
          <input type="file" accept=".pdf,.png,.jpg,.jpeg,.xlsx" onChange={(e) => upload(e.target.files)} />
        </label>
      ) : (
        <p>Save a draft first, then you can attach your quotation file and have it read for you.</p>
      )}
      {draft && draft.attachments.length > 0 && (
        <ul>
          {draft.attachments.map((a) => (
            <li key={a.id}>
              {a.filename}{" "}
              <button type="button" aria-label={`Open ${a.filename}`} onClick={() => open(a.id)}>
                Open
              </button>{" "}
              <button type="button" aria-label={`Remove ${a.filename}`} onClick={() => remove(a.id)}>
                Remove
              </button>
            </li>
          ))}
        </ul>
      )}
      {notes.map((n) => (
        <p key={n} role="status">
          {n}
        </p>
      ))}
      {readings.map((r) => (
        <Reading key={r.id} reading={r} draft={draft} onApply={() => apply(r)} />
      ))}
    </div>
  );
}

function Reading({ reading, draft, onApply }: { reading: Extraction; draft: QuoteVersion | null; onApply: () => void }) {
  if (ACTIVE.includes(reading.status)) return <p role="status">Reading {reading.filename}…</p>;
  if (reading.status === "applied") return <p>The values read from {reading.filename} were applied to your draft.</p>;
  if (reading.status === "failed") return <p role="status">{reading.filename}: {reading.error}</p>;
  const read = reading.normalized;
  const matched = (read?.lines ?? []).filter((l) => l.rfq_line_no !== null);
  return (
    <div>
      <p>
        <strong>Read from {reading.filename}</strong>. Check these values; nothing is filled in until you choose to use them.
      </p>
      {reading.issues.length > 0 && (
        <ul>
          {reading.issues.map((issue, i) => (
            <li key={i}>{issue.message}</li>
          ))}
        </ul>
      )}
      {read && matched.length > 0 && (
        <table>
          <thead>
            <tr>
              <th />
              <th>Read from the file</th>
              <th>Your draft</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <th scope="row">Valid until</th>
              <td>{plain(read.header.valid_until)}</td>
              <td>{plain(draft?.valid_until)}</td>
            </tr>
            <tr>
              <th scope="row">Delivery (days)</th>
              <td>{plain(read.header.delivery_days?.toString())}</td>
              <td>{plain(draft?.delivery_days?.toString())}</td>
            </tr>
            <tr>
              <th scope="row">Payment terms</th>
              <td>{plain(read.header.payment_terms)}</td>
              <td>{plain(draft?.payment_terms)}</td>
            </tr>
            {matched.map((l) => {
              const current = draft?.lines.find((d) => d.rfq_line_no === l.rfq_line_no);
              return (
                <tr key={l.rfq_line_no}>
                  <th scope="row">Line {l.rfq_line_no} price</th>
                  <td>{plain(l.unit_price)}</td>
                  <td>{plain(current?.unit_price)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
      {matched.length > 0 && (
        <button type="button" onClick={onApply}>
          Use these values
        </button>
      )}
    </div>
  );
}

// ---- questions to the buyer ----------------------------------------------------------------------------------------
export function PortalClarifications({ rfq }: { rfq: PortalRfq }) {
  const [rows, setRows] = useState<PortalClarification[]>([]);
  const [text, setText] = useState("");
  const [error, setError] = useState("");
  const load = useCallback(async () => {
    try {
      setRows(await portalApi.clarifications(rfq.id));
    } catch (problem) {
      setError((problem as Error).message);
    }
  }, [rfq.id]);
  useEffect(() => {
    load();
  }, [load]);

  async function ask() {
    setError("");
    try {
      await portalApi.ask(rfq.id, text.trim());
      setText("");
      await load();
    } catch (problem) {
      setError((problem as Error).message);
    }
  }

  return (
    <section>
      <h3>Questions</h3>
      {error && <p role="alert">{error}</p>}
      {rows.length === 0 && <p>No questions yet.</p>}
      {rows.map((c) => (
        <article key={c.id}>
          <small>{c.mine ? "You asked" : "Question from another supplier, answered for everyone"}</small>
          <p>{c.question}</p>
          {c.answer ? <p>{c.answer}</p> : <small>Waiting for the buyer's answer.</small>}
        </article>
      ))}
      {rfq.accepting && (
        <form
          onSubmit={(event) => {
            event.preventDefault();
            ask();
          }}
        >
          <label>
            Your question
            <textarea value={text} maxLength={1000} onChange={(e) => setText(e.target.value)} />
          </label>
          <button type="submit" disabled={!text.trim()}>
            Ask
          </button>
        </form>
      )}
    </section>
  );
}
