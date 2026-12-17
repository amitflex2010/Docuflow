import { useState } from "react";
import { access, api } from "../services/api";
import AuthForm from "./AuthForm";

export default function Login({ onDone, onSwitch }: { onDone: () => Promise<void>; onSwitch: () => void }) {
  const [forgot, setForgot] = useState(false);

  if (forgot)
    return (
      <AuthForm
        title="Reset your password"
        submitLabel="Send reset link"
        switchLabel="Back to sign in"
        onSwitch={() => setForgot(false)}
        fields={[{ name: "email", label: "Email", type: "email", autoComplete: "email" }]}
        onSubmit={async ({ email }) => (await access.requestReset(email)).detail}
      />
    );

  return (
    <>
      <AuthForm
        title="Sign in"
        submitLabel="Sign in"
        switchLabel="Create an account"
        onSwitch={onSwitch}
        fields={[
          { name: "email", label: "Email", type: "email", autoComplete: "email" },
          { name: "password", label: "Password", type: "password", autoComplete: "current-password" },
        ]}
        onSubmit={async ({ email, password }) => {
          await api.login(email, password);
          await onDone();
        }}
      />
      <p className="page">
        <button type="button" className="link" onClick={() => setForgot(true)}>
          Forgot password?
        </button>
      </p>
    </>
  );
}
