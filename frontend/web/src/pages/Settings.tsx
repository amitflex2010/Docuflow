import { useEffect, useState, type FormEvent } from "react";
import { access, ROLES, type Member, type OrgSettings } from "../services/api";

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
          <li key={m.user_id}>
            {m.email} <small>{m.roles.map((r) => r.replace(/_/g, " ")).join(", ")}</small>
          </li>
        ))}
      </ul>
      {canInvite && <InviteForm />}
      {details && <Details initial={details} canEdit={canEdit} />}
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
          <label key={role}>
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
