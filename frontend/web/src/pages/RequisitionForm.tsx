import { useEffect, useState, type FormEvent } from "react";
import { procurement, type Department, type Named, type Requisition, type RequisitionInput } from "../services/api";

type Row = { description: string; quantity: string; unit_id: string; price: string };
const blank = (): Row => ({ description: "", quantity: "", unit_id: "", price: "" });

export default function RequisitionForm({
  initial,
  onSaved,
  onCancel,
}: {
  initial?: Requisition;
  onSaved: (saved: Requisition) => void;
  onCancel: () => void;
}) {
  const [departments, setDepartments] = useState<Department[]>([]);
  const [units, setUnits] = useState<Named[]>([]);
  const [costCentres, setCostCentres] = useState<Named[]>([]);
  const [rows, setRows] = useState<Row[]>(
    initial
      ? initial.lines.map((l) => ({
          description: l.description,
          quantity: String(Number(l.quantity)),
          unit_id: l.unit_id,
          price: l.estimated_unit_price ?? "",
        }))
      : [blank()],
  );
  const [error, setError] = useState("");

  useEffect(() => {
    Promise.all([procurement.departments(), procurement.units(), procurement.costCentres()]).then(
      ([d, u, c]) => {
        setDepartments(d);
        setUnits(u);
        setCostCentres(c);
      },
      (problem) => setError((problem as Error).message),
    );
  }, []);

  const change = (index: number, patch: Partial<Row>) =>
    setRows(rows.map((row, i) => (i === index ? { ...row, ...patch } : row)));

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const input: RequisitionInput = {
      title: String(data.get("title")).trim(),
      department_id: String(data.get("department")),
      cost_centre_id: String(data.get("cost_centre")) || null,
      needed_by: String(data.get("needed_by")) || null,
      priority: String(data.get("priority")),
      justification: String(data.get("justification")).trim() || null,
      lines: rows.map((r) => ({
        description: r.description.trim(),
        quantity: r.quantity.trim(),
        unit_id: r.unit_id,
        estimated_unit_price: r.price.trim() || null,
      })),
    };
    setError("");
    try {
      onSaved(
        initial
          ? await procurement.updateRequisition(initial.id, { ...input, version: initial.version })
          : await procurement.createRequisition(input),
      );
    } catch (problem) {
      setError((problem as Error).message);
    }
  }

  return (
    <form onSubmit={submit}>
      <h2>{initial ? "Edit requisition" : "New requisition"}</h2>
      <label>
        Title
        <input name="title" required defaultValue={initial?.title ?? ""} />
      </label>
      <label>
        Department
        {/* The key remounts the list once its options arrive, so the saved choice is selected. */}
        <select key={departments.length} name="department" required defaultValue={initial?.department_id ?? ""}>
          <option value="">Choose one</option>
          {departments.map((d) => (
            <option key={d.id} value={d.id}>
              {d.name}
            </option>
          ))}
        </select>
      </label>
      <label>
        Cost centre
        <select key={costCentres.length} name="cost_centre" defaultValue={initial?.cost_centre_id ?? ""}>
          <option value="">None</option>
          {costCentres.map((c) => (
            <option key={c.id} value={c.id}>
              {c.name}
            </option>
          ))}
        </select>
      </label>
      <label>
        Needed by
        <input name="needed_by" type="date" defaultValue={initial?.needed_by ?? ""} />
      </label>
      <label>
        Priority
        <select name="priority" defaultValue={initial?.priority ?? "normal"}>
          {["low", "normal", "high", "urgent"].map((p) => (
            <option key={p}>{p}</option>
          ))}
        </select>
      </label>
      <label>
        Justification
        <textarea name="justification" defaultValue={initial?.justification ?? ""} />
      </label>
      <h3>Lines</h3>
      {rows.map((row, i) => (
        <fieldset key={i}>
          <label>
            {`Description ${i + 1}`}
            <input value={row.description} onChange={(e) => change(i, { description: e.target.value })} required />
          </label>
          <label>
            {`Quantity ${i + 1}`}
            <input value={row.quantity} inputMode="decimal" onChange={(e) => change(i, { quantity: e.target.value })} required />
          </label>
          <label>
            {`Unit ${i + 1}`}
            <select key={units.length} value={row.unit_id} onChange={(e) => change(i, { unit_id: e.target.value })} required>
              <option value="">Choose</option>
              {units.map((u) => (
                <option key={u.id} value={u.id}>
                  {u.code}
                </option>
              ))}
            </select>
          </label>
          <label>
            {`Estimated price ${i + 1}`}
            <input value={row.price} inputMode="decimal" onChange={(e) => change(i, { price: e.target.value })} />
          </label>
          {rows.length > 1 && (
            <button type="button" onClick={() => setRows(rows.filter((_, j) => j !== i))}>
              {`Remove line ${i + 1}`}
            </button>
          )}
        </fieldset>
      ))}
      <button type="button" onClick={() => setRows([...rows, blank()])}>
        Add line
      </button>
      {error && <p role="alert">{error}</p>}
      <button type="submit">Save draft</button>
      <button type="button" className="link" onClick={onCancel}>
        Cancel
      </button>
    </form>
  );
}
