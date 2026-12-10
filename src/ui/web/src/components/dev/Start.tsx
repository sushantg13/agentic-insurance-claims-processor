import { Fragment } from "react";
import { api } from "../../api";
import { Failed, useLoad } from "../common";
import { dollars, seconds, tokens, useSystem } from "./format";

// What this is, in thirty seconds: one sentence, the steps, four live numbers and three ways in.
export function Start() {
  const { data: system, error } = useSystem();
  const { data: overview } = useLoad(api.overview, [], 30000);
  const { data: health } = useLoad(api.health, [], 15000);
  const { data: claims } = useLoad(api.claims, []);
  const deadLetters = health ? Object.values(health.dlqs).reduce((sum, count) => sum + count, 0) : null;
  const latest = claims?.find((claim) => claim.decided_at);

  return (
    <div className="page start">
      <h1>Claurich claims pipeline</h1>
      <p className="muted lead">
        A claim lands in S3, eight steps judge it against the policy's PDS, and an assessor reviews the ones the agent
        shouldn't decide alone. Each step is a Lambda behind a queue, chained by the claims table's stream.
      </p>
      <Failed error={error} />

      <div className="strip">
        {system?.steps.map((step, n) => (
          <Fragment key={step.id}>
            {n > 0 && <span className="faint">→</span>}
            <a href={`#/map/${step.id}`} className={`strip-step ${step.uses_model ? "model" : ""}`} title={step.does}>
              <span className="faint mono">{n + 1}</span> {step.name}
            </a>
          </Fragment>
        ))}
      </div>
      <div className="faint legend">
        <span className="swatch model" /> calls a model
      </div>

      <div className="tiles">
        <Tile label="Claims" value={overview ? String(overview.claims) : "—"} note={overview && `${overview.decided} reached a decision`} />
        <Tile label="Typical run" value={seconds(overview?.median_seconds)} note="each step's median time, added up" />
        <Tile
          label="Cost per claim"
          value={dollars(overview?.average_cost)}
          note={overview?.costed_claims ? `average of ${overview.costed_claims} claims · ${tokens(overview.tokens)} tokens` : "not recorded yet: new claims will show it"}
        />
        <Tile
          label="Dead letters"
          value={deadLetters == null ? "—" : String(deadLetters)}
          note={deadLetters ? "messages that failed every retry" : "nothing has failed every retry"}
          tone={deadLetters ? "bad" : "ok"}
        />
      </div>

      <h2 className="ways-title">Start here</h2>
      <div className="ways">
        <a className="card pad way" href={latest ? `#/claims/${latest.claim_id}` : "#/claims"}>
          <b>Follow a claim</b>
          <span className="muted">
            {latest ? `${latest.claim_id}, step by step, with what each step took and cost.` : "Pick a claim and see every step."}
          </span>
        </a>
        <a className="card pad way" href="#/map">
          <b>See the map</b>
          <span className="muted">The steps, the AWS pieces behind each, and everything deployed.</span>
        </a>
        <a className="card pad way" href="#/docs/README/see-a-claims-journey">
          <b>Run it locally</b>
          <span className="muted">This portal on your machine against the dev stack, with scripts/ui.sh.</span>
        </a>
      </div>
    </div>
  );
}

function Tile({ label, value, note, tone }: { label: string; value: string; note?: string | null; tone?: string }) {
  return (
    <div className="card pad tile">
      <div className="faint">{label}</div>
      <div className={`tile-value ${tone ? `${tone}-text` : ""}`}>{value}</div>
      {note && <div className="faint tile-note">{note}</div>}
    </div>
  );
}
