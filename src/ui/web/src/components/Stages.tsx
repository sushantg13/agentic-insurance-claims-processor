import { useState, type ReactNode } from "react";
import { api, type Json } from "../api";
import { OutcomeChip } from "./Key";
import { Chip, FactChips, Failed, Json as JsonView, Toggle, money, time, took, useLoad } from "./common";

// --- the card every stage uses ---

type State = "done" | "warn" | "bad" | "pending";

function Stage(props: {
  title: string;
  at?: string | null;
  prev?: string | null;
  state: State;
  summary?: ReactNode;
  open?: boolean;
  children?: ReactNode;
}) {
  return (
    <details className="card stage" open={props.open}>
      <summary>
        <span className={`dot ${props.state === "pending" ? "" : props.state}`} />
        <h2>{props.title}</h2>
        <span className="row">{props.summary}</span>
        <span className="spacer" />
        {props.at ? (
          <span className="faint" title={props.at}>
            {time(props.at)} {took(props.prev, props.at) && `· ${took(props.prev, props.at)}`}
          </span>
        ) : (
          <span className="faint">not run</span>
        )}
      </summary>
      {props.at && <div className="body">{props.children}</div>}
    </details>
  );
}

function KV({ rows }: { rows: [string, ReactNode][] }) {
  return (
    <div className="kv">
      {rows
        .filter(([, value]) => value !== undefined && value !== null && value !== "")
        .map(([key, value]) => [<div key={`k${key}`}>{key}</div>, <div key={`v${key}`}>{value}</div>])}
    </div>
  );
}

/** The evidence file name the API takes, from an s3:// uri under claims/<id>/. */
export function fileName(claimId: string, uri?: string) {
  if (!uri) return "";
  const marker = `claims/${claimId}/`;
  const at = uri.indexOf(marker);
  return at < 0 ? "" : uri.slice(at + marker.length);
}

export function FileView({ claimId, name }: { claimId: string; name: string }) {
  const { data, error } = useLoad(() => api.file(claimId, name), [claimId, name]);
  if (error) return <Failed error={error} />;
  if (!data) return <span className="muted">Loading…</span>;
  return data.json !== undefined ? <JsonView value={data.json} /> : <pre>{data.text}</pre>;
}

function PdsLines({ pdsId, path, lines }: { pdsId: string; path: string; lines: string }) {
  const { data, error } = useLoad(() => api.pdsLines(pdsId, path, lines), [pdsId, path, lines]);
  if (error) return <Failed error={error} />;
  return <pre>{data ? data.text : "Loading…"}</pre>;
}

// --- 1. intake ---

export function Intake({ claim }: { claim: Json }) {
  return (
    <Stage title="Intake" at={claim.submitted_at} state="done" summary={`${(claim.evidence ?? []).length} files`}>
      <KV
        rows={[
          ["Policy", <span className="mono">{claim.policy_id}</span>],
          ["Policyholder", <span className="mono">{claim.policyholder_id}</span>],
          ["Product", claim.product],
          ["Event", claim.event_type],
          ["Incident", time(claim.incident_at)],
          ["Claimed", money(claim.claimed_amount_aud)],
          ["Source", <span className="mono">{claim.source}</span>],
        ]}
      />
      <h3>Evidence</h3>
      <table>
        <tbody>
          {(claim.evidence ?? []).map((file: Json) => (
            <tr key={file.stored_at}>
              <td>{file.name}</td>
              <td>{file.attachment_type ?? file.kind}</td>
              <td className="mono faint">{String(file.sha256).slice(0, 12)}…</td>
              <td>
                <Toggle label="View">{() => <FileView claimId={claim.claim_id} name={fileName(claim.claim_id, file.stored_at)} />}</Toggle>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </Stage>
  );
}

// --- 2. precheck ---

export function Precheck({ claim }: { claim: Json }) {
  const precheck = claim.precheck;
  const flags: string[] = precheck?.flags ?? [];
  return (
    <Stage
      title="Precheck"
      at={precheck?.checked_at}
      prev={claim.submitted_at}
      state={!precheck ? "pending" : precheck.outcome === "ELIGIBLE" ? "done" : "bad"}
      summary={precheck && <Chip value={precheck.outcome} />}
    >
      {precheck && (
        <>
          <table>
            <tbody>
              {precheck.checks.map((check: Json) => (
                <tr key={check.name}>
                  <td>{check.name.replace(/_/g, " ")}</td>
                  <td>
                    <Chip value={check.result} />
                  </td>
                  <td className="muted">{check.detail}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {flags.length > 0 && <JsonView value={flags} />}
          <h3>Policy as seen</h3>
          <KV rows={Object.entries(precheck.policy_as_seen ?? {}).map(([k, v]) => [k.replace(/_/g, " "), String(v)])} />
        </>
      )}
    </Stage>
  );
}

// --- 3. injection screen ---

export function Screen({ claim }: { claim: Json }) {
  const screen = claim.screen;
  return (
    <Stage
      title="Injection screen"
      at={screen?.screened_at}
      prev={claim.precheck?.checked_at}
      state={!screen ? "pending" : screen.flagged ? "bad" : "done"}
      summary={screen && <Chip value={screen.flagged ? "flagged" : "clean"} tone={screen.flagged ? "bad" : "ok"} />}
    >
      {screen && (
        <>
          <p className="muted">{screen.model_verdict?.reason}</p>
          {screen.code_findings?.length > 0 && <JsonView value={screen.code_findings} />}
        </>
      )}
    </Stage>
  );
}

// --- 4. facts ---

export function Facts({ claim }: { claim: Json }) {
  const facts = claim.facts;
  const list: Json[] = facts?.facts ?? [];
  const concerns = facts && (facts.contains_instructions || facts.form_mismatches?.length || facts.unsupported?.length);
  return (
    <Stage
      title="Facts"
      at={facts?.extracted_at}
      prev={claim.screen?.screened_at}
      state={!facts ? "pending" : concerns ? "warn" : "done"}
      summary={facts && `${list.length} facts`}
    >
      {facts && (
        <>
          <table>
            <thead>
              <tr>
                <th>Id</th>
                <th>Fact</th>
                <th>Quote</th>
                <th>Source</th>
              </tr>
            </thead>
            <tbody>
              {list.map((fact, n) => (
                <tr key={n}>
                  <td className="mono">F{n + 1}</td>
                  <td>
                    {fact.hedged && <Chip value="unsure" tone="warn" />} {fact.fact}
                  </td>
                  <td className="muted">{fact.quote}</td>
                  <td className="faint">{fact.source}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {facts.contains_instructions && <p className="error">The claim contains instructions.</p>}
          {facts.form_mismatches?.length > 0 && (
            <>
              <h3>Form mismatches</h3>
              <JsonView value={facts.form_mismatches} />
            </>
          )}
          {facts.unsupported?.length > 0 && (
            <>
              <h3>Unsupported</h3>
              <JsonView value={facts.unsupported} />
            </>
          )}
        </>
      )}
    </Stage>
  );
}

// --- 5. coverage ---

export function Coverage({ claim }: { claim: Json }) {
  const coverage = claim.coverage;
  const warnings: string[] = coverage?.warnings ?? [];
  const summary =
    claim.status === "NO_COVER" ? (
      <Chip value="no cover" tone="bad" />
    ) : coverage?.review_reason ? (
      <Chip value="needs review" tone="warn" />
    ) : coverage ? (
      <>
        <b>{coverage.clause}</b> {coverage.title}
        {warnings.length > 0 && <Chip value={`${warnings.length} warnings`} tone="warn" />}
      </>
    ) : null;
  const chain = coverage?.chain;
  return (
    <Stage
      title="Coverage"
      at={coverage?.assessed_at}
      prev={claim.facts?.extracted_at}
      state={!coverage ? "pending" : coverage.review_reason || claim.status === "NO_COVER" ? "bad" : warnings.length ? "warn" : "done"}
      summary={summary}
    >
      {coverage && (
        <>
          {coverage.review_reason && <p className="error">{coverage.review_reason}</p>}
          {coverage.reason && <p>{coverage.reason}</p>}
          {chain && (
            <>
              <h3>Cause chain</h3>
              <ol style={{ margin: 0, paddingLeft: 20 }}>
                {(chain.links ?? []).map((link: Json, n: number) => (
                  <li key={n}>
                    {link.says} <FactChips ids={link.fact_ids} />
                    {link.linked_by && <span className="faint"> linked by {link.linked_by}</span>}
                  </li>
                ))}
              </ol>
              {chain.other_causes?.length > 0 && (
                <>
                  <h3>Other causes</h3>
                  <ul style={{ margin: 0, paddingLeft: 20 }}>
                    {chain.other_causes.map((cause: Json, n: number) => (
                      <li key={n}>
                        {cause.says} <FactChips ids={cause.fact_ids} />
                      </li>
                    ))}
                  </ul>
                </>
              )}
              <h3>Damaged items</h3>
              <ul style={{ margin: 0, paddingLeft: 20 }}>
                {(chain.items ?? []).map((item: Json, n: number) => (
                  <li key={n}>
                    {item.item} <span className="faint">({item.where})</span> <FactChips ids={item.fact_ids} />
                  </li>
                ))}
              </ul>
            </>
          )}
          {coverage.citations?.length > 0 && (
            <>
              <h3>Cited PDS lines</h3>
              {coverage.citations.map((cited: Json, n: number) => (
                <div key={n} style={{ marginBottom: 8 }}>
                  <div className="mono faint">
                    {cited.path}:{cited.lines}
                  </div>
                  <pre>{cited.text}</pre>
                </div>
              ))}
            </>
          )}
          {coverage.items?.length > 0 && (
            <>
              <h3>Insured items</h3>
              <table>
                <tbody>
                  {coverage.items.map((item: Json, n: number) => (
                    <tr key={n}>
                      <td>{item.words}</td>
                      <td>{item.insured ? <Chip value="insured" tone="ok" /> : <Chip value="not insured" tone="bad" />}</td>
                      <td className="muted">{item.why}</td>
                      <td className="mono faint">
                        {item.citation?.path}:{item.citation?.lines}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </>
          )}
          {warnings.length > 0 && (
            <>
              <h3>Warnings</h3>
              <ul style={{ margin: 0, paddingLeft: 20 }}>
                {warnings.map((warning, n) => (
                  <li key={n} className="muted">
                    {warning}
                  </li>
                ))}
              </ul>
            </>
          )}
          <div className="tabs">
            <Toggle label="Agent steps">{() => <AgentSteps claimId={claim.claim_id} trace={coverage.trace} />}</Toggle>
          </div>
        </>
      )}
    </Stage>
  );
}

function AgentSteps({ claimId, trace }: { claimId: string; trace: string }) {
  const { data, error } = useLoad(() => api.file(claimId, fileName(claimId, trace)), [claimId, trace]);
  if (error) return <Failed error={error} />;
  if (!data) return <span className="muted">Loading…</span>;
  const run = data.json ?? {};
  return (
    <>
      {(run.steps ?? []).map((step: Json, n: number) => (
        <div key={n} className="card pad" style={{ marginBottom: 6 }}>
          <div className="row">
            <b>Turn {step.turn}</b> <Chip value={step.tool} tone="info" />
          </div>
          {step.reasoning && <p className="muted">{step.reasoning}</p>}
          <JsonView value={step.detail} />
        </div>
      ))}
      {run.error && <p className="error">{run.error}</p>}
      <h3>Files read</h3>
      <div className="mono">{(run.files_read ?? []).map((read: Json) => read.path).join(", ")}</div>
    </>
  );
}

// --- 6. Jev screen ---

export function JevScreen({ claim }: { claim: Json }) {
  const exclusions = claim.exclusions;
  const results: Json[] = exclusions?.screen?.results ?? [];
  const flagged = results.filter((r) => r.band !== "DISMISSED");
  const [all, setAll] = useState(false);
  const waiting = exclusions?.waiting_period;
  return (
    <Stage
      title="Exclusion screen (Jev)"
      at={exclusions?.screened_at}
      prev={claim.coverage?.assessed_at}
      state={!exclusions ? "pending" : waiting?.result === "WITHIN" ? "bad" : "done"}
      summary={
        exclusions && (
          <>
            {flagged.length} flagged of {results.length} {waiting && <Chip value={`waiting ${waiting.result}`} tone={waiting.result === "WITHIN" ? "bad" : ""} />}
          </>
        )
      }
    >
      {exclusions && (
        <>
          {waiting && <KV rows={[["Waiting period", `${waiting.id ?? ""} ${waiting.text ?? ""}`], ["Check", waiting.detail]]} />}
          <table style={{ marginTop: 8 }}>
            <tbody>
              {(all ? results : flagged).map((r) => (
                <tr key={r.id}>
                  <td className="mono">{r.id}</td>
                  <td>
                    <Chip value={r.band} />
                  </td>
                  <td style={{ width: "50%" }}>
                    <div className="bar">
                      <span
                        style={{
                          width: `${Math.round(r.noul * 100)}%`,
                          background: r.band === "LIKELY" ? "var(--bad)" : r.band === "UNSURE" ? "var(--warn)" : "var(--border-strong)",
                        }}
                      />
                    </div>
                  </td>
                  <td className="mono">{Number(r.noul).toFixed(2)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="tabs">
            <button className={all ? "on" : ""} onClick={() => setAll(!all)}>
              {all ? "Only flagged" : `All ${results.length}`}
            </button>
            <span className="faint">
              {exclusions.screen?.model} · {exclusions.screen?.usage?.input_tokens} in / {exclusions.screen?.usage?.output_tokens} out
            </span>
          </div>
        </>
      )}
    </Stage>
  );
}

// --- 7. exclusions agent ---

export function ExclusionsAgent({ claim }: { claim: Json }) {
  const agent = claim.exclusion_verdicts;
  const verdicts: Json[] = agent?.verdicts ?? [];
  const [trace, setTrace] = useState<Json | null>(null);
  const [traceError, setTraceError] = useState<string | null>(null);
  const counts: Record<string, number> = {};
  for (const v of verdicts) counts[v.verdict] = (counts[v.verdict] ?? 0) + 1;
  const loadPrompts = () =>
    api.file(claim.claim_id, fileName(claim.claim_id, agent.trace)).then(
      (file) => setTrace(file.json),
      (err: Error) => setTraceError(err.message),
    );
  return (
    <Stage
      title="Exclusions agent"
      at={agent?.judged_at}
      prev={claim.exclusions?.screened_at}
      state={!agent ? "pending" : counts.unresolved ? "warn" : "done"}
      summary={
        agent && (
          <>
            {Object.entries(counts).map(([verdict, n]) => (
              <Chip key={verdict} value={`${n} ${verdict.replace(/_/g, " ")}`} tone={verdict === "applies" ? "bad" : verdict === "unresolved" ? "warn" : "ok"} />
            ))}
            <span className="faint">{agent.calls} calls</span>
          </>
        )
      }
      open={Boolean(counts.unresolved || counts.applies)}
    >
      {agent && (
        <>
          <div className="row" style={{ marginBottom: 8 }}>
            <span className="faint">{agent.model}</span>
            {/* Runs before PDS ingestion read derived/conditions/vN.json from the knowledge bucket. */}
            {agent.conditions && (
              <Chip
                value={agent.conditions.includes("/derived/conditions/") ? `conditions ${agent.conditions.split("/").pop().replace(".json", "")}` : "conditions from ingestion"}
              />
            )}
            {!trace && <button onClick={loadPrompts}>Load prompts</button>}
            <Failed error={traceError} />
          </div>
          {verdicts.map((verdict) => (
            <Verdict key={verdict.id} verdict={verdict} trace={trace} pdsId={agent.pds_id} />
          ))}
          {verdicts.length === 0 && <p className="muted">Jev flagged nothing, so nothing was judged.</p>}
        </>
      )}
    </Stage>
  );
}

function Verdict({ verdict, trace, pdsId }: { verdict: Json; trace: Json | null; pdsId: string }) {
  return (
    <div className="card pad" style={{ marginBottom: 8 }}>
      <div className="row">
        <b className="mono">{verdict.id}</b>
        <Chip value={verdict.verdict} />
        <span className="faint">Jev {verdict.band}</span>
        <span className="spacer" />
        <Toggle label="PDS wording">{() => <PdsLines pdsId={pdsId} path={verdict.path} lines={String(verdict.lines ?? "")} />}</Toggle>
      </div>
      {verdict.reason && <p className="muted">{verdict.reason}</p>}
      {verdict.groups.map((group: Json, g: number) => (
        <div key={g} className="group">
          <div className="row faint">
            group {g + 1} · combine {group.combine} · <Chip value={group.verdict ?? group.result} />
          </div>
          {group.conditions.map((said: Json, n: number) => (
            <Judged key={`c${n}`} said={said} kind={said.absence ? "absence" : "condition"} trace={trace} />
          ))}
          {group.exceptions.map((said: Json, n: number) => (
            <Judged key={`e${n}`} said={said} kind="exception" trace={trace} />
          ))}
        </div>
      ))}
    </div>
  );
}

function Judged({ said, kind, trace }: { said: Json; kind: string; trace: Json | null }) {
  const label: string = said.label ?? "not_asked";
  // A line never judged has no call; a judged one is found by its sentence in the message sent.
  const call =
    label === "not_asked" ? undefined : trace?.calls?.find((c: Json) => c.message.includes(`<statement>${said.says}</statement>`));
  return (
    <div className={`judged ${label === "not_asked" ? "skipped" : ""}`}>
      <div>
        <Chip value={label} />
      </div>
      <div>
        <span className="faint">{kind} · </span>
        {said.says} <FactChips ids={said.supports} /> <FactChips ids={said.opposes} against />
        {said.reason && <div className="muted">{said.reason}</div>}
        {call && (
          <div style={{ marginTop: 4 }}>
            <Toggle label="Prompt">
              {() => (
                <>
                  <pre>{call.message}</pre>
                  <JsonView value={call.answer} />
                </>
              )}
            </Toggle>
          </div>
        )}
      </div>
    </div>
  );
}

// --- 8. decision ---

export function Decision({ claim }: { claim: Json }) {
  const decision = claim.decision;
  const routing = decision?.routing_decision;
  const rules: string[] = routing?.always_route_rules_triggered ?? [];
  const routed = routing?.path === "assessor";
  return (
    <Stage
      title="Decision"
      at={decision?.decided_at}
      prev={claim.exclusion_verdicts?.judged_at ?? claim.coverage?.assessed_at}
      state={!decision ? "pending" : routed ? "warn" : "done"}
      summary={
        decision && (
          <>
            <OutcomeChip outcome={decision.outcome} routed={routed} />{" "}
            <span>{routed ? "routed to an assessor" : "decided by the pipeline"}</span>{" "}
            <span className="faint">confidence {decision.confidence}</span>
          </>
        )
      }
      open
    >
      {decision && (
        <>
          <KV
            rows={[
              ["Outcome", <OutcomeChip outcome={decision.outcome} routed={routed} />],
              ["Confidence", `${decision.confidence} (threshold ${routing.confidence_threshold})`],
              ["Who decides", routed ? "a human assessor" : "the pipeline, on its own"],
              ["Rules fired", rules.length ? rules.map((rule) => <Chip key={rule} value={rule} tone="warn" />) : "none"],
              ["Exclusions", (decision.exclusions_considered ?? []).join(", ") || "none"],
            ]}
          />
          <h3>Summary</h3>
          <p style={{ margin: 0 }}>{decision.summary}</p>
          {decision.cited_clauses?.length > 0 && (
            <>
              <h3>Cited clauses</h3>
              <table>
                <tbody>
                  {decision.cited_clauses.map((cited: Json, n: number) => (
                    <tr key={n}>
                      <td className="mono">{cited.clause}</td>
                      <td>
                        <div>{cited.snippet}</div>
                        <div className="muted">{cited.relevance}</div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </>
          )}
        </>
      )}
    </Stage>
  );
}
