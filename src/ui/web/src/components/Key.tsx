import type { ReactNode } from "react";
import { Chip } from "./common";

// Pipeline order. Each status names the stage that writes it.
const IN_PROGRESS: [string, string][] = [
  ["RECEIVED", "Intake stored the claim and its documents. Precheck is next."],
  ["PRECHECKED", "Precheck found the policy active and the claim eligible. The injection screen is next."],
  ["SCREENED", "No hidden instructions found in the claimant's text. Fact extraction is next."],
  ["EXTRACTED", "The facts are pulled from the claim and its documents. Coverage is next."],
  ["COVERED", "Coverage found the PDS clause that covers this loss. The exclusions screen is next."],
  ["EXCLUSIONS_SCREENED", "Jev scored every exclusion as likely, unsure or dismissed. The exclusions agent is next."],
  ["EXCLUSIONS_JUDGED", "The exclusions agent judged the likely and unsure exclusions. The decision is next."],
  ["NO_COVER", "Coverage found no clause that covers this loss. It goes to the decision as a rejection."],
  ["NEEDS_REVIEW", "Precheck or coverage couldn't give an answer. It goes to the decision, which routes it to a person."],
];

const FINAL: [string, string][] = [
  ["DECIDED", "Final. The pipeline was confident enough to decide on its own; no person needed."],
  ["ROUTED", "Final for the pipeline. Sent to a human assessor, who makes the call. Its outcome is only a recommendation."],
  ["FLAGGED", "Stopped. The screen or fact extraction found text addressed to an AI. A person looks; no AI stage reads it."],
  ["INELIGIBLE", "Stopped. Precheck found the policy doesn't allow this claim, for example it had lapsed."],
];

const OUTCOMES: [ReactNode, string][] = [
  [<Chip value="approved" />, "Decided by the pipeline: the loss is covered, no exclusion applies, the waiting period has passed."],
  [<Chip value="rejected" />, "Decided by the pipeline: no cover, an exclusion applies, or the claim is inside the waiting period."],
  [<OutcomeChip outcome="approved" routed />, "Routed: the pipeline thinks it should be approved, but an assessor decides."],
  [<OutcomeChip outcome="rejected" routed />, "Routed: the pipeline thinks it should be rejected, but an assessor decides."],
  [<OutcomeChip outcome="undetermined" routed />, "Routed: the pipeline couldn't reach a view at all. Always goes to an assessor."],
];

/** An outcome. On a routed claim it is a recommendation, styled like ROUTED. */
export function OutcomeChip({ outcome, routed }: { outcome?: string | null; routed: boolean }) {
  if (!outcome) return null;
  if (!routed) return <Chip value={outcome} />;
  return <Chip value={outcome === "undetermined" ? outcome : `recommends ${outcome}`} tone="warn" />;
}

export function Key({ onClose }: { onClose: () => void }) {
  return (
    <aside className="card pad key">
      <div className="row">
        <h2>Key</h2>
        <span className="spacer" />
        <button onClick={onClose} aria-label="Close the key">
          ✕
        </button>
      </div>

      <h3>Status: where the claim is</h3>
      <p className="faint key-note">In progress, in pipeline order:</p>
      <Entries rows={IN_PROGRESS.map(([status, meaning]) => [<Chip value={status} />, meaning])} />
      <p className="faint key-note">Where it ends:</p>
      <Entries rows={FINAL.map(([status, meaning]) => [<Chip value={status} />, meaning])} />
      <p className="faint key-note">
        <Chip value="stuck" tone="bad" /> not in a final status and nothing has changed for 15 minutes. Check the DLQs above and the
        claim's logs.
      </p>
      <p className="faint key-note">
        <Chip value="ASSESSING" /> an old status from before the decision stage existed. Nothing picks it up now; the claim needs
        resubmitting.
      </p>

      <h3>Outcome: what the answer is</h3>
      <Entries rows={OUTCOMES} />

      <h3>Confidence</h3>
      <p className="key-note">
        From 0 to 1. Below 0.95, or when a rule fires (over $50,000, or a storm, flood or earthquake), the claim is routed.
      </p>
    </aside>
  );
}

function Entries({ rows }: { rows: [ReactNode, string][] }) {
  return (
    <dl className="key-entries">
      {rows.map(([term, meaning], n) => (
        <div key={n}>
          <dt>{term}</dt>
          <dd>{meaning}</dd>
        </div>
      ))}
    </dl>
  );
}
