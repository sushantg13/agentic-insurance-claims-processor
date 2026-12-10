import { api } from "../../api";
import { useLoad } from "../common";
import { dollars, seconds, shortModel, tokens, totalTokens, useSystem } from "./format";

// One claim as a trace: a bar per step, placed where it ran, with what it took. Click a bar to jump to its card.
export function Waterfall({ claimId, live }: { claimId: string; live: boolean }) {
  const { data } = useLoad(() => api.trace(claimId), [claimId], live ? 5000 : 0);
  const { data: system } = useSystem();
  if (!data || !system) return null;

  // Bars are laid end to end by run time; a wait or re-run (see system.py) is a break, not a bar.
  const ran = data.steps.map((step) => (step.finished_at && !step.waited ? step.seconds ?? 0 : 0));
  const ends = ran.map((_, n) => ran.slice(0, n + 1).reduce((sum, value) => sum + value, 0));
  const total = Math.max(ends[ends.length - 1], 1);
  const waits = data.steps.filter((step) => step.waited).length;
  const recorded = data.steps.some((step) => step.usage && step.usage.calls != null);

  return (
    <div className="card pad waterfall">
      <div className="row">
        <h2>Trace</h2>
        <span className="muted">
          {seconds(total)} running{waits ? `, plus ${waits} wait${waits > 1 ? "s" : ""} or re-run${waits > 1 ? "s" : ""}` : ""} · {data.cost == null ? "cost not recorded" : `${dollars(data.cost)} in model calls`}
        </span>
        {!recorded && <span className="faint">(this claim ran before token counts were kept)</span>}
      </div>
      <div className="waterfall-rows">
        {data.steps.map((step, n) => {
          const name = system.steps.find((s) => s.id === step.id)?.name ?? step.id;
          const width = (ran[n] / total) * 100;
          const left = (ends[n] / total) * 100 - width;
          const used = totalTokens(step.usage);
          return (
            <button key={step.id} className="waterfall-row" onClick={() => document.getElementById(`step-${step.id}`)?.scrollIntoView({ behavior: "smooth" })} disabled={!step.finished_at}>
              <span className="waterfall-name">{name}</span>
              <span className="waterfall-track">
                {step.finished_at &&
                  (step.waited ? (
                    <span className="waterfall-wait" style={{ left: `${left}%` }} title="Too long to be one run: the claim waited, or this step was re-run later" />
                  ) : (
                    <span className={`waterfall-bar ${step.uses_model ? "model" : ""}`} style={{ left: `${left}%`, width: `max(${width}%, 3px)` }} />
                  ))}
              </span>
              <span className="waterfall-numbers mono">
                {!step.finished_at ? "not reached" : step.waited ? `ran ${seconds(step.seconds)} later` : seconds(step.seconds ?? 0)}
                {used != null && ` · ${tokens(used)} tok`}
                {step.usage?.model && ` · ${shortModel(step.usage.model)}`}
                {step.cost != null && ` · ${dollars(step.cost)}`}
              </span>
            </button>
          );
        })}
      </div>
    </div>
  );
}
