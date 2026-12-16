import { api } from "../services/api";
import AuthForm from "./AuthForm";

export default function Register({ onDone, onSwitch }: { onDone: () => Promise<void>; onSwitch: () => void }) {
  return (
    <AuthForm
      title="Create your organization"
      submitLabel="Create account"
      switchLabel="I already have an account"
      onSwitch={onSwitch}
      fields={[
        { name: "full_name", label: "Your name", autoComplete: "name" },
        { name: "organization_name", label: "Organization name", autoComplete: "organization" },
        { name: "email", label: "Email", type: "email", autoComplete: "email" },
        { name: "password", label: "Password", type: "password", autoComplete: "new-password", minLength: 10 },
      ]}
      onSubmit={async (values) => {
        await api.register(values as Parameters<typeof api.register>[0]);
        await onDone();
      }}
    />
  );
}
