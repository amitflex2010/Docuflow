import { useCallback, useEffect, useState } from "react";
import { ApiError, portalApi, type PortalMe, type PortalRfq, type PortalRfqItem } from "../services/api";
import AuthForm from "./AuthForm";
import { PortalOrderDetail, PortalOrderList } from "./PortalOrders";
import PortalQuote, { PortalClarifications } from "./PortalQuote";

const when = (instant: string | null) => (instant ? new Date(instant).toLocaleString() : "not set");
const state = (r: { status: string; accepting: boolean }) => (r.accepting ? "open" : r.status === "published" ? "closed" : r.status);

// The supplier side. It never uses the buyer's api calls: different cookie, different routes.
export default function Portal() {
  const token = new URLSearchParams(window.location.search).get("token");
  const [me, setMe] = useState<PortalMe | null>(null);
  const [checked, setChecked] = useState(false);

  const load = useCallback(async () => {
    try {
      setMe(await portalApi.me());
    } catch (problem) {
      if (!(problem instanceof ApiError && problem.status === 401)) console.error("portal check failed");
      setMe(null);
    }
    setChecked(true);
  }, []);
  useEffect(() => {
    load();
  }, [load]);

  if (!checked) return <p className="page">Loading…</p>;
  if (me) return <Signed me={me} onSignedOut={load} />;
  if (token && window.location.pathname === "/portal/accept")
    return (
      <AuthForm
        title="Set up your supplier account"
        submitLabel="Create account"
        switchLabel="I already have an account"
        onSwitch={() => window.location.assign("/portal")}
        fields={[
          { name: "full_name", label: "Your name", autoComplete: "name" },
          { name: "password", label: "Choose a password", type: "password", autoComplete: "new-password", minLength: 10 },
        ]}
        onSubmit={async ({ full_name, password }) => {
          await portalApi.accept({ token, full_name, password });
          window.history.replaceState({}, "", "/portal"); // the link is spent: do not leave it in the address bar
          await load();
        }}
      />
    );
  return (
    <AuthForm
      title="Supplier sign in"
      submitLabel="Sign in"
      switchLabel="Back to DocuFlow"
      onSwitch={() => window.location.assign("/")}
      fields={[
        { name: "email", label: "Email", type: "email", autoComplete: "username" },
        { name: "password", label: "Password", type: "password", autoComplete: "current-password" },
      ]}
      onSubmit={async ({ email, password }) => {
        await portalApi.login(email, password);
        await load();
      }}
    />
  );
}

function Signed({ me, onSignedOut }: { me: PortalMe; onSignedOut: () => Promise<void> }) {
  const [openId, setOpenId] = useState<string | null>(() => {
    const m = window.location.pathname.match(/^\/portal\/rfqs\/([\w-]+)$/);
    return m ? m[1] : null;
  });
  const [orderId, setOrderId] = useState<string | null>(null);
  return (
    <>
      <header>
        <p className="brand">DocuFlow AI · Supplier portal</p>
        <span>{me.full_name}</span>
        <button type="button" onClick={() => portalApi.logout().then(onSignedOut)}>
          Sign out
        </button>
      </header>
      <main className="page">
        {me.supplier_name && <h1>{me.supplier_name}</h1>}
        {orderId ? (
          <PortalOrderDetail id={orderId} onBack={() => setOrderId(null)} />
        ) : openId ? (
          <Detail id={openId} onBack={() => setOpenId(null)} />
        ) : (
          <>
            <List onOpen={setOpenId} />
            <PortalOrderList onOpen={setOrderId} />
          </>
        )}
      </main>
    </>
  );
}

function List({ onOpen }: { onOpen: (id: string) => void }) {
  const [rows, setRows] = useState<PortalRfqItem[] | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    portalApi.rfqs().then(setRows, (problem) => setError((problem as Error).message));
  }, []);
  return (
    <section>
      <h2>Requests for quotation</h2>
      {error && <p role="alert">{error}</p>}
      {rows && rows.length === 0 && <p>Nothing has been sent to you yet.</p>}
      <ul>
        {(rows ?? []).map((r) => (
          <li key={r.id}>
            <button type="button" className="link" onClick={() => onOpen(r.id)}>
              {`${r.number ?? ""} ${r.title}`}
            </button>{" "}
            <small>
              {r.buyer_name} · {state(r)} · closes {when(r.deadline)}
            </small>
          </li>
        ))}
      </ul>
    </section>
  );
}

function Detail({ id, onBack }: { id: string; onBack: () => void }) {
  const [rfq, setRfq] = useState<PortalRfq | null>(null);
  const [error, setError] = useState("");
  const [declining, setDeclining] = useState(false);
  const reload = useCallback(() => {
    portalApi.rfq(id).then(setRfq, (problem) => setError((problem as Error).message));
  }, [id]);
  useEffect(() => {
    reload();
  }, [reload]);

  async function decline() {
    setError("");
    setDeclining(false);
    try {
      await portalApi.decline(id);
      reload();
    } catch (problem) {
      setError((problem as Error).message);
    }
  }

  async function download(attachmentId: string) {
    try {
      window.open((await portalApi.fileLink(id, attachmentId)).url, "_blank", "noopener");
    } catch (problem) {
      setError((problem as Error).message);
    }
  }

  return (
    <section>
      <button type="button" className="link" onClick={onBack}>
        Back to your requests
      </button>
      {error && <p role="alert">{error}</p>}
      {rfq && (
        <>
          <h2>{rfq.title}</h2>
          <p>
            {rfq.number} · {rfq.buyer_name} · {state(rfq)} · closes {when(rfq.deadline)}
          </p>
          {!rfq.accepting && <p role="status">This request is {state(rfq)}. It is not accepting responses.</p>}
          {rfq.outcome && <p role="status">{rfq.outcome === "selected" ? "Your quotation was selected." : "Your quotation was not selected."}</p>}
          {rfq.specification && <p>{rfq.specification}</p>}
          {rfq.delivery_terms && <p>Delivery: {rfq.delivery_terms}</p>}
          {rfq.payment_terms && <p>Payment: {rfq.payment_terms}</p>}
          <h3>Items</h3>
          <ul>
            {rfq.lines.map((l) => (
              <li key={l.line_no}>
                {l.description}: {Number(l.quantity)} {l.unit_code ?? ""}
              </li>
            ))}
          </ul>
          {rfq.attachments.length > 0 && (
            <>
              <h3>Files</h3>
              <ul>
                {rfq.attachments.map((a) => (
                  <li key={a.id}>
                    <button type="button" className="link" onClick={() => download(a.id)}>
                      {a.filename}
                    </button>
                  </li>
                ))}
              </ul>
            </>
          )}
          <PortalQuote rfq={rfq} onChanged={reload} />
          <PortalClarifications rfq={rfq} />
          {rfq.accepting && ["invited", "viewed"].includes(rfq.invitation_status) && (
            <div>
              {declining ? (
                <>
                  <p>Declining cannot be undone: you will not be able to quote on this request.</p>
                  <button type="button" onClick={decline}>
                    Yes, decline
                  </button>{" "}
                  <button type="button" onClick={() => setDeclining(false)}>
                    Keep the request
                  </button>
                </>
              ) : (
                <button type="button" onClick={() => setDeclining(true)}>
                  Decline to quote
                </button>
              )}
            </div>
          )}
        </>
      )}
    </section>
  );
}
