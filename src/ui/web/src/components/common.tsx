import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";

// --- loading ---

export function useLoad<T>(load: () => Promise<T>, deps: unknown[], refreshMs = 0) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const run = useCallback(() => {
    load().then(
      (value) => {
        setData(value);
        setError(null);
      },
      (err: Error) => setError(err.message),
    );
  }, deps); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    run();
    if (!refreshMs) return;
    const timer = setInterval(run, refreshMs);
    return () => clearInterval(timer);
  }, [run, refreshMs]);
  return { data, error, reload: run };
}

export function Failed({ error }: { error: string | null }) {
  return error ? <div className="error">Couldn't load: {error}</div> : null;
}

// --- chips ---

const TONE: Record<string, string> = {
  // statuses
  DECIDED: "ok",
  ROUTED: "warn",
  FLAGGED: "bad",
  INELIGIBLE: "bad",
  NO_COVER: "bad",
  NEEDS_REVIEW: "warn",
  // outcomes and verdicts
  approved: "ok",
  rejected: "bad",
  undetermined: "warn",
  applies: "bad",
  does_not_apply: "ok",
  saved: "ok",
  unresolved: "warn",
  // condition labels
  met: "info",
  not_met: "",
  disputed: "warn",
  unknown: "warn",
  not_asked: "",
  // Jev bands and checks
  LIKELY: "bad",
  UNSURE: "warn",
  DISMISSED: "",
  PASS: "ok",
  FAIL: "bad",
  WITHIN: "bad",
  UNKNOWN: "warn",
  NONE: "",
  ELIGIBLE: "ok",
  RUNNING: "ok",
};

export function Chip({ value, tone }: { value: ReactNode; tone?: string }) {
  const resolved = tone ?? (typeof value === "string" ? TONE[value] ?? "" : "");
  return <span className={`chip ${resolved}`}>{typeof value === "string" ? value.replace(/_/g, " ") : value}</span>;
}

// --- facts: hovering a chip anywhere lights the fact in the side panel ---

// COVER is not one of the claimant's facts: the exclusions agent adds it from the coverage stage's answer.
export const COVER = "COVER";

const FactHover = createContext<{ lit: string | null; light: (id: string | null) => void; cover?: string }>({
  lit: null,
  light: () => {},
});

export function FactHoverProvider({ cover, children }: { cover?: string; children: ReactNode }) {
  const [lit, light] = useState<string | null>(null);
  return <FactHover.Provider value={{ lit, light, cover }}>{children}</FactHover.Provider>;
}

export function useFactHover() {
  return useContext(FactHover);
}

export function FactChip({ id, against = false }: { id: string; against?: boolean }) {
  const { lit, light, cover } = useFactHover();
  const side = against ? "opposes" : "supports";
  return (
    <span
      className={`fact ${against ? "against" : ""} ${id === COVER ? "cover" : ""} ${lit === id ? "lit" : ""}`}
      onMouseEnter={() => light(id)}
      onMouseLeave={() => light(null)}
      title={id === COVER ? `${side}: the cover the coverage stage found, not a claimant fact. ${cover ?? ""}` : side}
    >
      {id}
    </span>
  );
}

export function FactChips({ ids, against = false }: { ids?: string[]; against?: boolean }) {
  if (!ids || ids.length === 0) return null;
  return (
    <>
      {ids.map((id) => (
        <FactChip key={id} id={id} against={against} />
      ))}
    </>
  );
}

// --- small bits ---

export function Json({ value }: { value: unknown }) {
  return <pre>{JSON.stringify(value, null, 2)}</pre>;
}

export function Toggle({ label, children }: { label: string; children: () => ReactNode }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button className={open ? "on" : ""} onClick={() => setOpen(!open)}>
        {label}
      </button>
      {open && <div style={{ marginTop: 6 }}>{children()}</div>}
    </>
  );
}

export function time(iso?: string | null) {
  if (!iso) return "";
  return new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "medium" });
}

export function ago(iso?: string | null) {
  if (!iso) return "";
  const seconds = (Date.now() - new Date(iso).getTime()) / 1000;
  if (seconds < 90) return `${Math.round(seconds)}s ago`;
  if (seconds < 5400) return `${Math.round(seconds / 60)}m ago`;
  if (seconds < 129600) return `${Math.round(seconds / 3600)}h ago`;
  return `${Math.round(seconds / 86400)}d ago`;
}

export function took(from?: string | null, to?: string | null) {
  if (!from || !to) return "";
  const seconds = (new Date(to).getTime() - new Date(from).getTime()) / 1000;
  if (seconds < 0) return "";
  return seconds < 90 ? `${seconds.toFixed(1)}s` : `${Math.round(seconds / 60)}m`;
}

export function money(amount?: number | null) {
  return amount == null ? "" : `$${amount.toLocaleString()}`;
}
