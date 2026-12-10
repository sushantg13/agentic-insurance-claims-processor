import { useState } from "react";
import { api, openPdsPdf, type AuditRow, type Json } from "../api";
import { COVER, Chip, Failed, FactHoverProvider, Json as JsonView, money, time, useFactHover, useLoad } from "./common";
import { Waterfall } from "./dev/Waterfall";
import { OutcomeChip } from "./Key";
import { Coverage, Decision, ExclusionsAgent, Facts, FileView, Intake, JevScreen, Precheck, Screen } from "./Stages";

const FINAL = ["DECIDED", "ROUTED", "FINALISED", "FLAGGED", "INELIGIBLE"];

export function ClaimPage({ claimId }: { claimId: string }) {
  const [live, setLive] = useState(true);
  const { data: claim, error } = useLoad(() => api.claim(claimId), [claimId], live ? 5000 : 0);
  const { data: expected } = useLoad(() => api.expected(claimId), [claimId]);
  return (
    <FactHoverProvider cover={claim?.exclusion_verdicts?.cover}>
      <div className="page">
        <div className="topbar">
          <a href="#/claims">← Claims</a>
          <span className="spacer" />
          {claim?.pds_id && (
            <button onClick={() => openPdsPdf(claim.pds_id)} title="This claim's PDS, as a PDF in a new tab">
              PDS {claim.pds_id}
            </button>
          )}
          <button className={live ? "on" : ""} onClick={() => setLive(!live)}>
            {live ? "Live: refreshing every 5s" : "Live off"}
          </button>
        </div>
        <Failed error={error} />
        {claim && (
          <>
            <Header claim={claim} expected={expected} />
            <Waterfall claimId={claimId} live={live && !FINAL.includes(claim.status)} />
            <div className="layout">
              <div>
                <div id="step-intake"><Intake claim={claim} /></div>
                <div id="step-precheck"><Precheck claim={claim} /></div>
                <div id="step-screen"><Screen claim={claim} /></div>
                <div id="step-facts"><Facts claim={claim} /></div>
                <div id="step-coverage"><Coverage claim={claim} /></div>
                <div id="step-exclusions"><JevScreen claim={claim} /></div>
                <div id="step-judge"><ExclusionsAgent claim={claim} /></div>
                <div id="step-decide"><Decision claim={claim} /></div>
                <Tabs claim={claim} />
              </div>
              <FactsPanel claim={claim} />
            </div>
          </>
        )}
      </div>
    </FactHoverProvider>
  );
}

function Header({ claim, expected }: { claim: Json; expected: Json | null }) {
  const decision = claim.decision;
  const routed = claim.status === "ROUTED";
  return (
    <div className="card pad" style={{ marginBottom: 12 }}>
      <div className="row">
        <h1 className="mono">{claim.claim_id}</h1>
        <span className="muted">
          {claim.product} · {claim.event_type} · {money(claim.claimed_amount_aud)}
        </span>
        <Chip value={claim.status} />
        {!FINAL.includes(claim.status) && <span className="faint">in progress</span>}
        {decision && (
          <>
            <OutcomeChip outcome={decision.outcome} routed={routed} />
            <span className="muted">confidence {decision.confidence}</span>
          </>
        )}
        <span className="spacer" />
        {expected && <AnswerKey expected={expected} outcome={decision?.outcome} status={decision ? claim.status : undefined} />}
      </div>
    </div>
  );
}

/** The sample's answer key next to ours: outcome, and whether it should be routed to a person or decided. */
function AnswerKey({ expected, outcome, status }: { expected: Json; outcome?: string; status?: string }) {
  const wantStatus = expected.routing?.expected_route === "routed" ? "ROUTED" : "DECIDED";
  const outcomeOk = outcome === expected.outcome;
  const statusOk = status === wantStatus;
  return (
    <span className="row" title={expected.reason}>
      <span className="faint">answer key ({expected.sample})</span>
      <Chip value={`${expected.outcome} ${outcomeOk ? "✓" : "✗"}`} tone={outcome ? (outcomeOk ? "ok" : "bad") : ""} />
      <Chip value={`${wantStatus.toLowerCase()} ${statusOk ? "✓" : "✗"}`} tone={status ? (statusOk ? "ok" : "bad") : ""} />
    </span>
  );
}

function FactsPanel({ claim }: { claim: Json }) {
  const { lit, light, cover } = useFactHover();
  const facts: Json[] = claim.facts?.facts ?? [];
  return (
    <div className="card pad side">
      <h2 style={{ marginBottom: 6 }}>Facts</h2>
      {facts.length === 0 && <p className="muted">Not extracted yet.</p>}
      <div className="facts-list">
        {facts.map((fact, n) => {
          const id = `F${n + 1}`;
          return (
            <div key={id} className={lit === id ? "lit" : ""} onMouseEnter={() => light(id)} onMouseLeave={() => light(null)}>
              <span className="mono faint">{id}</span> {fact.hedged && <Chip value="unsure" tone="warn" />} {fact.fact}
            </div>
          );
        })}
      </div>
      {cover && (
        <>
          <div className="facts-divider">From the pipeline, not the claimant</div>
          <div className="facts-list">
            <div className={`cover ${lit === COVER ? "lit" : ""}`} onMouseEnter={() => light(COVER)} onMouseLeave={() => light(null)}>
              <span className="mono faint">{COVER}</span> {cover}
              <div className="faint" style={{ fontSize: 12 }}>
                Found by the coverage stage. The exclusions agent adds it to the facts when judging exceptions.
              </div>
            </div>
          </div>
        </>
      )}
    </div>
  );
}

function Tabs({ claim }: { claim: Json }) {
  const [tab, setTab] = useState<"logs" | "files" | "audit" | "raw" | null>(null);
  return (
    <>
      <div className="tabs">
        {(["logs", "files", "audit", "raw"] as const).map((name) => (
          <button key={name} className={tab === name ? "on" : ""} onClick={() => setTab(tab === name ? null : name)}>
            {{ logs: "Logs", files: "Files", audit: "Audit records", raw: "Raw JSON" }[name]}
          </button>
        ))}
      </div>
      {tab === "logs" && <Logs claimId={claim.claim_id} />}
      {tab === "files" && <Files claimId={claim.claim_id} />}
      {tab === "audit" && <AuditJson claimId={claim.claim_id} />}
      {tab === "raw" && <JsonView value={claim} />}
    </>
  );
}

// The audit trail as stored: each record in full, with its fingerprint and its locked copy.
function AuditJson({ claimId }: { claimId: string }) {
  const { data, error } = useLoad(() => api.audit(claimId), [claimId]);
  return (
    <div className="card pad">
      <Failed error={error} />
      {data && data.length === 0 && <span className="muted">No audit records yet: one is written when the claim is decided.</span>}
      {data?.map((row) => <AuditEntry key={row.event_key} row={row} />)}
    </div>
  );
}

// One audit record: a summary line, the versions and tool calls behind it, and the exact stored JSON.
function AuditEntry({ row }: { row: AuditRow }) {
  const record = row.record;
  const agent = record.agent_determination ?? {};
  const final = record.final_determination;
  const review = record.assessor_review;
  const versions = record.system_version ?? {};
  const letter = record.communication ?? {};
  const calls: Json[] = record.tool_calls ?? [];
  return (
    <div className="audit-entry">
      <div className="row">
        <Chip value={row.event} tone="info" />
        {final ? (
          <>
            <OutcomeChip outcome={final.outcome} routed={false} /> <span className="muted">by {final.decided_by}</span>
          </>
        ) : (
          <span className="muted">awaiting review</span>
        )}
        <span className="muted">
          agent: {agent.outcome} at {agent.confidence != null ? `${Math.round(agent.confidence * 100)}%` : "?"}
        </span>
        {review && (
          <span className="muted">
            {review.action} by {review.reviewer_id}
          </span>
        )}
        <span className="muted">letter: {String(letter.status ?? "").replace(/_/g, " ")}</span>
        <span className="spacer" />
        <span className="faint">{time(row.event_at)}</span>
      </div>
      {(review?.comment || review?.reason) && <div className="audit-note">“{review.reason ?? review.comment}”</div>}
      <div className="audit-versions faint mono">
        commit {versions.agent_orchestration ?? "?"} · {versions.prompts ?? "prompts ?"} · model {versions.model ?? "?"} · PDS{" "}
        {versions.pds_corpus_version ?? "?"}
      </div>
      {calls.length > 0 && (
        <table className="audit-calls">
          <thead>
            <tr>
              <th>Stage</th>
              <th>Tool</th>
              <th>Arguments</th>
              <th>Result digest</th>
            </tr>
          </thead>
          <tbody>
            {calls.map((call, n) => (
              <tr key={n}>
                <td>{call.stage}</td>
                <td className="mono nowrap">{call.tool}</td>
                <td className="mono">
                  {Object.entries(call.args ?? {})
                    .filter(([, value]) => value != null)
                    .map(([key, value]) => `${key}=${Array.isArray(value) ? value.join(", ") : String(value)}`)
                    .join("  ")}
                </td>
                <td className="mono faint">{call.result_digest}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <details className="audit-raw">
        <summary>
          Stored record <span className="faint mono" title="SHA-256 of the locked JSON copy">sha256 {row.record_sha256.slice(0, 16)}…</span>
        </summary>
        <div className="faint mono">{row.evidence_key}</div>
        <JsonView value={record} />
      </details>
    </div>
  );
}

function Logs({ claimId }: { claimId: string }) {
  const { data, error, reload } = useLoad(() => api.logs(claimId), [claimId]);
  return (
    <div className="card pad">
      <div className="row" style={{ marginBottom: 6 }}>
        <span className="muted">Every log line that names this claim, from every stage.</span>
        <button onClick={reload}>Refresh</button>
      </div>
      <Failed error={error} />
      {!data && !error && <span className="muted">Searching the logs…</span>}
      {data && (
        <table>
          <tbody>
            {data.map((line, n) => (
              <tr key={n}>
                <td className="faint" style={{ whiteSpace: "nowrap" }}>
                  {time(new Date(line.at).toISOString())}
                </td>
                <td>
                  <Chip value={line.stage} />
                </td>
                <td className="mono">{pretty(line.message)}</td>
              </tr>
            ))}
            {data.length === 0 && (
              <tr>
                <td className="muted">No log lines name this claim.</td>
              </tr>
            )}
          </tbody>
        </table>
      )}
    </div>
  );
}

function pretty(message: string) {
  try {
    const { event, claim_id: _claimId, ...rest } = JSON.parse(message);
    return `${event ?? ""} ${Object.keys(rest).length ? JSON.stringify(rest) : ""}`;
  } catch {
    return message;
  }
}

function Files({ claimId }: { claimId: string }) {
  const { data, error } = useLoad(() => api.files(claimId), [claimId]);
  const [open, setOpen] = useState<string | null>(null);
  return (
    <div className="card pad">
      <Failed error={error} />
      <table>
        <tbody>
          {(data ?? []).map((file) => (
            <tr key={file.name}>
              <td>
                <Chip value={file.kind} tone={file.kind === "trace" ? "info" : ""} />
              </td>
              <td className="mono">
                <a href="#" onClick={(event) => (event.preventDefault(), setOpen(open === file.name ? null : file.name))}>
                  {file.name}
                </a>
                {open === file.name && (
                  <div style={{ marginTop: 6 }}>
                    <FileView claimId={claimId} name={file.name} />
                  </div>
                )}
              </td>
              <td className="faint">{(file.size / 1024).toFixed(1)} KB</td>
              <td className="faint">{time(file.modified)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
