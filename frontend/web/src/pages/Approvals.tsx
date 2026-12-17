import { useCallback, useEffect, useState } from "react";
import { procurement, type InboxItem } from "../services/api";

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
      <strong>{item.number}</strong> {item.title} · {item.total_estimate}
      {item.needed_by ? ` · needed by ${item.needed_by}` : ""}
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
