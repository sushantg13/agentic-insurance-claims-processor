import { useEffect, useMemo, useRef, useState } from "react";
import { api, type ClaimRow, type Resource } from "../../api";
import { DOCS } from "./Docs";
import { useSystem } from "./format";

interface Target {
  kind: string;
  label: string;
  detail?: string;
  go: () => void;
}

const open = (hash: string) => () => (location.hash = hash);

// ⌘K: type part of a claim id, step, resource or heading, and go there.
export function Jump({ onClose }: { onClose: () => void }) {
  const [query, setQuery] = useState("");
  const [at, setAt] = useState(0);
  const [claims, setClaims] = useState<ClaimRow[]>([]);
  const [resources, setResources] = useState<Resource[]>([]);
  const { data: system } = useSystem();
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => {
    input.current?.focus();
    api.claims().then(setClaims, () => undefined);
    api.resources().then(setResources, () => undefined);
  }, []);

  const targets = useMemo<Target[]>(
    () => [
      { kind: "page", label: "Start", go: open("#/") },
      { kind: "page", label: "Map", go: open("#/map") },
      { kind: "page", label: "AWS diagram", go: open("#/map/aws") },
      { kind: "page", label: "Resources", go: open("#/map/resources") },
      { kind: "page", label: "Claims", go: open("#/claims") },
      ...(system?.steps ?? []).map((step) => ({
        kind: "step",
        label: step.name,
        detail: step.does,
        go: open(`#/map/${step.id}`),
      })),
      ...claims.map((claim) => ({
        kind: "claim",
        label: claim.claim_id,
        detail: [claim.status, claim.event_type, claim.policyholder_id].filter(Boolean).join(" · "),
        go: open(`#/claims/${claim.claim_id}`),
      })),
      ...DOCS.flatMap((doc) => [
        { kind: "doc", label: doc.title, detail: doc.file, go: open(`#/docs/${doc.id}`) },
        ...doc.headings.map((heading) => ({
          kind: "doc",
          label: heading.text,
          detail: doc.title,
          go: open(`#/docs/${doc.id}/${heading.slug}`),
        })),
      ]),
      ...resources.map((resource) => ({
        kind: resource.kind.toLowerCase(),
        label: resource.short,
        detail: `${resource.name} ↗`,
        go: () => window.open(resource.console, "_blank", "noopener"),
      })),
    ],
    [system, claims, resources],
  );

  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  const shown = targets
    .filter((target) => words.every((word) => `${target.kind} ${target.label} ${target.detail ?? ""}`.toLowerCase().includes(word)))
    .slice(0, 12);
  const choose = (target?: Target) => {
    if (!target) return;
    target.go();
    onClose();
  };

  return (
    <div className="overlay" onClick={onClose}>
      <div className="jump card" onClick={(event) => event.stopPropagation()}>
        <input
          ref={input}
          value={query}
          placeholder="CLM-2026-000111, coverage, claims table, audit record…"
          onChange={(event) => {
            setQuery(event.target.value);
            setAt(0);
          }}
          onKeyDown={(event) => {
            if (event.key === "Escape") onClose();
            if (event.key === "ArrowDown") setAt((n) => Math.min(n + 1, shown.length - 1));
            if (event.key === "ArrowUp") setAt((n) => Math.max(n - 1, 0));
            if (event.key === "Enter") choose(shown[at]);
          }}
        />
        <ul>
          {shown.map((target, n) => (
            <li key={`${target.kind}-${target.label}-${n}`} className={n === at ? "on" : ""} onMouseEnter={() => setAt(n)} onClick={() => choose(target)}>
              <span className="jump-kind">{target.kind}</span>
              <span className="jump-label">{target.label}</span>
              {target.detail && <span className="faint jump-detail">{target.detail}</span>}
            </li>
          ))}
          {shown.length === 0 && <li className="muted">Nothing matches.</li>}
        </ul>
        <div className="faint jump-help">↑↓ to move · Enter to go · Esc to close</div>
      </div>
    </div>
  );
}
