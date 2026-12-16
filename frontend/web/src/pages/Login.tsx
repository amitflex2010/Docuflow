import { api } from "../services/api";
import AuthForm from "./AuthForm";

export default function Login({ onDone, onSwitch }: { onDone: () => Promise<void>; onSwitch: () => void }) {
  return (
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
  );
}
