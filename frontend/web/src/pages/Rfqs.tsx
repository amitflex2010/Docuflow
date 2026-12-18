import { useCallback, useEffect, useState } from "react";
import { rfqApi, type Rfq } from "../services/api";
import RfqForm from "./RfqForm";
import RfqQuotes, { AllowRevision, Clarifications } from "./RfqQuotes";
import RfqComparison from "./RfqComparison";

const label = (status: string) => status.replace(/_/g, " ");
const when = (instant: string | null) => (instant ? new Date(instant).toLocaleString() : "not set");

type Props = { canManage: boolean; canRecommend?: boolean; start?: Rfq | null; onOrders?: () => void };

export default function Rfqs({ canManage, canRecommend = false, start = null, onOrders }: Props) {
  const [rows, setRows] = useState<Rfq[]>([]);
  const [open, setOpen] = useState<Rfq | null>(start);
  const [editing, setEditing] = useState(false);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      setRows(await rfqApi.list());
    } catch (problem) {
      setError((problem as Error).message);
    }
  }, []);
  useEffect(() => {
    load();
  }, [load]);

  if (editing && open)
    return (
      <RfqForm
        initial={open}
        onSaved={(rfq) => {
          setOpen(rfq);
          setEditing(false);
          load();
        }}
        onCancel={() => setEditing(false)}
      />
    );
  if (open)
    return (
      <Detail
        rfq={open}
        canManage={canManage}
        canRecommend={canRecommend}
        onOrders={onOrders}
        onBack={() => {
          setOpen(null);
          load();
        }}
        onEdit={() => setEditing(true)}
        onChanged={(rfq) => {
          setOpen(rfq);
          load();
        }}
      />
    );

  return (
    <section>
      <h2>RFQs</h2>
      {error && <p role="alert">{error}</p>}
      {rows.length === 0 ? (
        <p>No RFQs yet. Open an approved requisition to create one.</p>
      ) : (
        <ul>
          {rows.map((r) => (
            <li key={r.id}>
              <button type="button" className="link" onClick={() => setOpen(r)}>
                {`${r.number ?? "Draft"} ${r.title}`}
              </button>{" "}
              <small>
                {label(r.status)} · closes {when(r.deadline)}
              </small>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function Detail({
  rfq,
  canManage,
  canRecommend,
  onOrders,
  onBack,
  onEdit,
  onChanged,
}: {
  rfq: Rfq;
  canManage: boolean;
  canRecommend: boolean;
  onOrders?: () => void;
  onBack: () => void;
  onEdit: () => void;
  onChanged: (rfq: Rfq) => void;
}) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function act(action: () => Promise<Rfq>) {
    setError("");
    setBusy(true); // one click is one request: a double click must not publish twice
    try {
      onChanged(await action());
    } catch (problem) {
      setError((problem as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section>
      <button type="button" className="link" onClick={onBack}>
        Back to RFQs
      </button>
      <h2>{rfq.title}</h2>
      <p>
        {rfq.number ? `${rfq.number} · ` : ""}
        {label(rfq.status)} · closes {when(rfq.deadline)}
      </p>
      <h3>Lines</h3>
      <ul>
        {rfq.lines.map((l) => (
          <li key={l.line_no}>
            {l.description}: {Number(l.quantity)} {l.unit_code ?? ""}
          </li>
        ))}
      </ul>
      <h3>Suppliers</h3>
      {rfq.invitations.length === 0 ? (
        <p>None invited yet.</p>
      ) : (
        <ul>
          {rfq.invitations.map((i) => (
            <li key={i.id}>
              {i.supplier_name} <small>{label(i.status)}</small>
              {i.revision_until && new Date(i.revision_until) > new Date() && <small> · may revise until {when(i.revision_until)}</small>}{" "}
              {canManage && (rfq.status === "published" || rfq.status === "closed") && i.status !== "declined" && (
                <AllowRevision rfq={rfq} invitation={i} onChanged={onChanged} />
              )}
            </li>
          ))}
        </ul>
      )}
      {["published", "closed", "evaluation", "awarded"].includes(rfq.status) && (
        <>
          <RfqQuotes rfq={rfq} />
          {rfq.status !== "published" && (
            <RfqComparison rfq={rfq} canManage={canManage} canRecommend={canRecommend} onChanged={onChanged} onOrders={onOrders} />
          )}
          <Clarifications rfq={rfq} canManage={canManage} />
        </>
      )}
      {error && <p role="alert">{error}</p>}
      {canManage && rfq.status === "draft" && (
        <>
          <button type="button" disabled={busy} onClick={() => act(() => rfqApi.publish(rfq.id))}>
            Publish
          </button>
          <button type="button" onClick={onEdit}>
            Edit
          </button>
        </>
      )}
      {canManage && rfq.status === "published" && (
        <button type="button" disabled={busy} onClick={() => act(() => rfqApi.close(rfq.id))}>
          Close RFQ
        </button>
      )}
      {canManage && (rfq.status === "draft" || rfq.status === "published") && (
        <button type="button" disabled={busy} onClick={() => act(() => rfqApi.cancel(rfq.id))}>
          Cancel RFQ
        </button>
      )}
    </section>
  );
}
