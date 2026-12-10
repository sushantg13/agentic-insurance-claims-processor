// Calls to the portal API, each carrying the signed-in user's ID token. Everything is a GET except
// the two upload routes, which only sign links; the files then go straight to S3.

import { currentSession, signOut } from "./auth";

export type Json = any; // eslint-disable-line @typescript-eslint/no-explicit-any

export interface ClaimRow {
  claim_id: string;
  policyholder_id: string | null;
  rules: string[];
  final_outcome: string | null;
  review_action: string | null;
  decided_at: string | null;
  product: string | null;
  event_type: string | null;
  amount: number | null;
  status: string;
  cover: string | null;
  outcome: string | null;
  path: string | null;
  confidence: number | null;
  submitted_at: string | null;
  updated_at: string | null;
  stuck: boolean;
}

export interface Health {
  dlqs: Record<string, number>;
  pipes: Record<string, string>;
}

export interface EvidenceFile {
  name: string;
  kind: "document" | "trace";
  size: number;
  modified: string;
}

export interface LogLine {
  at: number;
  stage: string;
  message: string;
}

async function call(path: string, init: RequestInit = {}): Promise<Response> {
  const session = currentSession();
  const headers = new Headers(init.headers);
  if (session) headers.set("Authorization", `Bearer ${session.idToken}`);
  const response = await fetch(path, { ...init, headers });
  // Signed out or expired: back to the sign-in screen.
  if (response.status === 401 && session) signOut();
  if (!response.ok) {
    const text = await response.text();
    // FastAPI's refusals carry a sentence meant for people in "detail".
    let detail = text.slice(0, 300);
    try {
      detail = JSON.parse(text).detail ?? detail;
    } catch {
      // Not JSON: keep the text.
    }
    throw new Error(typeof detail === "string" ? detail : `${response.status} ${text.slice(0, 200)}`);
  }
  return response;
}

async function get<T>(path: string): Promise<T> {
  return (await call(path)).json() as Promise<T>;
}

async function post<T>(path: string, body: unknown): Promise<T> {
  const response = await call(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  return response.json() as Promise<T>;
}

export interface Rate {
  count: number;
  of: number;
  rate: number | null;
  target: number;
}

export interface Metrics {
  auto_decision: Rate;
  agreement: Rate;
  awaiting_review: number;
  reviews: Record<string, number>;
}

export interface AuditRow {
  claim_id: string;
  event_key: string;
  event: "decided" | "routed" | "reviewed";
  event_at: string;
  recorded_at: string;
  policyholder_id: string;
  outcome: string;
  record: Json;
  record_sha256: string;
  evidence_key: string;
}

export interface ReviewBody {
  action: "agree" | "override";
  decided_at: string;
  comment?: string;
  outcome?: string;
  reason?: string;
  letter?: string;
}

export interface Usage {
  model: string | null;
  calls?: number;
  input_tokens?: number;
  output_tokens?: number;
  cache_read_input_tokens?: number;
  cache_creation_input_tokens?: number;
}

/** One of the eight steps, and where it lives. */
export interface Step {
  id: string;
  name: string;
  stage: string;
  slug: string;
  does: string;
  code: string;
  prompt?: string;
  trigger?: string;
  uses_model: boolean;
  lambda: string;
  queue: string | null;
  pipe: string | null;
  dlq: string | null;
  log_group: string | null;
  logs: string | null;
}

export interface SystemInfo {
  steps: Step[];
  prices: Record<string, Record<string, number>>;
  repo_url: string;
  region: string;
  prefix: string;
}

export interface StepStats {
  median_seconds: number | null;
  average_cost: number | null;
  average_tokens: number | null;
  model: string | null;
}

export interface Overview {
  claims: number;
  decided: number;
  median_seconds: number | null;
  average_cost: number | null;
  costed_claims: number;
  tokens: number;
  steps: Record<string, StepStats>;
}

export interface TraceStep {
  id: string;
  finished_at: string | null;
  seconds: number | null;
  waited: boolean;
  uses_model: boolean;
  usage: Usage | null;
  cost: number | null;
}

export interface Resource {
  kind: string;
  name: string;
  short: string;
  arn: string;
  console: string;
}

export interface PdsRow {
  pds_id: string;
  product: string | null;
  status: "RECEIVED" | "BUNDLED" | "READY" | "FAILED" | string;
  received_at: string | null;
  ready_at: string | null;
  failed_at: string | null;
  exclusions: number | null;
  problems: string[];
  uploaded_by: string | null;
  adopted: boolean;
}

export interface UploadLink {
  name: string;
  key: string;
  url: string;
  fields: Record<string, string>;
}

export interface IntakeResult {
  source: string;
  outcome: string;
  claim_id?: string;
  reasons: string[];
  recorded_at: string;
}

/** Sends one file to S3 with a signed upload link. */
export async function sendFile(link: UploadLink, file: Blob): Promise<void> {
  const form = new FormData();
  for (const [name, value] of Object.entries(link.fields)) form.append(name, value);
  form.append("file", file); // S3 requires the file to be the last field
  const response = await fetch(link.url, { method: "POST", body: form });
  if (!response.ok) {
    const text = await response.text();
    const message = text.match(/<Message>(.*?)<\/Message>/)?.[1];
    throw new Error(`${link.name}: upload failed (${response.status}${message ? `: ${message}` : ""})`);
  }
}

/**
 * Opens a PDS as a PDF in a new tab. A plain link can't carry the sign-in token, so the tab opens
 * first (inside the click, so it isn't blocked), then shows the PDF once it has been fetched.
 */
export async function openPdsPdf(pdsId: string): Promise<void> {
  const tab = window.open("", "_blank");
  if (tab) {
    tab.document.title = `${pdsId} — loading`;
    tab.document.body.style.font = "14px system-ui, sans-serif";
    tab.document.body.textContent = `Preparing ${pdsId}…`;
  }
  try {
    const blob = await (await call(`/api/pds/${encodeURIComponent(pdsId)}/pdf`)).blob();
    const url = URL.createObjectURL(blob);
    if (tab) tab.location.href = url;
    else window.location.href = url;
    setTimeout(() => URL.revokeObjectURL(url), 60_000);
  } catch (err) {
    const message = err instanceof Error && /not found/.test(err.message)
      ? `${pdsId} hasn't been ingested yet, so there is no PDS to show.`
      : `Couldn't open ${pdsId}: ${err instanceof Error ? err.message : err}`;
    if (tab) tab.document.body.textContent = message;
    else alert(message);
  }
}

const claim = (id: string) => `/api/claims/${encodeURIComponent(id)}`;

export const api = {
  me: () => get<{ email: string }>("/api/me"),
  pds: () => get<PdsRow[]>("/api/pds"),
  metrics: () => get<Metrics>("/api/metrics"),
  system: () => get<SystemInfo>("/api/system"),
  overview: () => get<Overview>("/api/system/overview"),
  resources: () => get<Resource[]>("/api/system/resources"),
  trace: (id: string) => get<{ steps: TraceStep[]; cost: number | null }>(`${claim(id)}/trace`),
  audit: (id: string) => get<AuditRow[]>(`${claim(id)}/audit`),
  review: (id: string, body: ReviewBody) => post<Json>(`${claim(id)}/review`, body),
  uploadPds: (body: { product: string; pds_id: string; size: number }) => post<UploadLink>("/api/uploads/pds", body),
  uploadClaim: (body: { claim_id: string; files: { name: string; size: number }[] }) =>
    post<{ folder: string; uploads: UploadLink[] }>("/api/uploads/claim", body),
  uploadResult: (folder: string) => get<IntakeResult[]>(`/api/uploads/claim/${folder}`),
  claims: () => get<ClaimRow[]>("/api/claims"),
  health: () => get<Health>("/api/health"),
  claim: (id: string) => get<Json>(claim(id)),
  files: (id: string) => get<EvidenceFile[]>(`${claim(id)}/files`),
  file: (id: string, name: string) => get<{ name: string; json?: Json; text?: string }>(`${claim(id)}/files/${name}`),
  logs: (id: string) => get<LogLine[]>(`${claim(id)}/logs`),
  expected: (id: string) => get<Json | null>(`${claim(id)}/expected`),
  pdsLines: (pdsId: string, path: string, lines: string) =>
    get<{ text: string }>(
      `/api/pds/${encodeURIComponent(pdsId)}/lines?path=${encodeURIComponent(path)}&lines=${encodeURIComponent(lines)}`,
    ),
};
