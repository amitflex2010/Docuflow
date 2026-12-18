import { useCallback, useEffect, useState } from "react";
import { rfqApi, type BuyerClarification, type Invitation, type QuoteReview, type Rfq, type ReviewVersion } from "../services/api";

const when = (instant: string | null) => (instant ? new Date(instant).toLocaleString() : "");

// What the buyer sees of supplier quotes: only a count until the RFQ closes, then the latest version of each, with history.
export default function RfqQuotes({ rfq }: { rfq: Rfq }) {
  const [review, setReview] = useState<QuoteReview | null>(null);
  const [opened, setOpened] = useState<{ supplier: string; version: ReviewVersion } | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    rfqApi.quotes(rfq.id).then(setReview, (problem) => setError((problem as Error).message));
  }, [rfq.id, rfq.status]);

  async function open(supplier: string, quoteId: string, number: number) {
    setError("");
    try {
      setOpened({ supplier, version: await rfqApi.quoteVersion(rfq.id, quoteId, number) });
    } catch (problem) {
      setError((problem as Error).message);
    }
  }

  return (
    <section>
      <h3>Quotes</h3>
      {error && <p role="alert">{error}</p>}
      {review?.sealed && (
        <p>
          Quotes are sealed until the RFQ closes. {review.submitted_count} {review.submitted_count === 1 ? "supplier has" : "suppliers have"} submitted.
        </p>
      )}
      {review && !review.sealed && review.quotes.length === 0 && <p>No supplier submitted a quote.</p>}
      {review && !review.sealed &&
        review.quotes.map((q) => (
          <article key={q.quote_id}>
            <h4>{q.supplier_name}</h4>
            <p>
              Latest: version {q.latest.version_no}, submitted {when(q.latest.submitted_at)}
            </p>
            <dl>
              <div>
                <dt>Total</dt>
                <dd>
                  <strong>{q.latest.grand_total}</strong>
                </dd>
              </div>
              <div>
                <dt>Subtotal</dt>
                <dd>{q.latest.subtotal}</dd>
              </div>
              <div>
                <dt>Tax</dt>
                <dd>{q.latest.tax_total}</dd>
              </div>
              <div>
                <dt>Freight</dt>
                <dd>{q.latest.freight}</dd>
              </div>
              <div>
                <dt>Warranty</dt>
                <dd>{q.latest.warranty_months === null ? "not stated" : `${q.latest.warranty_months} months`}</dd>
              </div>
              <div>
                <dt>Notes</dt>
                <dd>{q.latest.notes ?? "none"}</dd>
              </div>
              <div>
                <dt>Delivery</dt>
                <dd>{q.latest.delivery_days} days</dd>
              </div>
              <div>
                <dt>Valid until</dt>
                <dd>{q.latest.valid_until}</dd>
              </div>
              <div>
                <dt>Payment</dt>
                <dd>{q.latest.payment_terms ?? "not stated"}</dd>
              </div>
            </dl>
            <ul>
              {q.history.map((h) => (
                <li key={h.version_no}>
                  Version {h.version_no} · {when(h.submitted_at)} · <span>{h.grand_total}</span>{" "}
                  <button type="button" className="link" aria-label={`View version ${h.version_no}`} onClick={() => open(q.supplier_name, q.quote_id, h.version_no)}>
                    View
                  </button>
                </li>
              ))}
            </ul>
          </article>
        ))}
      {opened && (
        <article>
          <h4>
            {opened.supplier}, version {opened.version.version_no}
          </h4>
          <ul>
            {opened.version.lines.map((l) => (
              <li key={l.rfq_line_no}>
                {l.description}: {l.no_bid ? "no bid" : `${Number(l.quantity)} ${l.unit_code ?? ""} at ${l.unit_price}, discount ${Number(l.discount_pct)}%, tax ${Number(l.tax_rate)}%`}
              </li>
            ))}
          </ul>
          {opened.version.attachments.map((a) => (
            <p key={a.id}>
              {a.url ? (
                <a href={a.url} target="_blank" rel="noopener noreferrer">
                  {a.filename}
                </a>
              ) : (
                a.filename
              )}
            </p>
          ))}
        </article>
      )}
    </section>
  );
}

// Let one supplier back in for a while, for a stated reason. The RFQ itself stays as it is.
export function AllowRevision({ rfq, invitation, onChanged }: { rfq: Rfq; invitation: Invitation; onChanged: (rfq: Rfq) => void }) {
  const [open, setOpen] = useState(false);
  const [days, setDays] = useState("2");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function allow() {
    setError("");
    setBusy(true);
    try {
      onChanged(await rfqApi.allowRevision(rfq.id, invitation.id, Number(days), reason.trim()));
      setOpen(false);
      setReason("");
    } catch (problem) {
      setError((problem as Error).message);
    } finally {
      setBusy(false);
    }
  }

  if (!open)
    return (
      <button type="button" onClick={() => setOpen(true)}>
        Allow revision
      </button>
    );
  return (
    <span>
      <label>
        Days (1 to 7)
        <input type="number" min={1} max={7} value={days} onChange={(e) => setDays(e.target.value)} />
      </label>
      <label>
        Reason
        <input value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} />
      </label>
      <button type="button" disabled={busy || !reason.trim()} onClick={allow}>
        Allow
      </button>
      <button type="button" onClick={() => setOpen(false)}>
        Cancel
      </button>
      {error && <span role="alert">{error}</span>}
    </span>
  );
}

// Questions from suppliers, and the buyer's answers: to the asker alone, or to everyone invited.
export function Clarifications({ rfq, canManage }: { rfq: Rfq; canManage: boolean }) {
  const [rows, setRows] = useState<BuyerClarification[]>([]);
  const [error, setError] = useState("");
  const load = useCallback(async () => {
    try {
      setRows(await rfqApi.clarifications(rfq.id));
    } catch (problem) {
      setError((problem as Error).message);
    }
  }, [rfq.id]);
  useEffect(() => {
    load();
  }, [load]);

  return (
    <section>
      <h3>Questions from suppliers</h3>
      {error && <p role="alert">{error}</p>}
      {rows.length === 0 && <p>No questions yet.</p>}
      {rows.map((c) => (
        <Question key={c.id} rfqId={rfq.id} row={c} canManage={canManage} onAnswered={load} />
      ))}
    </section>
  );
}

function Question({ rfqId, row, canManage, onAnswered }: { rfqId: string; row: BuyerClarification; canManage: boolean; onAnswered: () => void }) {
  const [answer, setAnswer] = useState("");
  const [share, setShare] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function send() {
    setError("");
    setBusy(true);
    try {
      await rfqApi.answer(rfqId, row.id, answer.trim(), share);
      onAnswered();
    } catch (problem) {
      setError((problem as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <article>
      <small>{row.supplier_name} asked</small>
      <p>{row.question}</p>
      {row.answer ? (
        <>
          <p>{row.answer}</p>
          <small>{row.share_with_all ? "Shared with all suppliers" : "Answered privately"}</small>
        </>
      ) : (
        canManage && (
          <form
            onSubmit={(event) => {
              event.preventDefault();
              send();
            }}
          >
            <label>
              Answer
              <textarea value={answer} maxLength={4000} onChange={(e) => setAnswer(e.target.value)} />
            </label>
            <label className="check">
              <input type="checkbox" checked={share} onChange={(e) => setShare(e.target.checked)} />
              Share this answer with all suppliers
            </label>
            <button type="submit" disabled={busy || !answer.trim()}>
              Send answer
            </button>
            {error && <span role="alert">{error}</span>}
          </form>
        )
      )}
    </article>
  );
}
