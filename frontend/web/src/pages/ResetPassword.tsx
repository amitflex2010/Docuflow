import { useState } from "react";
import { access } from "../services/api";
import AuthForm from "./AuthForm";

export default function ResetPassword({ token }: { token: string }) {
  const [done, setDone] = useState(false);

  if (done)
    return (
      <main className="card">
        <p className="brand">DocuFlow AI</p>
        <p role="status">Your password has been changed. You have been signed out everywhere.</p>
        <a href="/">Sign in</a>
      </main>
    );

  return (
    <AuthForm
      title="Choose a new password"
      submitLabel="Set password"
      switchLabel="Back to sign in"
      onSwitch={() => window.location.assign("/")}
      fields={[{ name: "password", label: "New password", type: "password", autoComplete: "new-password", minLength: 10 }]}
      onSubmit={async ({ password }) => {
        await access.confirmReset(token, password);
        setDone(true);
      }}
    />
  );
}
