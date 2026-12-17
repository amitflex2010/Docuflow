import { useCallback, useEffect, useState } from "react";
import { procurement, type Approval, type Comment, type Requisition, type Rfq } from "../services/api";
import RequisitionForm from "./RequisitionForm";
import RfqForm from "./RfqForm";

const label = (status: string) => status.replace(/_/g, " ");

export default function Requisitions({
  userId,
  canCreate,
  onRfqCreated,
}: {
  userId: string;
  canCreate: boolean;
  onRfqCreated?: (rfq: Rfq) => void; // present only for people who may manage RFQs
}) {
  const [rows, setRows] = useState<Requisition[]>([]);
  const [open, setOpen] = useState<Requisition | null>(null);
  const [mode, setMode] = useState<"list" | "new" | "edit" | "rfq">("list");
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      setRows(await procurement.requisitions());
    } catch (problem) {
      setError((problem as Error).message);
    }
  }, []);
  useEffect(() => {
    load();
  }, [load]);

  const saved = (requisition: Requisition) => {
    setOpen(requisition);
    setMode("list");
    load();
  };

  if (mode === "new") return <RequisitionForm onSaved={saved} onCancel={() => setMode("list")} />;
  if (mode === "edit" && open) return <RequisitionForm initial={open} onSaved={saved} onCancel={() => setMode("list")} />;
  if (mode === "rfq" && open)
    return (
      <RfqForm
        requisition={open}
        onSaved={(rfq) => onRfqCreated?.(rfq)}
        onCancel={() => setMode("list")}
      />
    );
  if (open)
    return (
      <Detail
        requisition={open}
        mine={open.requester_id === userId}
        onBack={() => {
          setOpen(null);
          load();
        }}
        onEdit={() => setMode("edit")}
        onRfq={onRfqCreated ? () => setMode("rfq") : undefined}
        onChanged={(r) => {
          setOpen(r);
          load();
        }}
      />
    );

  return (
    <section>
      <h2>Requisitions</h2>
      {error && <p role="alert">{error}</p>}
      {canCreate && (
        <button type="button" onClick={() => setMode("new")}>
          New requisition
        </button>
      )}
      {rows.length === 0 ? (
        <p>No requisitions yet.</p>
      ) : (
        <ul>
          {rows.map((r) => (
            <li key={r.id}>
              <button type="button" className="link" onClick={() => setOpen(r)}>
                {`${r.number ?? "Draft"} ${r.title}`}
              </button>{" "}
              <small>
                {label(r.status)} · {r.total_estimate}
              </small>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function Detail({
  requisition,
  mine,
  onBack,
  onEdit,
  onRfq,
  onChanged,
}: {
  requisition: Requisition;
  mine: boolean;
  onBack: () => void;
  onEdit: () => void;
  onRfq?: () => void;
  onChanged: (r: Requisition) => void;
}) {
  const [comments, setComments] = useState<Comment[]>([]);
  const [history, setHistory] = useState<Approval[]>([]);
  const [error, setError] = useState("");
  const editable = mine && (requisition.status === "draft" || requisition.status === "returned");

  const refresh = useCallback(async () => {
    try {
      const [c, h] = await Promise.all([procurement.comments(requisition.id), procurement.approvalHistory(requisition.id)]);
      setComments(c);
      setHistory(h);
    } catch (problem) {
      setError((problem as Error).message);
    }
  }, [requisition.id]);
  useEffect(() => {
    refresh();
  }, [refresh, requisition.status]);

  async function act(action: () => Promise<Requisition>) {
    setError("");
    try {
      onChanged(await action());
    } catch (problem) {
      setError((problem as Error).message);
    }
  }

  const reasons = history.flatMap((h) => h.tasks).filter((t) => t.reason);

  return (
    <section>
      <button type="button" className="link" onClick={onBack}>
        Back to requisitions
      </button>
      <h2>{requisition.title}</h2>
      <p>
        {requisition.number ? `${requisition.number} · ` : ""}
        {label(requisition.status)} · needed by {requisition.needed_by ?? "not set"} · total {requisition.total_estimate}
      </p>
      <ul>
        {requisition.lines.map((l) => (
          <li key={l.line_no}>
            {l.description}: {Number(l.quantity)}
            {l.estimated_unit_price ? ` at ${l.estimated_unit_price}` : ""}
          </li>
        ))}
      </ul>
      {reasons.map((t) => (
        <p key={t.id}>
          <strong>{label(t.status)}:</strong> {t.reason}
        </p>
      ))}
      {error && <p role="alert">{error}</p>}
      {onRfq && requisition.status === "approved" && (
        <button type="button" onClick={onRfq}>
          Create RFQ
        </button>
      )}
      {editable && (
        <>
          <button type="button" onClick={() => act(() => procurement.submitRequisition(requisition.id))}>
            Submit for approval
          </button>
          <button type="button" onClick={onEdit}>
            Edit
          </button>
          <button type="button" onClick={() => act(() => procurement.cancelRequisition(requisition.id))}>
            Cancel requisition
          </button>
        </>
      )}
      <h3>Comments</h3>
      <ul>
        {comments.map((c) => (
          <li key={c.id}>{c.body}</li>
        ))}
      </ul>
      <form
        onSubmit={async (event) => {
          event.preventDefault();
          const form = event.currentTarget;
          const text = String(new FormData(form).get("comment")).trim();
          if (!text) return;
          try {
            await procurement.addComment(requisition.id, text);
            form.reset();
            refresh();
          } catch (problem) {
            setError((problem as Error).message);
          }
        }}
      >
        <label>
          Add a comment
          <input name="comment" />
        </label>
        <button type="submit">Post comment</button>
      </form>
    </section>
  );
}
