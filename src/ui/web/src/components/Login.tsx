import { useEffect, useState, type FormEvent } from "react";
import { confirmCode, explain, loadConfig, sendCode, type Pending, type Session } from "../auth";

// Two steps: the email, then the code Cognito emails to it. New and returning users see the same
// screens; sendCode works out which they are.
export function Login({ onSignedIn }: { onSignedIn: (session: Session) => void }) {
  const [domain, setDomain] = useState("v2.ai");
  const [email, setEmail] = useState("");
  const [code, setCode] = useState("");
  const [pending, setPending] = useState<Pending | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    loadConfig()
      .then((config) => setDomain(config.allowedEmailDomain))
      .catch((err) => setError(`The portal isn't configured: ${err}`));
  }, []);

  const run = async (step: () => Promise<void>) => {
    setBusy(true);
    setError("");
    try {
      await step();
    } catch (err) {
      setError(explain(err, domain));
    } finally {
      setBusy(false);
    }
  };

  const requestCode = (event?: FormEvent) => {
    event?.preventDefault();
    const address = (pending?.email ?? email).trim().toLowerCase();
    // The server refuses other domains too; this just says so sooner.
    if (!address.endsWith(`@${domain}`)) {
      setError(`Only @${domain} email addresses can use this portal.`);
      return;
    }
    run(async () => {
      setPending(await sendCode(address));
      setCode("");
    });
  };

  const submitCode = (event: FormEvent) => {
    event.preventDefault();
    if (pending) run(async () => onSignedIn(await confirmCode(pending, code)));
  };

  return (
    <div className="login">
      <div className="card login-card">
        <h1>Claurich claims portal</h1>
        {!pending ? (
          <form onSubmit={requestCode}>
            <p className="muted">Sign in with your V2 email. We'll email you a one-time code; there's no password.</p>
            <label htmlFor="email">Email</label>
            <input
              id="email"
              type="email"
              autoComplete="email"
              placeholder={`name@${domain}`}
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              autoFocus
              required
            />
            <button className="primary" type="submit" disabled={busy || !email}>
              {busy ? "Sending…" : "Email me a code"}
            </button>
          </form>
        ) : (
          <form onSubmit={submitCode}>
            <p className="muted">
              We've sent a code to <b>{pending.email}</b>. It expires in a few minutes.
            </p>
            <label htmlFor="code">Code</label>
            <input
              id="code"
              inputMode="numeric"
              autoComplete="one-time-code"
              value={code}
              onChange={(event) => setCode(event.target.value)}
              autoFocus
              required
            />
            <button className="primary" type="submit" disabled={busy || !code}>
              {busy ? "Checking…" : "Sign in"}
            </button>
            <div className="row login-links">
              <button type="button" className="link" onClick={() => requestCode()} disabled={busy}>
                Send a new code
              </button>
              <button type="button" className="link" onClick={() => setPending(null)} disabled={busy}>
                Use a different email
              </button>
            </div>
          </form>
        )}
        {error && <div className="error">{error}</div>}
      </div>
    </div>
  );
}
