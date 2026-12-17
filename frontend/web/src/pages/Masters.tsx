import { useCallback, useEffect, useState, type FormEvent } from "react";
import { procurement, type Department, type Member, type Named, type Supplier } from "../services/api";

export default function Masters({ canManage }: { canManage: boolean }) {
  const [suppliers, setSuppliers] = useState<Supplier[]>([]);
  const [units, setUnits] = useState<Named[]>([]);
  const [items, setItems] = useState<Named[]>([]);
  const [departments, setDepartments] = useState<Department[]>([]);
  const [people, setPeople] = useState<Member[]>([]);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      const [s, u, i, d] = await Promise.all([
        procurement.suppliers(),
        procurement.units(),
        procurement.items(),
        procurement.departments(),
      ]);
      setSuppliers(s);
      setUnits(u);
      setItems(i);
      setDepartments(d);
      if (canManage) setPeople(await procurement.members());
    } catch (problem) {
      setError((problem as Error).message);
    }
  }, [canManage]);
  useEffect(() => {
    load();
  }, [load]);

  async function run(event: FormEvent<HTMLFormElement>, action: (data: FormData) => Promise<unknown>) {
    event.preventDefault();
    const form = event.currentTarget;
    setError("");
    try {
      await action(new FormData(form));
      form.reset();
      await load();
    } catch (problem) {
      setError((problem as Error).message);
    }
  }

  async function activate(supplier: Supplier) {
    try {
      await procurement.setSupplierStatus(supplier.id, "active", null);
      await load();
    } catch (problem) {
      setError((problem as Error).message);
    }
  }

  return (
    <section>
      <h2>Suppliers, items and units</h2>
      {error && <p role="alert">{error}</p>}
      <h3>Suppliers</h3>
      <ul>
        {suppliers.map((s) => (
          <li key={s.id}>
            <span>{s.name}</span> <small>{s.status.replace("_", " ")}</small>{" "}
            {canManage && s.status === "pending" && (
              <button type="button" onClick={() => activate(s)}>
                Activate
              </button>
            )}
          </li>
        ))}
      </ul>
      {canManage && (
        <form onSubmit={(e) => run(e, (d) => procurement.createSupplier(String(d.get("name")).trim(), String(d.get("gstin")).trim().toUpperCase() || null))}>
          <label>
            Supplier name
            <input name="name" required />
          </label>
          <label>
            GSTIN
            <input name="gstin" />
          </label>
          <button type="submit">Add supplier</button>
        </form>
      )}
      <h3>Departments</h3>
      <ul>
        {departments.map((d) => (
          <li key={d.id}>
            <span>{d.name}</span>{" "}
            <small>
              head: {people.find((p) => p.user_id === d.head_user_id)?.email ?? "none"} · {d.member_ids.length} people
            </small>
          </li>
        ))}
      </ul>
      {canManage && (
        <form
          onSubmit={(e) =>
            run(e, async (d) => {
              const head = String(d.get("head")) || null;
              const created = await procurement.createDepartment(String(d.get("name")).trim(), head);
              // The head belongs to the department, so they can raise requisitions in it too.
              const ids = new Set(d.getAll("member").map(String));
              if (head) ids.add(head);
              if (ids.size > 0) await procurement.setDepartmentMembers(created.id, [...ids]);
            })
          }
        >
          <label>
            Department name
            <input name="name" required />
          </label>
          <label>
            Department head
            <select name="head">
              <option value="">No head yet</option>
              {people.map((p) => (
                <option key={p.user_id} value={p.user_id}>
                  {p.email}
                </option>
              ))}
            </select>
          </label>
          <fieldset>
            <legend>Members</legend>
            {people.map((p) => (
              <label key={p.user_id} className="check">
                <input type="checkbox" name="member" value={p.user_id} aria-label={`Member: ${p.email}`} />
                {p.email}
              </label>
            ))}
          </fieldset>
          <button type="submit">Add department</button>
        </form>
      )}
      <h3>Items</h3>
      <ul>
        {items.map((i) => (
          <li key={i.id}>
            {i.code} <span>{i.name}</span>
          </li>
        ))}
      </ul>
      {canManage && (
        <>
          <form onSubmit={(e) => run(e, (d) => procurement.createUnit(String(d.get("code")).trim(), String(d.get("name")).trim()))}>
            <label>
              Unit code
              <input name="code" required />
            </label>
            <label>
              Unit name
              <input name="name" required />
            </label>
            <button type="submit">Add unit</button>
          </form>
          <form
            onSubmit={(e) =>
              run(e, (d) => procurement.createItem(String(d.get("code")).trim(), String(d.get("name")).trim(), String(d.get("unit"))))
            }
          >
            <label>
              Item code
              <input name="code" required />
            </label>
            <label>
              Item name
              <input name="name" required />
            </label>
            <label>
              Item unit
              <select name="unit" required>
                <option value="">Choose</option>
                {units.map((u) => (
                  <option key={u.id} value={u.id}>
                    {u.code}
                  </option>
                ))}
              </select>
            </label>
            <button type="submit">Add item</button>
          </form>
        </>
      )}
    </section>
  );
}
