import { useEffect, useState } from "react";
import { access, type InvitationInfo } from "../services/api";
import AuthForm from "./AuthForm";

export default function AcceptInvite({ token }: { token: string }) {
  const [info, setInfo] = useState<InvitationInfo | null>(null);
  const [error, setError] = useState("");
  const [joined, setJoined] = useState(false);

  useEffect(() => {
    access.lookupInvitation(token).then(setInfo, (problem) => setError((problem as Error).message));
  }, [token]);

  async function join(values: { full_name?: string; password?: string }) {
    await access.acceptInvitation({ token, ...values });
    setJoined(true);
  }

  if (error)
    return (
      <main className="card">
        <p role="alert">{error}</p>
      </main>
    );
  if (!info) return <p className="page">Loading…</p>;
  if (joined)
    return (
      <main className="card">
        <p role="status">You have joined {info.organization}.</p>
        <a href="/">Continue</a>
      </main>
    );
  if (info.account_exists)
    return (
      <main className="card">
        <p className="brand">DocuFlow AI</p>
        <h1>Join {info.organization}</h1>
        <p>
          You already have an account for {info.email}. <a href="/">Sign in</a> with it, then open this link again and
          press Join.
        </p>
        <JoinButton onJoin={() => join({})} />
      </main>
    );
  return (
    <AuthForm
      title={`Join ${info.organization}`}
      submitLabel="Join"
      switchLabel="Back to sign in"
      onSwitch={() => window.location.assign("/")}
      fields={[
        { name: "full_name", label: "Your name", autoComplete: "name" },
        { name: "password", label: "Choose a password", type: "password", autoComplete: "new-password", minLength: 10 },
      ]}
      onSubmit={({ full_name, password }) => join({ full_name, password })}
    />
  );
}

function JoinButton({ onJoin }: { onJoin: () => Promise<void> }) {
  const [error, setError] = useState("");
  return (
    <>
      {error && <p role="alert">{error}</p>}
      <button type="button" onClick={() => onJoin().catch((problem) => setError((problem as Error).message))}>
        Join
      </button>
    </>
  );
}
