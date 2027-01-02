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

/** A day such as "2027-03-30" as people write it, with the year only when it isn't this one. */
export const day = (iso: string, month: "short" | "long" = "short") => {
  const d = new Date(`${iso.slice(0, 10)}T00:00`);
  return d.toLocaleDateString("en-US", { month, day: "numeric", ...(d.getFullYear() === new Date().getFullYear() ? {} : { year: "numeric" }) });
};
export const past = (iso: string) => new Date(`${iso.slice(0, 10)}T00:00`) < new Date(new Date().toDateString());

export const q = (params: Record<string, string | number | boolean>) =>
  new URLSearchParams(Object.entries(params).map(([k, v]) => [k, String(v)])).toString();

export type Fact = { value: string; status: "observed" | "inferred" | "unknown"; cite: string[]; note?: string | null };
export type CallSite = {
  path: string; line: number; function: string | null; provider: Fact; api: string; model: Fact; prompt: Fact;
  inputs: Fact; response_format: Fact; downstream: Fact; validation: Fact; retries: Fact; side_effects: Fact;
};
export type Workload = { name: string; entry: string; path: string; line: number; call: CallSite; via: string[]; passes_on: boolean; maybe_used: number };
export type Harness = {
  upstream: Fact; schema: Fact; null_handling: Fact; on_bad_output: Fact; fallback: Fact; retries: Fact;
  side_effects: Fact; unknowns: string[]; callers: { path: string; line: number; function: string | null; uses: Fact }[];
};
/** A tool the app gives the model, always in OpenAI's chat format. */
export type Tool = { type: "function"; function: { name: string; description?: string; parameters?: { properties?: Record<string, ToolInput>; required?: string[] } } };
export type ToolInput = { type?: string | string[]; description?: string; enum?: unknown[] };
/** What a test asks of the model's tool calls: one it must make, ones it must not, or none at all. */
export type ExpectedCalls = { must: { name: string; arguments: Record<string, unknown> } | null; never: string[]; none: boolean };
export type AppRequest = {
  tools?: Tool[] | null;
  copied: boolean; fill_system: boolean; prefill: string | null; settings: Record<string, unknown>; max_tokens: number | null;
  parsing: { code_fence: boolean; prepend: string }; files: string[]; not_copied: string[];
};
/** What a call gives back: data the app reads, text, or tool calls. */
export type Kind = "data" | "text" | "tools";
/** One line of what happens around a call. `lead` is the part to read first, `rest` follows it as it is. */
export type CallStep = { label: string; lead: string; rest: string; state: "seen" | "model" | "unsure"; full: string | null; cite: string | null };
export type Call = { id: string; agent: string | null; unsupported: string | null; kind: Kind; steps: CallStep[]; request: AppRequest; workload: Workload; harness: Harness | null; snippet: { path: string; start: number; focus: number; lines: string[] } };
export type Scan = {
  root: string; files_read: number; calls: Call[]; other_calls: CallSite[]; possible: { path: string; line: number; why: string }[];
  notes: string[]; project: { workloads?: { id: string }[]; cases?: Record<string, unknown[]>; error?: string } | null;
};

/** A project opened before, and where it was left. */
export type Recent = {
  name: string; path: string; shown: string; opened: string | null; calls: number;
  stage: "calls" | "tests" | "running" | "choose" | "results" | "stopped"; run_id: string | null; workload: string | null;
};
export type Start = { recent: Recent[]; examples: { name: string; about: string; source: string }[] };

export type DraftCase = { id: string; tags: string[]; why?: string; input: Record<string, string>; expect: Record<string, unknown>; critical: boolean; calls?: ExpectedCalls | null;
  /** The user has read it and agrees. Kept on this page only, never sent. */ ok?: boolean };
export type Draft = {
  summary: string; system: string; user: string; inputs: string[]; json_output: boolean; critical: string[]; cases: DraftCase[];
  request: AppRequest;
  /** "own" when the user started blank, so nothing is ever sent to draft more. */
  origin?: "own";
};
/** A call's saved tests, opened again. No draft: there are none, or `problem` says why they can't be shown. */
export type SavedTests = { draft: Draft | null; problem: string | null; prompt_changed: boolean; calls_per_day: number | null;
  current: { name: string; model: string; direct: { provider: string; model: string } | null } | null };
export type Preview = { model: string; destination: string; settings: Record<string, unknown>; files: string[]; characters: number; messages: { role: string; content: string }[] };
export type Frontier = { model: string; name: string; provider: string; input_per_mtok: number; output_per_mtok: number; context: number | null;
  /** Whether it can write tests: answers in JSON, with room for a whole draft. */
  can_draft: boolean;
  /** The day OpenRouter stops offering it, when it has said so. The lab's own API can stop sooner. */
  ends: string | null };

export type Pick = {
  model: string; name: string; host: string; precision: string | null; context: number | null;
  input_per_mtok: number; output_per_mtok: number; monthly_cost: number | null; monthly_savings: number | null;
  /** The rule that gave it its place, and the fact behind it. The rest is true of it, but didn't decide. */
  way: "added" | "yours" | "priority" | "size"; why: string; fact: string | null; score: number | null; size_b: number | null; size: string; hosts: number;
  risks: string[];
  deployment: Record<string, unknown>;
  /** The other sizes of the same model that can take the tests, smallest first. */
  sizes?: Pick[];
};
/** An open model the user can add by name. `why` says why it can't take the tests. `sizes` are the ids of every size it comes in that can, itself included. */
export type OpenModel = { model: string; name: string; why: string | null; input_per_mtok: number | null; output_per_mtok: number | null; monthly_cost: number | null; sizes: string[] };
/** What the user wants from a switch, once the answers are right. */
export type Priority = "cost" | "first_word" | "full_answer" | "quality";
export type Candidates = {
  /** `speeds`: why the hosts' speeds are unknown, or null when they are known. */
  priority: Priority; speeds: string | null;
  current: { model: string; cost_per_call: number | null; monthly_cost: number | null };
  /** What every price a month is worked out from, or null when the user hasn't said. */
  calls_per_day: number | null;
  eligible: number; excluded: Record<string, number>; picks: Pick[]; shortfall: string[]; warnings: string[]; history?: string | null;
  /** Models the user added that can't take the tests now. */
  left_out: { model: string; name: string; why: string }[];
  /** The tests everyone takes first, or none when there are too few tests to need a tryout. */
  tryout: { id: string; critical: boolean }[];
  considered?: { models: number; fit: number; picked: number; runners_up: string[]; tested: { name: string; why: string }[]; out: { rule: string; label: string; count: number; examples: string[] }[] };
};

export const FINALISTS = 3; // the same number the run uses: selection/tryout.py
export type Estimate = { requests: number; typical_usd: number; ceiling_usd: number; destinations: string[]; hosts: string[]; names: Record<string, string> };
export type RunStatus = { run_id: string; tryout: string[]; finalists: string[] | null; out: Record<string, string>; planned: number | null; finished: number; done: boolean; error: string | null;
  /** The tryout is over and the user has to say who goes on. `seconds` is time spent on calls, not on waiting. */
  waiting: boolean; lineup: Lineup | null; seconds: number; models: string[]; tests: string[];
  cells: Record<string, Record<string, string>>; names: Record<string, string>;
  stats: Record<string, { answered: number; passed: number; errors: number; cutoff: number; cost: number; median_ms: number | null }>;
  /** Models with calls that gave no answer: how many, and the last reason in the words of `by`. */
  failed: Record<string, { count: number; by: string | null; said: string }>;
  latest: { model: string; name: string; test: string; kind: string; ms: number | null; excerpt: string }[] };
/** What it takes to choose the finalists. `through` is who the rules suggest, best first; `each` is what the other tests would take. */
export type Lineup = { through: string[]; critical: string[]; answers: Record<string, Record<string, Cell>>;
  each: Record<string, { calls: number; typical_usd: number; max_usd: number }>; spent_usd: number; limit_usd: number | null };
export type Keys = Record<string, boolean>;

export type Cell = { kind: string; answer: string | null; calls?: { name: string; arguments: string }[]; detail: string; ms?: number | null; cost?: number | null };
/** thinking_ms is null when the host reported thinking but did not show when it started. */
export type TimeSplit = { waiting_ms: number; thinking_ms: number | null; writing_ms: number; hidden: boolean };
export type ModelResult = {
  /** `size_only`: added by the size check, so not one of the models you picked. */
  id: string; name: string; current: boolean; size_only?: boolean; passed: number; total: number; errors: number; cutoff: number;
  cost_per_call: number | null; monthly_cost: number | null; median_ms: number | null; first_word_ms: number | null;
  broken?: string[]; fixed?: string[]; critical?: string[]; /** critical tests that your model gets wrong too */ shared?: string[]; saving?: number | null;
  verdict?: "replace" | "close" | "not_yet" | "unclear"; why?: string; reasons?: string[]; cap?: number | null;
  time?: TimeSplit | null; thinking?: "on" | "off" | null; writing_speed?: number | null; cost_per_right?: number | null;
};
/** A model that took the tryout and went no further. `rest_*` is what giving it the other tests would take. */
export type Out = { id: string; name: string; passed: number; total: number; why: string; test: string | null; rest_calls: number; rest_usd: number };
/** One size of a model: tested, ready to be, or why it can't. `match`: it does the job, by the assessment's own rule. */
export type SizeRow = { model: string; name: string; label: string; size_b: number; active_b: number | null; id: string | null; state: "tested" | "ready" | "unfit";
  match: boolean | null; passed: number | null; total: number | null; why: string | null; caution: string | null };
/** `fit` is the size that suits the job best, and `smallest` the smallest that does it at all: often the same. */
export type SizeFamily = { name: string; rows: SizeRow[]; fit: string | null; smallest: string | null; title: string | null; text: string | null; note: string | null };
export type SizeCheck = { families: SizeFamily[]; running: boolean; offer: { sizes: number; calls: number; typical_usd: number; max_usd: number; hosts: string[] } | null };
export type Lab = { id: string; name: string; base_url: string; key_env: string };
export type Step = { title: string; text: string; read: string[]; action: "copy" | "models" | "grid" };
export type Assessment = {
  run_id: string; workload: string; description: string; best: string | null; headline: string; subline: string; calls_per_month?: number | null;
  offline: boolean; raw: string; health: string | null; fidelity: string | null; old_tests?: string | null; first_step?: boolean; next: Step; speed_note?: string | null;
  switch: { name: string; model: string; host: string | null; base_url: string | null; key_env: string | null; where: string[]; language: "python" | "typescript"; code: string | null } | null;
  priority: Priority; tryout: string[]; out: Out[];
  /** Finalists the user chose although the rules had put them out, and why the rules had. */
  brought_back: { id: string; name: string; why: string }[];
  models: ModelResult[]; grid: Record<string, Record<string, Cell>>;
  tests: { id: string; tags: string[]; critical: boolean; input: Record<string, string>; expect: Record<string, unknown>[] }[];
};

/** A tool call the way it is written in code: get_order(order_id: "A-1002"). */
export const callText = (name: string, args: unknown) =>
  `${name}(${args && typeof args === "object" && !Array.isArray(args) ? Object.entries(args).map(([k, v]) => `${k}: ${JSON.stringify(v)}`).join(", ") : args ? String(args) : ""})`;

export const usd = (n: number | null | undefined, digits = 2) =>
  n == null ? "—" : n < 0.01 && n > 0 ? `$${n.toPrecision(2)}` : `$${n.toLocaleString(undefined, { minimumFractionDigits: digits, maximumFractionDigits: digits })}`;
/** A change as words. Never "100% less" for something that still costs money. */
export const share = (x: number) => { const p = Math.round(Math.abs(x) * 100); return x < 0 && x > -1 && p === 100 ? "over 99%" : `${p}%`; };
/** How many times cheaper or faster. "98% less" and "99% less" look alike; 45x and 200x do not. */
export const times = (mine: number | null, yours: number | null, better: string, worse: string): { text: string; tone: "good" | "bad" | "same" } | null => {
  if (mine == null || !yours) return null;
  if (mine === 0) return { text: "free", tone: "good" };
  const r = yours / mine, n = r > 1 ? r : 1 / r;
  if (n < 1.05) return { text: "about the same", tone: "same" };
  return { text: `${n >= 10 ? Math.round(n) : n.toFixed(1)}× ${r > 1 ? better : worse}`, tone: r > 1 ? "good" : "bad" };
};
export const secs = (ms: number | null | undefined) => (ms == null ? "—" : `${(ms / 1000).toFixed(1)} s`);

/** Wait for a run that was given more to do, telling `left` how many calls are still to come. */
export async function finish(root: string, runId: string, left: (n: number) => void) {
  for (;;) {
    const s = await api<RunStatus>(`/api/run/${runId}?${q({ path: root })}`);
    left(Math.max(0, (s.planned ?? 0) - s.finished));
    if (s.error) throw new Error(s.error);
    if (s.done) return;
    await new Promise((r) => setTimeout(r, 700));
  }
}
