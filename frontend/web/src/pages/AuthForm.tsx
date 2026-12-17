import { useState, type FormEvent } from "react";

type Props = {
  title: string;
  submitLabel: string;
  switchLabel: string;
  onSwitch: () => void;
  onSubmit: (values: Record<string, string>) => Promise<string | void>;
  fields: { name: string; label: string; type?: string; autoComplete: string; minLength?: number }[];
};

export default function AuthForm({ title, submitLabel, switchLabel, onSwitch, onSubmit, fields }: Props) {
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const values = Object.fromEntries(new FormData(event.currentTarget)) as Record<string, string>;
    setError("");
    setNotice("");
    setBusy(true);
    try {
      setNotice((await onSubmit(values)) ?? "");
    } catch (problem) {
      setError((problem as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="card">
      <p className="brand">DocuFlow AI</p>
      <h1>{title}</h1>
      <form onSubmit={submit}>
        {fields.map(({ label, ...input }) => (
          <label key={input.name}>
            {label}
            <input required {...input} />
          </label>
        ))}
        {error && <p role="alert">{error}</p>}
        {notice && <p role="status">{notice}</p>}
        <button type="submit" disabled={busy}>
          {submitLabel}
        </button>
      </form>
      <button type="button" className="link" onClick={onSwitch}>
        {switchLabel}
      </button>
    </main>
  );
}
