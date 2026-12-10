import { useState } from "react";
import { api, type ClaimRow, type Rate } from "../../api";
import { Chip, Failed, ago, money, useLoad } from "../common";
import { PdsLibrary } from "../PdsLibrary";
import { UploadClaim, UploadPds } from "../Uploads";
import { EVENT, OUTCOME, RECOMMENDATION, RULES, percent, standing, tabOf, type Tab } from "./words";

const TABS: Tab[] = ["Awaiting review", "Finalised", "In progress", "Needs attention"];

// The assessor's home: the two business measures, the claims by what they need, and the PDS library.
export function AssessorHome() {
  const { data, error } = useLoad(api.claims, [], 10000);
  const [tab, setTab] = useState<Tab>("Awaiting review");
  const [dialog, setDialog] = useState<"" | "pds" | "claim">("");
  const rows = (data ?? []).filter((row) => tabOf(row) === tab);
  return (
    <div className="page assessor">
      <div className="topbar">
        <h1>Claims</h1>
        <span className="spacer" />
        <button className="primary" onClick={() => setDialog("claim")}>
          Upload claim
        </button>
        <button className="primary" onClick={() => setDialog("pds")}>
          Upload PDS
        </button>
      </div>
      <Measures />
      <div className="tabs">
        {TABS.map((name) => (
          <button key={name} className={tab === name ? "on" : ""} onClick={() => setTab(name)}>
            {name} {data ? `(${data.filter((row) => tabOf(row) === name).length})` : ""}
          </button>
        ))}
      </div>
      <Failed error={error} />
      <div className="card">
        <table className="claims">
          <thead>
            <tr>
              <th>Claim</th>
              <th>Policyholder</th>
              <th>Event</th>
              <th>Amount</th>
              <th>{tab === "Finalised" ? "Outcome" : "Recommendation"}</th>
              <th>Where it stands</th>
              <th>Updated</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <Row key={row.claim_id} row={row} />
            ))}
            {data && rows.length === 0 && (
              <tr>
                <td colSpan={7} className="muted">
                  {tab === "Awaiting review" ? "Nothing is waiting for review." : "No claims here."}
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
      <PdsLibrary />
      {dialog === "pds" && <UploadPds onClose={() => setDialog("")} />}
      {dialog === "claim" && <UploadClaim onClose={() => setDialog("")} />}
    </div>
  );
}

function Row({ row }: { row: ClaimRow }) {
  const where = standing(row);
  const finalOutcome = row.final_outcome ?? (row.status === "DECIDED" ? row.outcome : null);
  return (
    <tr className="link" onClick={() => (location.hash = `#/claims/${row.claim_id}`)}>
      <td className="mono">{row.claim_id}</td>
      <td className="mono">{row.policyholder_id}</td>
      <td>{EVENT[row.event_type ?? ""] ?? row.event_type}</td>
      <td>{money(row.amount)}</td>
      <td>
        {finalOutcome ? (
          <Chip value={OUTCOME[finalOutcome] ?? finalOutcome} tone={finalOutcome === "approved" ? "ok" : "bad"} />
        ) : row.outcome ? (
          <>
            {RECOMMENDATION[row.outcome] ?? row.outcome}
            {row.confidence != null && <span className="muted"> · {percent(row.confidence)} sure</span>}
          </>
        ) : (
          <span className="muted">not yet</span>
        )}
      </td>
      <td>
        <Chip value={where.text} tone={where.tone} />
        {row.status === "ROUTED" && (
          <div className="faint why">
            {row.rules.length ? row.rules.map((rule) => RULES[rule] ?? rule).join("; ") : "The agent is less than 95% sure"}
          </div>
        )}
      </td>
      <td className="muted">{ago(row.updated_at)}</td>
    </tr>
  );
}

// Auto-decision rate and agreement rate, with the counts behind them.
function Measures() {
  const { data, error } = useLoad(api.metrics, [], 30000);
  if (error) return <Failed error={error} />;
  if (!data) return null;
  return (
    <div className="measures">
      <Measure
        title="Auto-decision rate"
        rate={data.auto_decision}
        what="claims the agent decided without an assessor, of all finished claims"
      />
      <Measure title="Agreement rate" rate={data.agreement} what="reviews where the assessor agreed with the agent" />
      <div className="card pad measure">
        <div className="measure-title">Waiting for review</div>
        <div className="measure-value">{data.awaiting_review}</div>
        <div className="faint">
          {data.reviews.agree ?? 0} agreed · {data.reviews.override ?? 0} overridden so far
        </div>
      </div>
    </div>
  );
}

function Measure({ title, rate, what }: { title: string; rate: Rate; what: string }) {
  const met = rate.rate != null && rate.rate >= rate.target;
  return (
    <div className="card pad measure">
      <div className="measure-title">{title}</div>
      <div className="measure-value">
        {rate.rate == null ? "—" : percent(rate.rate)}{" "}
        <span className={`measure-target ${rate.rate == null ? "" : met ? "ok-text" : "warn-text"}`}>
          target {percent(rate.target)}
        </span>
      </div>
      <div className="faint">
        {rate.count} of {rate.of} {what}
      </div>
    </div>
  );
}
