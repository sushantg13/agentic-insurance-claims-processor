import { useState } from "react";
import { api, type Health, type Overview, type Step, type SystemInfo } from "../../api";
import { Chip, Failed, useLoad } from "../common";
import { codeLink, dollars, lambdaLink, seconds, shortModel, tokens, useSystem } from "./format";

const VIEWS = [
  { id: "flow", label: "Flow", href: "#/map" },
  { id: "aws", label: "AWS diagram", href: "#/map/aws" },
  { id: "resources", label: "Resources", href: "#/map/resources" },
];

// How it fits together, through three lenses. The flow is where to start: click a step for the rest.
export function MapPage({ part }: { part?: string }) {
  const view = part === "aws" || part === "resources" ? part : "flow";
  const { data: system, error } = useSystem();
  return (
    <div className="page map">
      <div className="topbar">
        <h1>Map</h1>
        <div className="tabs inline">
          {VIEWS.map((v) => (
            <a key={v.id} href={v.href} className={`tab ${view === v.id ? "on" : ""}`}>
              {v.label}
            </a>
          ))}
        </div>
      </div>
      <Failed error={error} />
      {view === "flow" && system && <Flow system={system} selected={part} />}
      {view === "aws" && <Diagram />}
      {view === "resources" && <Resources />}
    </div>
  );
}

function Flow({ system, selected }: { system: SystemInfo; selected?: string }) {
  const { data: overview } = useLoad(api.overview, [], 30000);
  const { data: health } = useLoad(api.health, [], 15000);
  const step = system.steps.find((s) => s.id === selected);
  return (
    <div className={`flow-layout ${step ? "with-drawer" : ""}`}>
      <div>
        <div className="flow">
          <div className="flow-source faint">claim folder dropped in the inbox bucket</div>
          {system.steps.map((s, n) => (
            <div key={s.id} className="flow-item">
              {n > 0 && <Arrow step={s} health={health} />}
              <a href={step?.id === s.id ? "#/map" : `#/map/${s.id}`} className={`flow-step ${s.uses_model ? "model" : ""} ${step?.id === s.id ? "on" : ""}`}>
                <span className="faint mono">{n + 1}</span>
                <span className="flow-name">{s.name}</span>
                <span className="faint flow-stat">
                  {[overview?.steps[s.id]?.model && shortModel(overview.steps[s.id].model), seconds(overview?.steps[s.id]?.median_seconds)]
                    .filter(Boolean)
                    .join(" · ")}
                </span>
                {s.dlq && health?.dlqs[s.dlq] ? <Chip value={`${health.dlqs[s.dlq]} dead`} tone="bad" /> : null}
              </a>
            </div>
          ))}
          <div className="flow-sink faint">decided, or routed to an assessor (Assessor view)</div>
        </div>
        <div className="faint flow-note">
          <span className="swatch model" /> calls a model · times are medians since the step before, leaving out waits and
          re-runs · beside the claim path
          run <b>PDS ingestion</b> (pds_bundler, pds_conditions) and the <b>audit</b> writer, which records every decision and
          review.
        </div>
      </div>
      {step && <Drawer step={step} system={system} overview={overview} health={health} />}
    </div>
  );
}

function Arrow({ step, health }: { step: Step; health: Health | null }) {
  const pipe = step.pipe?.replace(/^.*-claims-to-/, "claims-to-");
  const state = pipe ? health?.pipes[pipe] : undefined;
  return (
    <div className="flow-arrow faint" title={step.pipe ? `${step.pipe} → ${step.queue}` : ""}>
      ↓ <span className="mono">{pipe ?? "S3 event"}</span>
      {state && state !== "RUNNING" && <Chip value={state.toLowerCase()} tone="bad" />}
    </div>
  );
}

// One step: what, where and how much, each with a link to the real thing.
function Drawer({ step, system, overview, health }: { step: Step; system: SystemInfo; overview: Overview | null; health: Health | null }) {
  const stats = overview?.steps[step.id];
  const dead = step.dlq ? health?.dlqs[step.dlq] : undefined;
  return (
    <aside className="card pad drawer">
      <div className="row">
        <h2>{step.name}</h2>
        <span className="spacer" />
        <a href="#/map" aria-label="Close">
          ✕
        </a>
      </div>
      <p className="muted">{step.does}</p>
      <dl className="drawer-facts">
        <dt>trigger</dt>
        <dd className="mono">{step.trigger ?? `pipe ${short(step.pipe, system)} → queue ${short(step.queue, system)}`}</dd>
        <dt>lambda</dt>
        <dd className="mono">
          <a href={lambdaLink(system.region, step.lambda)} target="_blank" rel="noopener">
            {step.lambda} ↗
          </a>
        </dd>
        <dt>code</dt>
        <dd className="mono">
          <a href={codeLink(system.repo_url, step.code)} target="_blank" rel="noopener">
            {step.code}/ ↗
          </a>
        </dd>
        {step.prompt && (
          <>
            <dt>prompt</dt>
            <dd className="mono">
              <a href={codeLink(system.repo_url, step.prompt, true)} target="_blank" rel="noopener">
                {step.prompt.replace(/^src\/lambdas\//, "")} ↗
              </a>
            </dd>
          </>
        )}
        {step.logs && (
          <>
            <dt>logs</dt>
            <dd className="mono">
              <a href={step.logs} target="_blank" rel="noopener">
                {step.log_group} ↗
              </a>
            </dd>
          </>
        )}
        {step.dlq && (
          <>
            <dt>dead letters</dt>
            <dd className={dead ? "bad-text" : ""}>{dead ?? "—"}</dd>
          </>
        )}
      </dl>
      <div className="drawer-numbers">
        <div>
          <div className="faint">typical time</div>
          <b>{seconds(stats?.median_seconds)}</b>
        </div>
        {step.uses_model && (
          <>
            <div>
              <div className="faint">tokens / claim</div>
              <b>{tokens(stats?.average_tokens)}</b>
            </div>
            <div>
              <div className="faint">cost / claim</div>
              <b>{dollars(stats?.average_cost)}</b>
            </div>
          </>
        )}
      </div>
      {step.uses_model && <div className="faint">model {stats?.model ?? "not recorded yet"}</div>}
    </aside>
  );
}

const short = (name: string | null, system: SystemInfo) => (name ?? "").replace(`${system.prefix}-`, "");

// The architecture diagram, loaded only when asked for (it is a few MB of icons).
function Diagram() {
  const [fit, setFit] = useState(true);
  return (
    <div className="card diagram">
      <div className="row pad">
        <span className="muted">Every AWS piece and how claims and PDSs move between them.</span>
        <span className="spacer" />
        <button onClick={() => setFit(!fit)}>{fit ? "Actual size" : "Fit to width"}</button>
        <a href="/architecture.svg" target="_blank" rel="noopener">
          Open ↗
        </a>
      </div>
      <div className="diagram-scroll">
        <img src="/architecture.svg" alt="Claurich architecture: claim processing and PDS ingestion on AWS" className={fit ? "fit" : ""} />
      </div>
    </div>
  );
}

function Resources() {
  const { data, error } = useLoad(api.resources, []);
  const [filter, setFilter] = useState("");
  const words = filter.toLowerCase().split(/\s+/).filter(Boolean);
  const rows = (data ?? []).filter((row) => words.every((word) => `${row.kind} ${row.name}`.toLowerCase().includes(word)));
  const kinds = [...new Set(rows.map((row) => row.kind))];
  return (
    <div className="card pad">
      <div className="row" style={{ marginBottom: 8 }}>
        <input value={filter} onChange={(event) => setFilter(event.target.value)} placeholder="Filter: lambda, dlq, claims…" />
        <span className="faint">
          {data ? `${rows.length} of ${data.length}` : "Listing what this deployment tagged…"} · found live by its Project and Env tags
        </span>
      </div>
      <Failed error={error} />
      <table className="resources">
        <tbody>
          {kinds.map((kind) => (
            <ResourceGroup key={kind} kind={kind} rows={rows.filter((row) => row.kind === kind)} />
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ResourceGroup({ kind, rows }: { kind: string; rows: { name: string; short: string; arn: string; console: string }[] }) {
  return (
    <>
      <tr>
        <th colSpan={3}>
          {kind} <span className="faint">{rows.length}</span>
        </th>
      </tr>
      {rows.map((row) => (
        <tr key={row.arn}>
          <td className="mono">{row.short}</td>
          <td className="mono faint arn" title={row.arn}>
            {row.arn}
          </td>
          <td>
            <a href={row.console} target="_blank" rel="noopener">
              console ↗
            </a>
          </td>
        </tr>
      ))}
    </>
  );
}
