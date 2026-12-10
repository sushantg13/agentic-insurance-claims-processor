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
