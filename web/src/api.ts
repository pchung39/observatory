// Calls to the local FastAPI server. Every error comes back as { detail } and is thrown as text.

export async function api<T>(path: string, body?: unknown): Promise<T> {
  const r = await fetch(path, body === undefined ? undefined : {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await r.json().catch(() => ({ detail: r.statusText }));
  if (!r.ok) throw new Error(typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail));
  return data as T;
}

export const q = (params: Record<string, string | number | boolean>) =>
  new URLSearchParams(Object.entries(params).map(([k, v]) => [k, String(v)])).toString();

export type Fact = { value: string; status: "observed" | "inferred" | "unknown"; cite: string[]; note?: string | null };
export type CallSite = {
  path: string; line: number; function: string | null; provider: Fact; api: string; model: Fact; prompt: Fact;
  inputs: Fact; response_format: Fact; downstream: Fact; validation: Fact; retries: Fact; side_effects: Fact;
};
export type Workload = { name: string; entry: string; path: string; line: number; call: CallSite; via: string[] };
export type Harness = {
  upstream: Fact; schema: Fact; null_handling: Fact; on_bad_output: Fact; fallback: Fact; retries: Fact;
  side_effects: Fact; unknowns: string[]; callers: { path: string; line: number; function: string | null; uses: Fact }[];
};
export type Call = { id: string; agent: string | null; workload: Workload; harness: Harness | null; snippet: { path: string; start: number; focus: number; lines: string[] } };
export type Scan = {
  root: string; files_read: number; calls: Call[]; other_calls: CallSite[]; possible: { path: string; line: number; why: string }[];
  notes: string[]; project: { workloads?: { id: string }[]; cases?: Record<string, unknown[]>; error?: string } | null;
};

export type DraftCase = { id: string; tags: string[]; why?: string; input: Record<string, string>; expect: Record<string, unknown>; critical: boolean };
export type Draft = {
  summary: string; system: string; user: string; inputs: string[]; json_output: boolean; critical: string[]; cases: DraftCase[];
};
export type Preview = { model: string; destination: string; files: string[]; characters: number; messages: { role: string; content: string }[] };
export type Frontier = { model: string; name: string; input_per_mtok: number; output_per_mtok: number; context: number | null };

export type Pick = {
  role: string; model: string; name: string; host: string; precision: string | null; context: number | null;
  input_per_mtok: number; output_per_mtok: number; monthly_cost: number | null; monthly_savings: number | null;
  hypothesis: string; reasons: string[]; risks: string[]; evidence: { tier: string; label: string; value: string }[];
  deployment: Record<string, unknown>;
};
export type Candidates = {
  current: { model: string; cost_per_call: number | null; monthly_cost: number | null };
  eligible: number; excluded: Record<string, number>; picks: Pick[]; shortfall: string[]; warnings: string[];
};

export type Estimate = { requests: number; typical_usd: number; ceiling_usd: number; destinations: string[] };
export type RunStatus = { run_id: string; planned: number | null; finished: number; done: boolean; error: string | null;
  cells: Record<string, Record<string, string>>; names: Record<string, string> };

export type Cell = { kind: string; answer: string | null; detail: string; ms?: number | null; cost?: number | null };
export type Part = { tag: string; tests: number; current_passed: number; passed: number; broken: string[]; can_move: boolean };
export type ModelResult = {
  id: string; name: string; current: boolean; passed: number; total: number; errors: number;
  cost_per_call: number | null; monthly_cost: number | null; median_ms: number | null;
  broken?: string[]; fixed?: string[]; critical?: string[]; parts?: Part[]; saving?: number | null;
  verdict?: "replace" | "partial" | "not_yet"; why?: string; movable?: string[];
};
export type Assessment = {
  run_id: string; workload: string; description: string; best: string | null; headline: string; caveat: string | null;
  offline: boolean; raw: string; models: ModelResult[]; grid: Record<string, Record<string, Cell>>;
  tests: { id: string; tags: string[]; critical: boolean; input: Record<string, string>; expect: Record<string, unknown>[] }[];
};

export const usd = (n: number | null | undefined, digits = 2) =>
  n == null ? "—" : n < 0.01 && n > 0 ? `$${n.toPrecision(2)}` : `$${n.toLocaleString(undefined, { minimumFractionDigits: digits, maximumFractionDigits: digits })}`;
export const secs = (ms: number | null | undefined) => (ms == null ? "—" : `${(ms / 1000).toFixed(1)} s`);
