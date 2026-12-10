import type { ReactNode } from "react";
import { LOCAL, signOut } from "../auth";
import type { View } from "./Welcome";

// The bar on every page once signed in: which view, who, and sign out.
export function Shell(props: { email: string; view: View; onSwitch: (view: View) => void; children: ReactNode }) {
  return (
    <>
      <header className="portal-bar">
        <a href="#/" className="portal-name">
          Claurich claims portal
        </a>
        <div className="view-switch" role="group" aria-label="View">
          {(["developer", "assessor"] as const).map((view) => (
            <button key={view} className={props.view === view ? "on" : ""} onClick={() => props.onSwitch(view)}>
              {view === "developer" ? "Developer" : "Assessor"}
            </button>
          ))}
        </div>
        <span className="spacer" />
        <span className="muted">{props.email}</span>
        {!LOCAL && <button onClick={signOut}>Sign out</button>}
      </header>
      {props.children}
    </>
  );
}

// The assessor view is built in a later phase; until then it says so plainly.
export function AssessorHome({ onSwitch }: { onSwitch: (view: View) => void }) {
  return (
    <div className="page">
      <div className="card pad">
        <h2>Assessor view</h2>
        <p className="muted">
          The assessor view, with each claim's steps in plain language, review actions and the PDS library, is on its
          way. Until then, the developer view shows every claim in full.
        </p>
        <button onClick={() => onSwitch("developer")}>Open the developer view</button>
      </div>
    </div>
  );
}
