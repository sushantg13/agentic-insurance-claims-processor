export type View = "developer" | "assessor";

const VIEW = "claurich.view";

/** The view chosen in this browser tab, if any. */
export function chosenView(): View | null {
  try {
    const saved = sessionStorage.getItem(VIEW);
    return saved === "developer" || saved === "assessor" ? saved : null;
  } catch {
    return null;
  }
}

export function rememberView(view: View) {
  try {
    sessionStorage.setItem(VIEW, view);
  } catch {
    // No storage: the welcome screen shows again after a reload.
  }
}

// Shown once after signing in. Both views read the same claims; the choice is about how much
// detail to show, not about permissions (every user has the same access).
export function Welcome({ email, onChoose }: { email: string; onChoose: (view: View) => void }) {
  const name = email.split("@")[0].split(/[._-]/)[0];
  return (
    <div className="login">
      <div className="card login-card welcome">
        <h1>Hi{name ? ` ${name[0].toUpperCase()}${name.slice(1)}` : ""}, welcome to the Claurich Insurance Claim portal.</h1>
        <p className="muted">Please choose below how you'd like to work. You can switch at any time from the top bar.</p>
        <div className="choices">
          <button className="primary" onClick={() => onChoose("developer")}>
            Developer
          </button>
          <button className="primary" onClick={() => onChoose("assessor")}>
            Assessor
          </button>
        </div>
      </div>
    </div>
  );
}
