// Numbers on the developer pages, and the system description they all share.

import { api, type SystemInfo, type Usage } from "../../api";
import { useLoad } from "../common";

let system: Promise<SystemInfo> | null = null;

/** The steps, prices and repository address; fetched once per page load. */
export function useSystem() {
  return useLoad(() => (system ??= api.system().catch((err) => ((system = null), Promise.reject(err)))), []);
}

export function seconds(value?: number | null): string {
  if (value == null) return "—";
  if (value < 10) return `${value.toFixed(1)}s`;
  if (value < 60) return `${Math.round(value)}s`;
  const minutes = Math.floor(value / 60);
  if (minutes < 60) return `${minutes}m ${String(Math.round(value % 60)).padStart(2, "0")}s`;
  const hours = Math.floor(minutes / 60);
  return hours < 48 ? `${hours}h ${String(minutes % 60).padStart(2, "0")}m` : `${Math.round(hours / 24)}d`;
}

export function dollars(value?: number | null): string {
  if (value == null) return "—";
  if (value === 0) return "$0";
  return value < 0.01 ? `$${value.toFixed(4)}` : value < 1 ? `$${value.toFixed(3)}` : `$${value.toFixed(2)}`;
}

export function tokens(value?: number | null): string {
  if (value == null) return "—";
  if (value < 1000) return String(Math.round(value));
  return value < 1_000_000 ? `${(value / 1000).toFixed(1)}k` : `${(value / 1_000_000).toFixed(2)}M`;
}

export const totalTokens = (usage?: Usage | null) =>
  usage
    ? (usage.input_tokens ?? 0) +
      (usage.output_tokens ?? 0) +
      (usage.cache_read_input_tokens ?? 0) +
      (usage.cache_creation_input_tokens ?? 0)
    : null;

/** "au.anthropic.claude-sonnet-5" → "sonnet-5"; "jev-1.14.0" stays. */
export const shortModel = (model?: string | null) => (model ?? "").replace(/^.*claude-/, "");

export const codeLink = (repo: string, path: string, file = false) => `${repo}/${file ? "blob" : "tree"}/main/${path}`;

export const lambdaLink = (region: string, name: string) =>
  `https://${region}.console.aws.amazon.com/lambda/home?region=${region}#/functions/${name}`;
