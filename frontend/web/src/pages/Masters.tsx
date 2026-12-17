import { useCallback, useEffect, useState, type FormEvent } from "react";
import { procurement, type Named, type Supplier } from "../services/api";

export default function Masters({ canManage }: { canManage: boolean }) {
  const [suppliers, setSuppliers] = useState<Supplier[]>([]);
  const [units, setUnits] = useState<Named[]>([]);
  const [items, setItems] = useState<Named[]>([]);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      const [s, u, i] = await Promise.all([procurement.suppliers(), procurement.units(), procurement.items()]);
      setSuppliers(s);
      setUnits(u);
      setItems(i);
    } catch (problem) {
      setError((problem as Error).message);
    }
  }, []);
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
