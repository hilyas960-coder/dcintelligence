import type { Project, Aggregate } from "./types";
import snapshot from "../data/projects.json";

/**
 * Data access for the site. Reads from Supabase when SUPABASE_URL +
 * SUPABASE_ANON_KEY are configured; otherwise falls back to the local snapshot
 * in src/data/projects.json (so the site builds and runs with zero setup).
 *
 * Your Python pipeline keeps writing canonical data — point it at Supabase
 * (same Postgres) and this page layer reads it. See web/README.md.
 */
const SUPABASE_URL = import.meta.env.SUPABASE_URL;
const SUPABASE_ANON_KEY = import.meta.env.SUPABASE_ANON_KEY;
const SUPABASE_TABLE = import.meta.env.SUPABASE_TABLE || "site_projects";

let cache: Project[] | null = null;

export async function getProjects(): Promise<Project[]> {
  if (cache) return cache;

  if (SUPABASE_URL && SUPABASE_ANON_KEY) {
    const { createClient } = await import("@supabase/supabase-js");
    const sb = createClient(SUPABASE_URL, SUPABASE_ANON_KEY);
    const { data, error } = await sb.from(SUPABASE_TABLE).select("*");
    if (error) throw new Error(`Supabase read failed: ${error.message}`);
    cache = (data ?? []) as Project[];
  } else {
    cache = (snapshot.projects ?? []) as Project[];
  }
  return cache;
}

// ── helpers ───────────────────────────────────────────────
export function slugify(s: string): string {
  return s
    .toLowerCase()
    .trim()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-|-$/g, "");
}

export function agg(rows: Project[]): Aggregate {
  const statuses: Record<string, number> = {};
  let totalMw = 0;
  const operators = new Set<string>();
  for (const r of rows) {
    statuses[r.status] = (statuses[r.status] ?? 0) + 1;
    totalMw += r.capacity_mw ?? 0;
    operators.add(r.operator);
  }
  return { count: rows.length, totalMw, statuses, operators: [...operators].sort() };
}

export function groupBy(rows: Project[], key: (p: Project) => string): Map<string, Project[]> {
  const m = new Map<string, Project[]>();
  for (const r of rows) {
    const k = key(r);
    (m.get(k) ?? m.set(k, []).get(k)!).push(r);
  }
  return m;
}

export const fmt = (n: number | null | undefined): string =>
  n == null ? "—" : n.toLocaleString();

export const statusClass = (s: string): string =>
  "b-" + s.toLowerCase().replace(/\s+/g, "-");
