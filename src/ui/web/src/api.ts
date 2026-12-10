// Calls to the portal API. Every route is a GET and carries the signed-in user's ID token.

import { currentSession, signOut } from "./auth";

export type Json = any; // eslint-disable-line @typescript-eslint/no-explicit-any

export interface ClaimRow {
  claim_id: string;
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

async function get<T>(path: string): Promise<T> {
  const session = currentSession();
  const response = await fetch(path, session ? { headers: { Authorization: `Bearer ${session.idToken}` } } : {});
  // Signed out or expired: back to the sign-in screen.
  if (response.status === 401 && session) signOut();
  if (!response.ok) {
    throw new Error(`${response.status} ${(await response.text()).slice(0, 200)}`);
  }
  return response.json() as Promise<T>;
}

const claim = (id: string) => `/api/claims/${encodeURIComponent(id)}`;

export const api = {
  me: () => get<{ email: string }>("/api/me"),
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
