// The pipeline's codes in the words an assessor uses. Nothing here is shown to developers.

import type { ClaimRow } from "../../api";

export const RECOMMENDATION: Record<string, string> = {
  approved: "Approve",
  rejected: "Reject",
  undetermined: "No recommendation",
};

export const OUTCOME: Record<string, string> = { approved: "Approved", rejected: "Rejected", undetermined: "Undecided" };

export const RULES: Record<string, string> = {
  claim_above_50000: "Claims over $50,000 are always reviewed",
  environmental_disaster: "Storm, flood and earthquake claims are always reviewed",
};

const IN_PROGRESS = [
  "RECEIVED",
  "PRECHECKED",
  "SCREENED",
  "EXTRACTED",
  "COVERED",
  "EXCLUSIONS_SCREENED",
  "EXCLUSIONS_JUDGED",
  "NO_COVER",
  "NEEDS_REVIEW",
];

// The eight steps in order, and how far a status has got.
export const STEP_OF: Record<string, number> = {
  RECEIVED: 1,
  PRECHECKED: 2,
  SCREENED: 3,
  EXTRACTED: 4,
  COVERED: 5,
  NO_COVER: 5,
  NEEDS_REVIEW: 5,
  EXCLUSIONS_SCREENED: 6,
  EXCLUSIONS_JUDGED: 7,
};

export type Tab = "Awaiting review" | "Finalised" | "In progress" | "Needs attention";

export function tabOf(row: ClaimRow): Tab {
  if (row.stuck || row.status === "FLAGGED" || row.status === "INELIGIBLE") return "Needs attention";
  if (row.status === "ROUTED") return "Awaiting review";
  if (row.status === "DECIDED" || row.status === "FINALISED") return "Finalised";
  return IN_PROGRESS.includes(row.status) ? "In progress" : "Needs attention";
}

/** Where the claim stands, in a few words. */
export function standing(row: { status: string; stuck?: boolean; review_action?: string | null }): { text: string; tone: string } {
  if (row.stuck) return { text: "Stopped: a developer needs to look", tone: "bad" };
  switch (row.status) {
    case "ROUTED":
      return { text: "Waiting for your review", tone: "warn" };
    case "DECIDED":
      return { text: "Decided by the agent", tone: "ok" };
    case "FINALISED":
      return { text: row.review_action === "override" ? "Finalised: overridden" : "Finalised: agreed", tone: "ok" };
    case "FLAGGED":
      return { text: "Held: the claim text tries to instruct the AI", tone: "bad" };
    case "INELIGIBLE":
      return { text: "Ineligible: outside the policy's term", tone: "bad" };
  }
  return { text: `Being assessed (step ${STEP_OF[row.status] ?? 1} of 8)`, tone: "info" };
}

/** Text without fact ids like "(F1, F2)" and without Markdown links, headings and footnotes. */
export function plainText(text?: string | null): string {
  return (text ?? "")
    // "(F1, F2)", "(F24-F26, F32)", "(F23/F30)": references to the fact sheet, which assessors don't see
    .replace(/\s*\((?:\s*(?:F\d+(?:\s*[-–/]\s*F\d+)*|COVER)\s*[,;]?)+\s*\)/g, "")
    .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
    .replace(/\[\^[^\]]+\]/g, "")
    .replace(/^#+\s*/gm, "")
    .replace(/\s+/g, " ")
    .trim();
}

export const percent = (value?: number | null) => (value == null ? "" : `${Math.round(value * 100)}%`);

export const day = (iso?: string | null) =>
  iso ? new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }) : "";

export const when = (iso?: string | null) =>
  iso ? new Date(iso).toLocaleString(undefined, { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" }) : "";

export const EVENT: Record<string, string> = {
  collision: "Collision",
  theft: "Theft",
  storm: "Storm",
  fire: "Fire",
  flood: "Flood",
  water_damage: "Water damage",
  accidental_damage: "Accidental damage",
  liability: "Liability",
  glass_only: "Glass only",
  earthquake: "Earthquake",
};
