import { useCallback, useEffect, useState, type FormEvent } from "react";
import { orderApi, rfqApi, type Award, type Comparison, type ComparisonQuote, type Explanation, type Rfq } from "../services/api";

type Props = {
  rfq: Pick<Rfq, "id" | "status">;
  canManage?: boolean;
  canRecommend?: boolean;
  onChanged?: (rfq: Rfq) => void;
  onOrders?: () => void; // given only to someone who may make purchase orders
};

const plain = (value: string | null) => (value === null ? "" : String(Number(value)));
const AWARD_STATE: Record<string, string> = {
  pending: "Waiting for approval",
  approved: "Approved",
  rejected: "Rejected",
  returned: "Returned",
};

// The quotes of a closed RFQ side by side, then evaluation, recommendation and the AI's notes on it.
export default function RfqComparison({ rfq, canManage = false, canRecommend = false, onChanged, onOrders }: Props) {
  const [data, setData] = useState<Comparison | null>(null);
  const [awards, setAwards] = useState<Award[]>([]);
  const [error, setError] = useState("");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const [compared, history] = await Promise.all([rfqApi.comparison(rfq.id), rfqApi.awards(rfq.id)]);
      setData(compared);
      setAwards(history);
    } catch (problem) {
      setError((problem as Error).message);
    }
  }, [rfq.id]);
  useEffect(() => {
    load();
  }, [load, rfq.status]);

  async function run(action: () => Promise<unknown>) {
    setError("");
    setBusy(true);
    try {
      await action();
    } catch (problem) {
      setError((problem as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const waiting = awards.some((a) => a.status === "pending" || a.status === "approved");
  const evaluating = rfq.status === "evaluation" && !waiting;

  return (
    <section>
      <h3>Comparison</h3>
      {error && <p role="alert">{error}</p>}
      {canManage && rfq.status === "closed" && (
        <button type="button" disabled={busy} onClick={() => run(async () => onChanged?.(await rfqApi.startEvaluation(rfq.id)))}>
          Start evaluation
        </button>
      )}
      {canManage && evaluating && (
        <div>
          <label>
            Reason for reopening
            <input value={reason} onChange={(e) => setReason(e.target.value)} />
          </label>
          <button
            type="button"
            disabled={busy}
            onClick={() =>
              reason.trim()
                ? run(async () => onChanged?.(await rfqApi.reopenEvaluation(rfq.id, reason.trim())))
                : setError("Give a reason for reopening.")
            }
          >
            Reopen evaluation
          </button>
        </div>
      )}
      {data && data.quotes.length > 0 && (
        <>
          <Matrix
            data={data}
            editable={canManage && evaluating}
            onScore={(supplier, key, score) =>
              run(async () => {
                await rfqApi.score(rfq.id, { supplier_id: supplier, key, score, note: null });
                await load();
              })
            }
          />
          {canRecommend && evaluating && <Recommend rfqId={rfq.id} data={data} onDone={load} />}
          {awards.map((award) => (
            <article key={award.id}>
              <h4>{AWARD_STATE[award.status] ?? award.status}</h4>
              <AwardSummary award={award} />
              {award.status === "approved" && onOrders && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() =>
                    run(async () => {
                      await orderApi.fromAward(award.id); // asking again gives the same orders
                      onOrders();
                    })
                  }
                >
                  Create purchase orders
                </button>
              )}
            </article>
          ))}
          {(rfq.status === "evaluation" || rfq.status === "awarded") && (
            <Explain rfqId={rfq.id} canAsk={canManage && rfq.status === "evaluation"} />
          )}
        </>
      )}
    </section>
  );
}

export function AwardSummary({ award }: { award: Award }) {
  return (
    <>
      <ul>
        {award.lines.map((l) => (
          <li key={l.line_no}>
            Line {l.line_no}: {l.supplier_name}, {Number(l.quantity)} {l.unit_code ?? ""} at {Number(l.unit_price)}, {l.amount}
          </li>
        ))}
      </ul>
      <p>Total with freight: {award.total}</p>
      <p>Justification: {award.justification}</p>
      {award.override_reason && <p>Not the highest score because: {award.override_reason}</p>}
      {award.decision_reason && <p>Decision: {award.decision_reason}</p>}
    </>
  );
}

function Matrix({
  data,
  editable,
  onScore,
}: {
  data: Comparison;
  editable: boolean;
  onScore: (supplier: string, key: string, score: number) => void;
}) {
  const row = (name: string, value: (q: ComparisonQuote) => string | number | null) => (
    <tr>
      <th scope="row">{name}</th>
      {data.quotes.map((q) => (
        <td key={q.supplier_id}>{value(q) ?? "Not given"}</td>
      ))}
    </tr>
  );
  return (
    <div className="matrix">
      <table aria-label="Comparison">
        <thead>
          <tr>
            <th scope="col">Item</th>
            {data.quotes.map((q) => (
              <th scope="col" key={q.supplier_id}>
                {q.supplier_name} <small>version {q.version_no}</small>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {data.lines.map((line) => (
            <tr key={line.line_no}>
              <th scope="row">
                {line.description}
                <small>
                  {Number(line.requested_quantity)} {line.unit_code ?? ""} asked
                  {line.specification ? `, ${line.specification}` : ""}
                </small>
                {line.last_awarded && <small>Last awarded at {Number(line.last_awarded.unit_price)}</small>}
              </th>
              {data.quotes.map((q) => {
                const offer = line.offers[q.supplier_id];
                return (
                  <td key={q.supplier_id}>
                    {!offer ? (
                      "Not quoted"
                    ) : offer.no_bid || offer.amount === null ? (
                      "No bid"
                    ) : (
                      <>
                        <strong>{offer.amount}</strong> {offer.lowest && <small>lowest</small>}
                        <small>
                          {Number(offer.quantity)} {offer.unit_code ?? ""} at {Number(offer.unit_price)}, less {plain(offer.discount_pct)}%,
                          tax {plain(offer.tax_rate)}%
                        </small>
                        {offer.spec_response && <small>{offer.spec_response}</small>}
                      </>
                    )}
                  </td>
                );
              })}
            </tr>
          ))}
          {row("Landed total", (q) => q.landed_total)}
          {row("Before tax", (q) => q.net_total)}
          {row("Tax", (q) => q.tax_total)}
          {row("Freight", (q) => q.freight)}
          {row("Delivery (days)", (q) => q.delivery_days)}
          {row("Warranty (months)", (q) => q.warranty_months)}
          {row("Payment terms", (q) => q.payment_terms)}
          {row("Valid until", (q) => q.valid_until)}
          {row("Supplier notes", (q) => q.notes)}
          {data.criteria.map((c) => (
            <tr key={c.key}>
              <th scope="row">
                {c.name} ({c.weight})
              </th>
              {data.quotes.map((q) => (
                <td key={q.supplier_id}>
                  {c.kind === "manual" && editable ? (
                    <ScoreInput
                      label={`${c.name} score for ${q.supplier_name}`}
                      current={q.scores[c.key] ?? null}
                      onSave={(score) => onScore(q.supplier_id, c.key, score)}
                    />
                  ) : (
                    (q.scores[c.key] ?? "Not scored")
                  )}
                </td>
              ))}
            </tr>
          ))}
          {row("Score out of 100", (q) => q.total ?? "Not scored")}
          {row("Rank", (q) => q.rank ?? "Not ranked")}
          <tr>
            <th scope="row">Check</th>
            {data.quotes.map((q) => (
              <td key={q.supplier_id}>
                {q.flags.length === 0 ? (
                  "Nothing flagged"
                ) : (
                  <ul>
                    {q.flags.map((f) => (
                      <li key={`${f.code}:${f.line_no}`}>{f.message}</li>
                    ))}
                  </ul>
                )}
              </td>
            ))}
          </tr>
        </tbody>
      </table>
    </div>
  );
}

function ScoreInput({ label, current, onSave }: { label: string; current: string | null; onSave: (score: number) => void }) {
  const [value, setValue] = useState(plain(current));
  return (
    <>
      <input type="number" min={0} max={100} step={1} aria-label={label} value={value} onChange={(e) => setValue(e.target.value)} />
      <button type="button" aria-label={`Save ${label}`} disabled={value === ""} onClick={() => onSave(Number(value))}>
        Save
      </button>
    </>
  );
}

function Recommend({ rfqId, data, onDone }: { rfqId: string; data: Comparison; onDone: () => Promise<void> }) {
  const [picks, setPicks] = useState<Record<number, string>>({});
  const [justification, setJustification] = useState("");
  const [override, setOverride] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const chosen = Object.values(picks).filter(Boolean);
  const passedOver = chosen.some((id) => data.quotes.find((q) => q.supplier_id === id)?.rank !== 1);

  async function submit(event: FormEvent) {
    event.preventDefault();
    const lines = Object.entries(picks)
      .filter(([, supplier]) => supplier)
      .map(([line, supplier]) => ({ line_no: Number(line), supplier_id: supplier }));
    if (lines.length === 0) return setError("Choose a supplier for at least one line.");
    setError("");
    setBusy(true);
    try {
      await rfqApi.recommend(rfqId, { lines, justification, override_reason: passedOver ? override : null });
      await onDone();
    } catch (problem) {
      setError((problem as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit}>
      <h4>Recommendation</h4>
      {data.lines.map((line) => (
        <label key={line.line_no}>
          {line.description}
          <select
            aria-label={`Supplier for line ${line.line_no}`}
            value={picks[line.line_no] ?? ""}
            onChange={(e) => setPicks({ ...picks, [line.line_no]: e.target.value })}
          >
            <option value="">Not awarded</option>
            {data.quotes
              .filter((q) => !q.expired && line.offers[q.supplier_id]?.amount != null)
              .map((q) => (
                <option key={q.supplier_id} value={q.supplier_id}>
                  {q.supplier_name}: {line.offers[q.supplier_id]!.amount}
                </option>
              ))}
          </select>
        </label>
      ))}
      <p>Each chosen supplier's quoted freight is charged in full, even if it wins only some lines.</p>
      <label>
        Justification
        <textarea value={justification} onChange={(e) => setJustification(e.target.value)} required maxLength={2000} />
      </label>
      {passedOver && (
        <label>
          Why not the highest score?
          <textarea value={override} onChange={(e) => setOverride(e.target.value)} required maxLength={1000} />
        </label>
      )}
      {error && <p role="alert">{error}</p>}
      <button type="submit" disabled={busy}>
        Recommend award
      </button>
    </form>
  );
}

function Explain({ rfqId, canAsk }: { rfqId: string; canAsk: boolean }) {
  const [found, setFound] = useState<Explanation | null>(null);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      setFound(await rfqApi.explanation(rfqId));
    } catch (problem) {
      setError((problem as Error).message);
    }
  }, [rfqId]);
  useEffect(() => {
    load();
  }, [load]);
  const working = found?.status === "queued" || found?.status === "processing";
  useEffect(() => {
    if (!working) return;
    const timer = setTimeout(load, 3000);
    return () => clearTimeout(timer);
  }, [working, found, load]);

  async function ask() {
    setError("");
    try {
      await rfqApi.askExplanation(rfqId);
      await load();
    } catch (problem) {
      setError((problem as Error).message);
    }
  }

  return (
    <article>
      <h4>AI notes on the trade-offs</h4>
      <p>
        <small>Written by AI from the comparison above. It does not score or choose; check it before relying on it.</small>
      </p>
      {error && <p role="alert">{error}</p>}
      {working && <p role="status">Writing…</p>}
      {found?.status === "failed" && <p role="alert">{found.error}</p>}
      {found?.status === "ready" && (
        <>
          {found.stale && <p role="status">The comparison has changed since this was written: it is out of date.</p>}
          <ul>
            {found.statements.map((s, index) => (
              <li key={index}>
                <span>{s.text}</span>
                <small className="cites">{s.cites.map((c) => `${c.field} = ${c.value ?? "not given"}`).join("; ")}</small>
              </li>
            ))}
          </ul>
          {found.dropped > 0 && (
            <p>
              <small>
                {found.dropped} {found.dropped === 1 ? "statement" : "statements"} could not be checked against the data and{" "}
                {found.dropped === 1 ? "was" : "were"} left out.
              </small>
            </p>
          )}
        </>
      )}
      {canAsk && (
        // Asking again while one is being written costs nothing: the server only re-sends one that was lost.
        <button type="button" onClick={ask}>
          {working ? "Ask again" : "Explain the trade-offs"}
        </button>
      )}
    </article>
  );
}
