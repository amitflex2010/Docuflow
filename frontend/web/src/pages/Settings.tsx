import { useEffect, useState, type FormEvent } from "react";
import { access, awardSettings, orderApi, procurement, ROLES, type AwardPolicy, type Criterion, type Member, type OrgSettings, matchApi, type MatchPolicy } from "../services/api";

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];

export default function Settings({ permissions }: { permissions: string[] }) {
  const canInvite = permissions.includes("members.manage");
  const canEdit = permissions.includes("settings.manage");
  const [members, setMembers] = useState<Member[]>([]);
  const [details, setDetails] = useState<OrgSettings | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    Promise.all([access.members(), access.settings()]).then(
      ([m, s]) => {
        setMembers(m);
        setDetails(s);
      },
      (problem) => setError((problem as Error).message),
    );
  }, []);

  return (
    <section>
      <h2>Settings</h2>
      {error && <p role="alert">{error}</p>}
      <h3>People</h3>
      <ul>
        {members.map((m) => (
          <MemberRow
            key={m.user_id}
            member={m}
            canManage={canInvite}
            onChanged={(updated) => setMembers(members.map((x) => (x.user_id === updated.user_id ? updated : x)))}
            onRemoved={() => setMembers(members.filter((x) => x.user_id !== m.user_id))}
          />
        ))}
      </ul>
      {canInvite && <InviteForm />}
      {details && <Details initial={details} canEdit={canEdit} />}
      {canEdit && <Scoring />}
      {canEdit && <AwardApproval />}
      {canEdit && <OrderApproval />}
      {canEdit && <Matching />}
    </section>
  );
}

function InviteForm() {
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    setMessage("");
    setError("");
    try {
      const result = await access.invite(String(data.get("email")), data.getAll("role").map(String));
      setMessage(result.detail);
      form.reset();
    } catch (problem) {
      setError((problem as Error).message);
    }
  }

  return (
    <form onSubmit={submit}>
      <label>
        Invite by email
        <input name="email" type="email" required />
      </label>
      <fieldset>
        <legend>Roles</legend>
        {ROLES.map((role) => (
          <label key={role} className="check">
            <input type="checkbox" name="role" value={role} />
            {role}
          </label>
        ))}
      </fieldset>
      {error && <p role="alert">{error}</p>}
      {message && <p role="status">{message}</p>}
      <button type="submit">Send invitation</button>
    </form>
  );
}

function Details({ initial, canEdit }: { initial: OrgSettings; canEdit: boolean }) {
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    setMessage("");
    setError("");
    try {
      await access.saveSettings({
        gstin: String(data.get("gstin")).trim().toUpperCase() || null,
        address: String(data.get("address")).trim() || null,
        timezone: String(data.get("timezone")),
        financial_year_start_month: Number(data.get("month")),
      });
      setMessage("Saved.");
    } catch (problem) {
      setError((problem as Error).message);
    }
  }

  return (
    <form onSubmit={submit}>
      <h3>Organization details</h3>
      <label>
        GSTIN
        <input name="gstin" defaultValue={initial.gstin ?? ""} disabled={!canEdit} />
      </label>
      <label>
        Address
        <textarea name="address" defaultValue={initial.address ?? ""} disabled={!canEdit} />
      </label>
      <label>
        Time zone
        <input name="timezone" defaultValue={initial.timezone} disabled={!canEdit} required />
      </label>
      <label>
        Financial year starts in
        <select name="month" defaultValue={initial.financial_year_start_month} disabled={!canEdit}>
          {MONTHS.map((name, index) => (
            <option key={name} value={index + 1}>
              {name}
            </option>
          ))}
        </select>
      </label>
      {error && <p role="alert">{error}</p>}
      {message && <p role="status">{message}</p>}
      {canEdit && <button type="submit">Save details</button>}
    </form>
  );
}

function MemberRow({
  member,
  canManage,
  onChanged,
  onRemoved,
}: {
  member: Member;
  canManage: boolean;
  onChanged: (m: Member) => void;
  onRemoved: () => void;
}) {
  const [roles, setRoles] = useState<string[]>(member.roles);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  async function run(action: () => Promise<void>) {
    setMessage("");
    setError("");
    try {
      await action();
    } catch (problem) {
      setError((problem as Error).message);
    }
  }

  return (
    <li>
      <span>{member.email}</span> <small>{member.roles.map((r) => r.replace(/_/g, " ")).join(", ")}</small>
      {canManage && (
        <>
          <fieldset>
            <legend>{`Roles for ${member.email}`}</legend>
            {ROLES.map((role) => (
              <label key={role} className="check">
                <input
                  type="checkbox"
                  aria-label={`${member.email}: ${role}`}
                  checked={roles.includes(role)}
                  onChange={(e) => setRoles(e.target.checked ? [...roles, role] : roles.filter((r) => r !== role))}
                />
                {role}
              </label>
            ))}
          </fieldset>
          <button
            type="button"
            onClick={() =>
              run(async () => {
                onChanged(await procurement.changeRoles(member.user_id, roles));
                setMessage("Roles saved.");
              })
            }
          >
            Save roles
          </button>
          <button type="button" onClick={() => run(async () => { await procurement.removeMember(member.user_id); onRemoved(); })}>
            Remove
          </button>
          {error && <p role="alert">{error}</p>}
          {message && <p role="status">{message}</p>}
        </>
      )}
    </li>
  );
}

type CriterionRow = { name: string; kind: Criterion["kind"]; weight: string };

function Scoring() {
  const [rows, setRows] = useState<CriterionRow[] | null>(null);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  useEffect(() => {
    awardSettings.criteria().then(
      (found) => setRows(found.map((c) => ({ name: c.name, kind: c.kind, weight: String(c.weight) }))),
      (problem) => setError((problem as Error).message),
    );
  }, []);
  const change = (index: number, patch: Partial<CriterionRow>) =>
    setRows(rows!.map((row, i) => (i === index ? { ...row, ...patch } : row)));

  async function submit(event: FormEvent) {
    event.preventDefault();
    setMessage("");
    setError("");
    try {
      await awardSettings.saveCriteria(rows!.map((r) => ({ name: r.name, kind: r.kind, weight: Number(r.weight) })));
      setMessage("Saved. Evaluations already started keep their old list.");
    } catch (problem) {
      setError((problem as Error).message);
    }
  }

  return (
    <form onSubmit={submit}>
      <h3>How quotes are scored</h3>
      <p>Weights must add up to 100.</p>
      {rows?.map((row, i) => (
        <fieldset key={i}>
          <input aria-label={`Criterion name ${i + 1}`} value={row.name} onChange={(e) => change(i, { name: e.target.value })} required maxLength={80} />
          <select aria-label={`Kind ${i + 1}`} value={row.kind} onChange={(e) => change(i, { kind: e.target.value as Criterion["kind"] })}>
            <option value="price">Price</option>
            <option value="delivery">Delivery</option>
            <option value="warranty">Warranty</option>
            <option value="manual">Scored by hand</option>
          </select>
          <input aria-label={`Weight ${i + 1}`} type="number" min={1} max={100} value={row.weight} onChange={(e) => change(i, { weight: e.target.value })} required />
          <button type="button" onClick={() => setRows(rows.filter((_, other) => other !== i))}>
            Remove
          </button>
        </fieldset>
      ))}
      <button type="button" onClick={() => setRows([...(rows ?? []), { name: "", kind: "manual", weight: "" }])}>
        Add criterion
      </button>
      {error && <p role="alert">{error}</p>}
      {message && <p role="status">{message}</p>}
      <button type="submit">Save criteria</button>
    </form>
  );
}

function AwardApproval() {
  const [policy, setPolicy] = useState<AwardPolicy | null>(null);
  const [categories, setCategories] = useState<{ id: string; name: string }[]>([]);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  useEffect(() => {
    Promise.all([awardSettings.policy(), awardSettings.categories()]).then(
      ([p, c]) => {
        setPolicy(p);
        setCategories(c);
      },
      (problem) => setError((problem as Error).message),
    );
  }, []);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setMessage("");
    setError("");
    try {
      setPolicy(await awardSettings.savePolicy(policy!));
      setMessage("Saved. Awards already waiting keep the old rule.");
    } catch (problem) {
      setError((problem as Error).message);
    }
  }

  return (
    <form onSubmit={submit}>
      <h3>Award approval</h3>
      {error && <p role="alert">{error}</p>}
      {policy && (
        <>
          <p>A second person approves every award. A high value one needs an owner, admin or finance approver.</p>
          <label>
            High value above (INR)
            <input type="number" min={0} step="0.01" value={policy.high_value_threshold} onChange={(e) => setPolicy({ ...policy, high_value_threshold: e.target.value })} required />
          </label>
          {categories.length > 0 && (
            <fieldset>
              <legend>Categories that are always high value</legend>
              {categories.map((c) => (
                <label key={c.id} className="check">
                  <input
                    type="checkbox"
                    checked={policy.high_value_category_ids.includes(c.id)}
                    onChange={(e) =>
                      setPolicy({
                        ...policy,
                        high_value_category_ids: e.target.checked
                          ? [...policy.high_value_category_ids, c.id]
                          : policy.high_value_category_ids.filter((id) => id !== c.id),
                      })
                    }
                  />
                  {c.name}
                </label>
              ))}
            </fieldset>
          )}
          <label className="check">
            <input type="checkbox" checked={policy.notify_unsuccessful} onChange={(e) => setPolicy({ ...policy, notify_unsuccessful: e.target.checked })} />
            Tell suppliers who were not selected
          </label>
          {message && <p role="status">{message}</p>}
          <button type="submit">Save approval policy</button>
        </>
      )}
    </form>
  );
}

function OrderApproval() {
  const [every, setEvery] = useState<boolean | null>(null);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  useEffect(() => {
    orderApi.policy().then(
      (p) => setEvery(p.approve_every_order),
      (problem) => setError((problem as Error).message),
    );
  }, []);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setMessage("");
    setError("");
    try {
      setEvery((await orderApi.savePolicy({ approve_every_order: every! })).approve_every_order);
      setMessage("Saved. Orders already waiting are not changed.");
    } catch (problem) {
      setError((problem as Error).message);
    }
  }

  return (
    <form onSubmit={submit}>
      <h3>Purchase order approval</h3>
      {error && <p role="alert">{error}</p>}
      {every !== null && (
        <>
          <p>An order that only repeats its approved award goes through. One that was changed needs a second person.</p>
          <label className="check">
            <input type="checkbox" checked={every} onChange={(e) => setEvery(e.target.checked)} />
            Ask for approval of every purchase order
          </label>
          {message && <p role="status">{message}</p>}
          <button type="submit">Save order policy</button>
        </>
      )}
    </form>
  );
}

const MODES: [string, string][] = [
  ["order", "The order only (services)"],
  ["receipt", "The order and what was received"],
  ["inspection", "The order, receipts and what passed inspection"],
];

function Matching() {
  const [policy, setPolicy] = useState<MatchPolicy | null>(null);
  const [categories, setCategories] = useState<{ id: string; name: string }[]>([]);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  useEffect(() => {
    const report = (problem: unknown) => setError((problem as Error).message);
    matchApi.policy().then(setPolicy, report);
    awardSettings.categories().then(setCategories, report);
  }, []);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setMessage("");
    setError("");
    const { version, ...body } = policy!;
    try {
      setPolicy(await matchApi.savePolicy(body));
      setMessage("Saved. It applies to invoices matched from now on.");
    } catch (problem) {
      setError((problem as Error).message);
    }
  }

  const change = (values: Partial<MatchPolicy>) => setPolicy({ ...policy!, ...values });
  const rule = (index: number, values: object) =>
    change({ categories: policy!.categories.map((r, i) => (i === index ? { ...r, ...values } : r)) });
  const modes = MODES.map(([value, name]) => (
    <option key={value} value={value}>
      {name}
    </option>
  ));
  const number = (name: string, value: string, set: (value: string) => void) => (
    <label>
      {name}
      <input type="number" min="0" step="any" required value={value} onChange={(e) => set(e.target.value)} />
    </label>
  );

  return (
    <form onSubmit={submit}>
      <h3>Invoice matching</h3>
      {error && <p role="alert">{error}</p>}
      {policy && (
        <>
          <label>
            Compare invoices with
            <select value={policy.mode} onChange={(e) => change({ mode: e.target.value })}>
              {modes}
            </select>
          </label>
          {number("Quantity tolerance %", policy.quantity_pct, (v) => change({ quantity_pct: v }))}
          {number("Price tolerance %", policy.price_pct, (v) => change({ price_pct: v }))}
          {number("Tax and total tolerance (Rs)", policy.amount, (v) => change({ amount: v }))}
          {policy.categories.map((r, index) => (
            <fieldset key={index}>
              <label>
                Category, rule {index + 1}
                <select required value={r.category_id} onChange={(e) => rule(index, { category_id: e.target.value })}>
                  <option value="">Choose one</option>
                  {categories.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Compare with, rule {index + 1}
                <select value={r.mode} onChange={(e) => rule(index, { mode: e.target.value })}>
                  {modes}
                </select>
              </label>
              {number(`Quantity %, rule ${index + 1}`, r.quantity_pct, (v) => rule(index, { quantity_pct: v }))}
              {number(`Price %, rule ${index + 1}`, r.price_pct, (v) => rule(index, { price_pct: v }))}
              <button type="button" className="link" onClick={() => change({ categories: policy.categories.filter((_, i) => i !== index) })}>
                Remove rule {index + 1}
              </button>
            </fieldset>
          ))}
          <button
            type="button"
            className="link"
            onClick={() => change({ categories: [...policy.categories, { category_id: "", mode: "receipt", quantity_pct: "0", price_pct: "0" }] })}
          >
            Add a category rule
          </button>
          {message && <p role="status">{message}</p>}
          <button type="submit">Save matching policy</button>
        </>
      )}
    </form>
  );
}
