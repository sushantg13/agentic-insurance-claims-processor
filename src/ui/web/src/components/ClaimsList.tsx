import { useState } from "react";
import { api, type ClaimRow } from "../api";
import { Chip, Failed, ago, money, useLoad } from "./common";
import { Key, OutcomeChip } from "./Key";
import { PdsLibrary } from "./PdsLibrary";
import { UploadClaim, UploadPds } from "./Uploads";

const FILTERS: Record<string, (row: ClaimRow) => boolean> = {
  All: () => true,
  Stuck: (row) => row.stuck,
  Routed: (row) => row.status === "ROUTED",
  Decided: (row) => row.status === "DECIDED",
};

export function HealthBar() {
  const { data, error } = useLoad(api.health, [], 15000);
  if (error) return <Failed error={error} />;
  if (!data) return null;
  return (
    <div className="health">
      {Object.entries(data.dlqs).map(([name, count]) => (
        <Chip key={name} value={`${name} DLQ ${count}`} tone={count ? "bad" : "ok"} />
      ))}
      {Object.entries(data.pipes).map(([name, state]) => (
        <Chip key={name} value={`${name} ${state.toLowerCase()}`} tone={state === "RUNNING" ? "" : "bad"} />
      ))}
    </div>
  );
}

export function ClaimsList() {
  const [filter, setFilter] = useState("All");
  const { data, error } = useLoad(api.claims, [], 10000);
  const [showKey, setShowKey] = useState(() => remembered());
  const [dialog, setDialog] = useState<"" | "pds" | "claim">("");
  const rows = (data ?? []).filter(FILTERS[filter]);
  const toggleKey = (open: boolean) => {
    setShowKey(open);
    try {
      localStorage.setItem(KEY_OPEN, open ? "1" : "");
    } catch {
      // No storage: the key just opens closed next time.
    }
  };
  return (
    <div className="page">
      <div className="topbar">
        <h1>Claims</h1>
        <span className="muted">refreshes every 10s</span>
        <span className="spacer" />
        {Object.keys(FILTERS).map((name) => (
          <button key={name} className={filter === name ? "on" : ""} onClick={() => setFilter(name)}>
            {name}
            {name === "Stuck" && data ? ` (${data.filter((row) => row.stuck).length})` : ""}
          </button>
        ))}
        <button className={showKey ? "on" : ""} onClick={() => toggleKey(!showKey)}>
          Key
        </button>
        <button className="primary" onClick={() => setDialog("claim")}>
          Upload claim
        </button>
        <button className="primary" onClick={() => setDialog("pds")}>
          Upload PDS
        </button>
      </div>
      <HealthBar />
      <Failed error={error} />
      <div className={showKey ? "with-key" : ""}>
        <div className="card">
          <table className="claims">
            <thead>
              <tr>
                <th>Claim</th>
                <th>Product</th>
                <th>Event</th>
                <th>Amount</th>
                <th>Status</th>
                <th>Cover</th>
                <th>Outcome</th>
                <th>Confidence</th>
                <th>Updated</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.claim_id} className="link" onClick={() => (location.hash = `#/claims/${row.claim_id}`)}>
                  <td className="mono">{row.claim_id}</td>
                  <td>{row.product}</td>
                  <td>{row.event_type}</td>
                  <td>{money(row.amount)}</td>
                  <td>
                    <Chip value={row.status} /> {row.stuck && <Chip value="stuck" tone="bad" />}
                  </td>
                  <td>{row.cover}</td>
                  <td>
                    <OutcomeChip outcome={row.outcome} routed={row.status === "ROUTED"} />
                  </td>
                  <td>{row.confidence ?? ""}</td>
                  <td className="muted" title={row.updated_at ?? ""}>
                    {ago(row.updated_at)}
                  </td>
                </tr>
              ))}
              {data && rows.length === 0 && (
                <tr>
                  <td colSpan={9} className="muted">
                    No claims match this filter.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
        {showKey && <Key onClose={() => toggleKey(false)} />}
      </div>
      <PdsLibrary />
      {dialog === "pds" && <UploadPds onClose={() => setDialog("")} />}
      {dialog === "claim" && <UploadClaim onClose={() => setDialog("")} />}
    </div>
  );
}

const KEY_OPEN = "claims-key-open";

function remembered() {
  try {
    return localStorage.getItem(KEY_OPEN) === "1";
  } catch {
    return false;
  }
}
