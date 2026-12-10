import { useState, type ReactNode } from "react";
import { api, openPdsPdf, type AuditRow, type Json } from "../../api";
import { Chip, Failed, money, useLoad } from "../common";
import {
  EVENT,
  OUTCOME,
  RECOMMENDATION,
  RULES,
  STEP_OF,
  day,
  percent,
  plainText,
  standing,
  when,
} from "./words";

const FINAL = ["DECIDED", "ROUTED", "FINALISED", "FLAGGED", "INELIGIBLE"];
const STUCK_MS = 15 * 60 * 1000;

const CHECKS: Record<string, string> = {
  evidence_intact: "The documents are exactly as received",
  claim_well_formed: "The claim form is complete",
  policy_found: "The policy exists",
  policy_belongs_to_claimant: "The policy belongs to the claimant",
  policy_record_valid: "The policy record is valid",
  pds_applies: "The right PDS applies",
  incident_in_term: "The incident is within the policy's term",
  event_fits_product: "The event type fits the product",
  waiting_period: "The waiting period has passed",
};

// One claim, for an assessor: what came in, what the agent did at each step, its recommendation
// and why, and the review. No JSON and no internal ids, apart from clause numbers.
export function AssessorClaim({ claimId }: { claimId: string }) {
  const { data: claim, error, reload } = useLoad(() => api.claim(claimId), [claimId], 10000);
  const audit = useLoad(() => api.audit(claimId), [claimId], 15000);
  if (error) return <div className="page"><Failed error={error} /></div>;
  if (!claim) return <div className="page muted">Loading…</div>;

  const stuck = !FINAL.includes(claim.status) && Date.now() - new Date(claim.updated_at).getTime() > STUCK_MS;
  const where = standing({ status: claim.status, stuck, review_action: claim.review?.action });
  const policy = claim.precheck?.policy_as_seen ?? {};
  return (
    <div className="page assessor">
      <div className="topbar">
        <a href="#/">← Claims</a>
        <span className="spacer" />
        {claim.pds_id && (
          <button onClick={() => openPdsPdf(claim.pds_id)} title="The PDS this policy is bound to, as a PDF">
            Open PDS ({claim.pds_id})
          </button>
        )}
      </div>

      <div className="card pad claim-head">
        <div className="row">
          <h1>{claim.claim_id}</h1>
          <Chip value={where.text} tone={where.tone} />
        </div>
        <div className="head-grid">
          <Field label="Policyholder">
            {policy.holder_name ?? "—"} <span className="faint mono">{claim.policyholder_id}</span>
          </Field>
          <Field label="Policy">
            <span className="mono">{claim.policy_id}</span> · {claim.product === "motor" ? "Motor" : "Home"}
          </Field>
          <Field label="Event">{EVENT[claim.event_type] ?? claim.event_type}</Field>
          <Field label="Incident">{day(claim.incident_at)}</Field>
          <Field label="Claimed">{money(claim.claimed_amount_aud)}</Field>
          <Field label="Lodged">{when(claim.submitted_at)}</Field>
        </div>
        {stuck && (
          <div className="error">
            This claim has been at step {STEP_OF[claim.status] ?? 1} of 8 for a while. The step is retried automatically; if it
            keeps failing, it waits in a failure queue for a developer. Nothing is lost, and it resumes from this step.
          </div>
        )}
      </div>

      <div className="assessor-layout">
        <div>
          {claim.decision && <Recommendation claim={claim} />}
          <Steps claim={claim} />
          {claim.decision?.cited_clauses?.length > 0 && <Citations claim={claim} />}
          <Documents claim={claim} />
        </div>
        <div className="assessor-side">
          {claim.status === "ROUTED" && <ReviewPanel claim={claim} onDone={() => { reload(); audit.reload(); }} />}
          {claim.review && <ReviewDone claim={claim} />}
          <Letter claim={claim} />
          <AuditTrail rows={audit.data} error={audit.error} />
        </div>
      </div>
    </div>
  );
}

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <div className="field-label">{label}</div>
      <div>{children}</div>
    </div>
  );
}

// --- the recommendation ---

function Recommendation({ claim }: { claim: Json }) {
  const decision = claim.decision;
  const rules: string[] = decision.routing_decision?.always_route_rules_triggered ?? [];
  const routed = decision.routing_decision?.path === "assessor";
  const tone = decision.outcome === "approved" ? "ok" : decision.outcome === "rejected" ? "bad" : "warn";
  return (
    <div className={`card pad recommendation ${tone}`}>
      <div className="row">
        <span className="field-label">The agent recommends</span>
        <span className="spacer" />
        <span className="muted">{when(decision.decided_at)}</span>
      </div>
      <div className="big-outcome">
        {RECOMMENDATION[decision.outcome] ?? decision.outcome}
        <span className="confidence">{percent(decision.confidence)} confident</span>
      </div>
      <KeyPoints claim={claim} />
      {routed ? (
        <div className="why-routed">
          <b>Why it came to an assessor:</b>
          <ul>
            {rules.map((rule) => (
              <li key={rule}>{RULES[rule] ?? rule}</li>
            ))}
            {decision.confidence < 0.95 && <li>The agent is {percent(decision.confidence)} confident; below 95% always goes to a person.</li>}
          </ul>
        </div>
      ) : (
        <div className="muted">At least 95% confident with no always-review rule, so the agent decided it.</div>
      )}
    </div>
  );
}

// The recommendation's reasons as short points, from the recorded findings. The full wording of each
// finding is in the steps below.
function KeyPoints({ claim }: { claim: Json }) {
  const coverage = claim.coverage ?? {};
  const verdicts: Json[] = claim.exclusion_verdicts?.verdicts ?? [];
  const applies = verdicts.filter((v) => v.verdict === "applies").map((v) => v.id);
  const open = verdicts.filter((v) => v.verdict === "unresolved").map((v) => v.id);
  const cleared = verdicts.filter((v) => v.verdict === "does_not_apply").length;
  const waiting = claim.exclusions?.waiting_period?.result;
  const points: ReactNode[] = [];
  if (claim.status === "NO_COVER" || (claim.decision.outcome === "rejected" && !coverage.clause)) points.push("No cover in the PDS fits this claim.");
  else if (coverage.clause) points.push(<>Covered under <b>{coverage.clause} {coverage.title}</b>.</>);
  if (claim.decision.outcome === "undetermined") points.push("The agent couldn't find an answer in the PDS.");
  if (waiting === "WITHIN") points.push("The incident happened inside the waiting period.");
  if (waiting === "UNKNOWN") points.push("The waiting period couldn't be checked.");
  if (applies.length) points.push(<>Exclusion{applies.length > 1 ? "s" : ""} <b>{applies.join(", ")}</b> appl{applies.length > 1 ? "y" : "ies"}.</>);
  if (open.length)
    points.push(<>Exclusion{open.length > 1 ? "s" : ""} <b>{open.join(", ")}</b> {open.length > 1 ? "are" : "is"} unclear: the evidence points both ways, so a person should decide.</>);
  if (cleared) points.push(`${cleared} other exclusion${cleared > 1 ? "s were" : " was"} checked and ${cleared > 1 ? "don't" : "doesn't"} apply.`);
  return (
    <ul className="key-points">
      {points.map((point, n) => (
        <li key={n}>{point}</li>
      ))}
    </ul>
  );
}

// --- the steps, in plain words ---

function Steps({ claim }: { claim: Json }) {
  const facts: Json[] = claim.facts?.facts ?? [];
  const verdicts: Json[] = claim.exclusion_verdicts?.verdicts ?? [];
  const screened = claim.exclusions?.screen?.results?.length ?? 0;
  // Only failures are worth a sentence; a check deferred to a later step (the waiting period) is not one.
  const failedChecks: Json[] = (claim.precheck?.checks ?? []).filter((check: Json) => check.result === "FAIL");
  const waiting = claim.exclusions?.waiting_period;
  return (
    <div className="card pad">
      <h2>What the agent did</h2>
      <ol className="steps">
        <Step done label="Claim received">
          {claim.evidence?.length ?? 0} documents stored exactly as received, each fingerprinted.
        </Step>
        <Step done={!!claim.precheck} bad={claim.status === "INELIGIBLE"} label="Policy checked">
          {claim.precheck &&
            (failedChecks.length === 0
              ? "The policy is the claimant's, was active on the incident date, and covers this kind of event."
              : failedChecks.map((check) => `${CHECKS[check.name] ?? check.name}: ${check.result.toLowerCase()} (${check.detail})`).join(". "))}
          {(claim.precheck?.flags ?? []).map((flag: Json) => (
            <div key={flag.code} className="faint">
              Noted: {flag.detail}
            </div>
          ))}
        </Step>
        <Step done={!!claim.screen} bad={claim.screen?.flagged} label="Claim text checked for manipulation">
          {claim.screen &&
            (claim.screen.flagged
              ? "The claim text tries to instruct the AI, so no AI step reads it. A person must look at it."
              : "Nothing in the claim text tries to instruct the AI.")}
        </Step>
        <Step done={!!claim.facts} label="Facts taken from the claim">
          {claim.facts && (
            <Expand summary={`${facts.length} facts, each backed by a quote from the claim or its documents.`}>
              <ul className="fact-list">
                {facts.map((fact, n) => (
                  <li key={n}>
                    {fact.fact} <span className="faint">“{fact.quote}”</span>
                  </li>
                ))}
              </ul>
            </Expand>
          )}
        </Step>
        <Step done={!!claim.coverage} bad={claim.status === "NO_COVER"} label="Cover looked up in the PDS">
          {claim.coverage?.clause ? (
            <>
              <b>
                {claim.coverage.clause} {claim.coverage.title}
              </b>
              : {plainText(claim.coverage.reason)}
              {claim.coverage.citations?.[0] && <Quote text={claim.coverage.citations[0].text} />}
            </>
          ) : (
            claim.coverage && plainText(claim.coverage.reason ?? claim.coverage.review_reason)
          )}
        </Step>
        <Step done={!!claim.exclusions} label="Exclusions screened">
          {claim.exclusions && (
            <>
              {screened} exclusions screened; {verdicts.length} looked at closely.
              {waiting && (
                <div>
                  Waiting period {waiting.result === "PASS" ? "has passed" : waiting.result === "WITHIN" ? "has NOT passed" : "couldn't be checked"}
                  {waiting.detail ? ` (${waiting.detail})` : ""}.
                </div>
              )}
            </>
          )}
        </Step>
        <Step done={!!claim.exclusion_verdicts} label="Exclusions judged">
          {claim.exclusion_verdicts && <Verdicts verdicts={verdicts} />}
        </Step>
        <Step done={!!claim.decision} label="Recommendation made">
          {claim.decision && `${RECOMMENDATION[claim.decision.outcome] ?? claim.decision.outcome}, ${percent(claim.decision.confidence)} confident.`}
        </Step>
      </ol>
    </div>
  );
}

function Step({ done, bad, label, children }: { done: boolean; bad?: boolean; label: string; children?: ReactNode }) {
  return (
    <li className={`step ${bad ? "bad" : done ? "done" : "todo"}`}>
      <div className="step-label">{label}</div>
      {done ? <div className="step-body">{children}</div> : <div className="faint">Not reached yet.</div>}
    </li>
  );
}

const VERDICT: Record<string, { text: string; tone: string }> = {
  applies: { text: "Applies", tone: "bad" },
  unresolved: { text: "Needs a person", tone: "warn" },
  does_not_apply: { text: "Doesn't apply", tone: "ok" },
};

function Verdicts({ verdicts }: { verdicts: Json[] }) {
  if (!verdicts.length) return <>No exclusion looked likely enough to judge.</>;
  const order = ["applies", "unresolved", "does_not_apply"];
  const sorted = [...verdicts].sort((a, b) => order.indexOf(a.verdict) - order.indexOf(b.verdict));
  return (
    <div className="verdicts">
      {sorted.map((verdict) => {
        const words = VERDICT[verdict.verdict] ?? { text: verdict.verdict, tone: "" };
        return (
          <details key={verdict.id} className="verdict" open={verdict.verdict !== "does_not_apply"}>
            <summary>
              <Chip value={words.text} tone={words.tone} /> <b>{verdict.id}</b>{" "}
              <span className="muted">{plainText(verdict.wording).slice(0, 140)}…</span>
            </summary>
            <Quote text={verdict.wording} />
            <Findings verdict={verdict} />
          </details>
        );
      })}
    </div>
  );
}

const LABEL: Record<string, string> = { met: "true", not_met: "not true", disputed: "disputed", unknown: "not known" };

// What the agent found for each part of the exclusion, without fact ids.
function Findings({ verdict }: { verdict: Json }) {
  const lines: Json[] = (verdict.groups ?? []).flatMap((group: Json) => [...group.conditions, ...group.exceptions]);
  if (!lines.length) return <p className="muted">{plainText(verdict.reason)}</p>;
  return (
    <ul className="findings">
      {lines.map((line, n) => (
        <li key={n}>
          {plainText(line.says)} — <b className={`label-${line.label}`}>{LABEL[line.label] ?? line.label}</b>.{" "}
          <span className="muted">{plainText(line.reason)}</span>
        </li>
      ))}
    </ul>
  );
}

function Quote({ text }: { text: string }) {
  return <blockquote className="pds-quote">{plainText(text)}</blockquote>;
}

function Expand({ summary, children }: { summary: string; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      {summary}{" "}
      <button className="link" onClick={() => setOpen(!open)}>
        {open ? "Hide" : "Show"}
      </button>
      {open && children}
    </>
  );
}

function Citations({ claim }: { claim: Json }) {
  return (
    <div className="card pad">
      <h2>PDS clauses relied on</h2>
      {claim.decision.cited_clauses.map((cited: Json, n: number) => (
        <div key={n} className="citation">
          <div>
            <b>{cited.clause}</b> <span className="muted">{cited.relevance && plainText(cited.relevance)}</span>
          </div>
          <blockquote className="pds-quote">{cited.snippet}</blockquote>
        </div>
      ))}
    </div>
  );
}

function Documents({ claim }: { claim: Json }) {
  return (
    <div className="card pad">
      <h2>Documents received</h2>
      <ul className="documents">
        {(claim.evidence ?? []).map((doc: Json) => (
          <li key={doc.name}>
            ✓ {doc.name.split("/").pop()}{" "}
            <span className="faint">
              {doc.kind === "claim" ? "claim form" : doc.attachment_type ?? "attachment"} · fingerprint {doc.sha256.slice(0, 10)}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

// --- the review ---

function ReviewPanel({ claim, onDone }: { claim: Json; onDone: () => void }) {
  const [mode, setMode] = useState<"agree" | "override" | "">("");
  const [comment, setComment] = useState("");
  const [outcome, setOutcome] = useState("");
  const [reason, setReason] = useState("");
  const [letter, setLetter] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const send = async () => {
    setBusy(true);
    setError("");
    try {
      const decided_at = claim.decision.decided_at;
      await api.review(
        claim.claim_id,
        mode === "agree" ? { action: "agree", decided_at, comment } : { action: "override", decided_at, outcome, reason, letter },
      );
      onDone();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const recommendation = RECOMMENDATION[claim.decision.outcome] ?? claim.decision.outcome;
  return (
    <div className="card pad review">
      <h2>Your review</h2>
      <div className="row review-actions">
        <button className={mode === "agree" ? "on" : ""} onClick={() => setMode("agree")}>
          Agree
        </button>
        <button className={mode === "override" ? "on" : ""} onClick={() => setMode("override")}>
          Override
        </button>
        <button disabled title="Sending the claim back to the agent with your instructions is coming soon">
          Challenge (coming soon)
        </button>
      </div>
      {mode === "agree" && (
        <div className="form">
          <p className="muted">
            The agent's recommendation stands: the claim is finalised as <b>{OUTCOME[claim.decision.outcome] ?? recommendation}</b>.
            {claim.decision.outcome === "rejected" && " Agreeing with a rejection keeps the claim rejected."}
          </p>
          <label htmlFor="comment">Comment (optional)</label>
          <textarea id="comment" rows={3} value={comment} onChange={(e) => setComment(e.target.value)} />
          <button className="primary" disabled={busy} onClick={send}>
            {busy ? "Saving…" : `Agree: ${OUTCOME[claim.decision.outcome] ?? recommendation}`}
          </button>
        </div>
      )}
      {mode === "override" && (
        <div className="form">
          <p className="muted">You decide this claim instead of the agent. The agent won't run on it again.</p>
          <label>Your decision</label>
          <div className="row">
            {["approved", "rejected"].map((value) => (
              <button key={value} className={outcome === value ? "on" : ""} onClick={() => setOutcome(value)}>
                {OUTCOME[value]}
              </button>
            ))}
          </div>
          <label htmlFor="reason">Reason for overriding (required)</label>
          <textarea id="reason" rows={3} value={reason} onChange={(e) => setReason(e.target.value)} />
          <label htmlFor="letter">Letter to the policyholder (required)</label>
          <textarea id="letter" rows={6} value={letter} onChange={(e) => setLetter(e.target.value)} />
          <button className="primary" disabled={busy || !outcome || !reason.trim() || !letter.trim()} onClick={send}>
            {busy ? "Saving…" : "Override and finalise"}
          </button>
        </div>
      )}
      {error && <div className="error">{error}</div>}
    </div>
  );
}

function ReviewDone({ claim }: { claim: Json }) {
  const review = claim.review;
  const final = claim.final_determination ?? {};
  return (
    <div className="card pad review">
      <h2>Review</h2>
      <p>
        <b>{review.action === "agree" ? "Agreed" : "Overridden"}</b> by {review.reviewer_id} on {when(review.reviewed_at)}.
        Final outcome: <b>{OUTCOME[final.outcome] ?? final.outcome}</b>
        {review.action === "override" && review.agent_outcome && (
          <span className="muted"> (the agent recommended {RECOMMENDATION[review.agent_outcome] ?? review.agent_outcome})</span>
        )}
        .
      </p>
      {review.comment && <p className="muted">“{review.comment}”</p>}
      {review.reason && (
        <p>
          <span className="field-label">Reason</span>
          <br />
          {review.reason}
        </p>
      )}
    </div>
  );
}

// The letter is drafted and sent in a later phase; until then this says where it stands.
function Letter({ claim }: { claim: Json }) {
  let state = "Written once the claim is decided.";
  if (claim.status === "ROUTED") state = "Held until you review the claim.";
  if (claim.status === "DECIDED" || claim.status === "FINALISED") state = "Ready to send.";
  const content = claim.communication?.content;
  return (
    <div className="card pad">
      <h2>Letter to the policyholder</h2>
      <p className="muted">{state} Letter drafting and sending aren't connected yet.</p>
      {content && <blockquote className="letter">{content}</blockquote>}
      <button disabled>Preview letter (coming soon)</button>
    </div>
  );
}

// --- the audit trail, readable ---

const EVENT_WORDS: Record<string, string> = {
  decided: "Decided by the agent",
  routed: "Sent to an assessor for review",
  reviewed: "Reviewed by an assessor",
};

function AuditTrail({ rows, error }: { rows: AuditRow[] | null; error: string | null }) {
  return (
    <div className="card pad">
      <h2>Audit record</h2>
      <Failed error={error} />
      {rows && rows.length === 0 && <p className="muted">Recorded once the claim is decided.</p>}
      <ol className="audit">
        {rows?.map((row) => {
          const record = row.record;
          const review = record.assessor_review;
          return (
            <li key={row.event_key}>
              <div>
                <b>{EVENT_WORDS[row.event] ?? row.event}</b> <span className="muted">{when(row.event_at)}</span>
              </div>
              <div className="muted">
                {row.event === "reviewed" && review
                  ? `${review.action === "agree" ? "Agreed" : "Overridden"} by ${review.reviewer_id}: ${OUTCOME[record.final_determination?.outcome] ?? ""}`
                  : `${RECOMMENDATION[record.agent_determination.outcome] ?? ""}, ${percent(record.agent_determination.confidence)} confident`}
              </div>
              <div className="faint">
                Locked copy kept · fingerprint {row.record_sha256.slice(0, 10)} · system {String(record.system_version?.agent_orchestration ?? "").slice(0, 7)}
              </div>
            </li>
          );
        })}
      </ol>
    </div>
  );
}
