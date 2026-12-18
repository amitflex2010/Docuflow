import { useCallback, useEffect, useState } from "react";
import { procurement, rfqApi, type Award, type InboxItem } from "../services/api";
import RfqComparison, { AwardSummary } from "./RfqComparison";

export default function Approvals() {
  const [items, setItems] = useState<InboxItem[] | null>(null);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      setItems(await procurement.inbox());
    } catch (problem) {
      setError((problem as Error).message);
    }
  }, []);
  useEffect(() => {
    load();
  }, [load]);

  async function decide(item: InboxItem, action: "approve" | "reject" | "return", reason: string) {
    if (action !== "approve" && !reason.trim()) {
      setError("Give a reason for rejecting or returning.");
      return;
    }
    setError("");
    try {
      await procurement.decide(item.task_id, action, reason.trim() || null);
      await load();
    } catch (problem) {
      setError((problem as Error).message);
    }
  }

  return (
    <section>
      <h2>Approvals</h2>
      {error && <p role="alert">{error}</p>}
      {items && items.length === 0 && <p>Nothing is waiting for you.</p>}
      <ul>
        {items?.map((item) => (
          <Task key={item.task_id} item={item} onDecide={decide} />
        ))}
      </ul>
    </section>
  );
}

function Task({
  item,
  onDecide,
}: {
  item: InboxItem;
  onDecide: (item: InboxItem, action: "approve" | "reject" | "return", reason: string) => void;
}) {
  const [reason, setReason] = useState("");
  return (
    <li>
      {item.object_type === "award" && <small>Supplier award · </small>}
      {item.object_type === "purchase_order" && <small>Purchase order · </small>}
      <strong>{item.number}</strong> {item.title} · {item.total_estimate}
      {item.needed_by ? ` · needed by ${item.needed_by}` : ""}
      {item.object_type === "award" && item.rfq_id && <AwardDetail rfqId={item.rfq_id} awardId={item.object_id!} />}
      {item.differences && (
        <ul>
          {item.differences.map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
      )}
      <label>
        Reason
        <input value={reason} onChange={(e) => setReason(e.target.value)} />
      </label>
      <button type="button" onClick={() => onDecide(item, "approve", reason)}>
        Approve
      </button>
      <button type="button" onClick={() => onDecide(item, "return", reason)}>
        Return
      </button>
      <button type="button" onClick={() => onDecide(item, "reject", reason)}>
        Reject
      </button>
    </li>
  );
}

// An approver decides on the lines, the reasons and, if wanted, the whole comparison behind them.
function AwardDetail({ rfqId, awardId }: { rfqId: string; awardId: string }) {
  const [award, setAward] = useState<Award | null>(null);
  const [comparing, setComparing] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    rfqApi.awards(rfqId).then(
      (all) => setAward(all.find((a) => a.id === awardId) ?? all[0] ?? null),
      (problem) => setError((problem as Error).message),
    );
  }, [rfqId, awardId]);
  return (
    <div>
      {error && <p role="alert">{error}</p>}
      {award && <AwardSummary award={award} />}
      <button type="button" className="link" onClick={() => setComparing(!comparing)}>
        {comparing ? "Hide the comparison" : "Show the comparison"}
      </button>
      {comparing && <RfqComparison rfq={{ id: rfqId, status: "evaluation" }} />}
    </div>
  );
}
