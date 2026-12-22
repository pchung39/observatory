import { useEffect, useMemo, useState } from "react";
import { api, type Call, type Draft, type DraftCase, type Frontier, type Keys, type Lab, type Preview } from "../api";
import ModelPicker from "../ModelPicker";
import { Bar, Icon, Logo, Spinner } from "../ui";

/** Labs and OpenRouter spell versions differently: claude-sonnet-4-5 and claude-sonnet-4.5. */
const dash = (s: string) => s.toLowerCase().replace(/\./g, "-");

type Props = { root: string; call: Call; onSaved: (workload: string) => void };

export default function Tests({ root, call, onSaved }: Props) {
  const id = call.id;
  const [preview, setPreview] = useState<Preview | null>(null);
  const [showSent, setShowSent] = useState(false);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [frontier, setFrontier] = useState<Frontier[]>([]);
  const [current, setCurrent] = useState("");
  const [perDay, setPerDay] = useState(1000);
  const [keys, setKeys] = useState<Keys | null>(null);
  const [route, setRoute] = useState<"direct" | "openrouter">("direct");
  const [labs, setLabs] = useState<Lab[]>([]);
  const [nativeEdit, setNativeEdit] = useState<string | null>(null);
  const [drafting, setDrafting] = useState(false);
  const hints = useMemo(() => call.workload.call.model.value.toLowerCase().split(" or ").map((h) => dash(h.trim())), [call]);

  useEffect(() => {
    api<Keys>("/api/keys").then(setKeys).catch(() => undefined);
    api<Lab[]>("/api/labs").then(setLabs).catch(() => undefined);
    api<Preview>("/api/tests/preview", { path: root, call: id }).then(setPreview).catch((e) => setError(e.message));
    api<Frontier[]>("/api/frontier-models").then((list) => {
      setFrontier(list);
      const guess = list.find((m) => hints.some((h) => dash(m.model).endsWith(h)));
      if (guess) setCurrent(guess.model);
    }).catch(() => undefined);
  }, [root, id, call, hints]);

  const run = async () => {
    setBusy(true); setError(null);
    try { setDraft(await api<Draft>("/api/tests/draft", { path: root, call: id })); }
    catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  };

  const more = async (count: number) => {
    if (!draft) return;
    setDrafting(true); setError(null);
    try {
      const got = await api<Draft>("/api/tests/draft", { path: root, call: id, count, avoid: draft.cases.map((c) => c.id) });
      const taken = new Set(draft.cases.map((c) => c.id));
      const fresh = got.cases.map((c) => { let n = c.id, i = 2; while (taken.has(n)) n = `${c.id}-${i++}`; taken.add(n); return { ...c, id: n }; });
      setDraft({ ...draft, cases: [...draft.cases, ...fresh] });
    } catch (e) { setError((e as Error).message); }
    finally { setDrafting(false); }
  };

  const picked = frontier.find((m) => m.model === current);
  const lab = picked ? labs.find((l) => picked.model.startsWith(l.id + "/")) ?? null : null;
  const keyEnv = lab?.key_env ?? "OPENROUTER_API_KEY";
  const guess = (() => {
    if (!picked || !lab) return "";
    const hit = lab.id === "anthropic" ? hints.find((h) => h && dash(picked.model).endsWith(h))?.split("/").pop() : undefined;
    const bare = picked.model.split("/").pop()!.split(":")[0];
    return hit ?? (lab.id === "anthropic" ? bare.replace(/(\d)\.(\d)/g, "$1-$2") : bare);
  })();
  const native = (nativeEdit ?? guess).trim();
  const direct = lab !== null && route === "direct";
  useEffect(() => setNativeEdit(null), [current]);

  const save = async () => {
    const cur = picked;
    if (!draft || !cur) return;
    setBusy(true); setError(null);
    try {
      const sources = [`${call.snippet.path}:${call.snippet.focus}`];
      await api("/api/tests/save", { path: root, workload: id, draft: { ...draft, sources }, calls_per_day: perDay,
        current: { model: cur.model, name: cur.name, input_per_mtok: cur.input_per_mtok, output_per_mtok: cur.output_per_mtok,
          direct: direct && lab ? { provider: lab.id, model: native } : null } });
      onSaved(id);
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  };

  const missing = draft ? draft.cases.filter((c) => !hasAnswer(c, draft.json_output)).length : 0;
  const blocked = !draft ? null : !current ? "Choose your current model first"
    : direct && !native ? "Enter the model name your app sends"
    : keys && !keys[direct ? keyEnv : "OPENROUTER_API_KEY"] ? `Set ${direct ? keyEnv : "OPENROUTER_API_KEY"} first`
    : draft.cases.length === 0 ? "Add a test first" : missing ? `${missing} test${missing === 1 ? " has" : "s have"} no right answer` : null;

  return (
    <>
      <Bar crumb={<><span>Tests</span><Icon name="chev" size={12} /><b>{id}</b></>}>
        {draft && <button className="btn accent" onClick={save} disabled={busy || !!blocked} title={blocked ?? undefined}><Icon name="check" />Approve {draft.cases.length} tests</button>}
      </Bar>
      <div className="content">
        <section className="intro"><div className="stack">
          <h1>{draft ? "Review your tests" : "Draft tests"}</h1>
          <p className="lede">{draft ? `${draft.cases.length} tests for ${id}. Edit, remove or add any, then approve.`
            : `A model reads the code around ${id} and writes 10 tests. Nothing is sent until you say so.`}</p>
        </div></section>
        {error && <p className="error" role="alert">{error}</p>}

        {!draft && preview && (
          <section className="panel">
            <div className="ph"><div className="stack"><h2>Before anything is sent</h2><p>Review what leaves this machine, then draft.</p></div><Icon name="lock" /></div>
            <div className="pb stack" style={{ gap: 16 }}>
              <dl className="dl">
                <dt>Sent to</dt><dd>{preview.destination} · {preview.model}</dd>
                <dt>Key</dt><dd className="mono">OPENROUTER_API_KEY</dd>
                <dt>Files</dt><dd className="mono">{preview.files.join(", ")}</dd>
                <dt>Size</dt><dd>{preview.characters.toLocaleString()} characters, about {Math.ceil(preview.characters / 4).toLocaleString()} tokens</dd>
              </dl>
              {showSent && preview.messages.map((m) => (
                <div key={m.role} className="stack" style={{ gap: 6 }}><span className="small muted">{m.role}</span><pre className="answer">{m.content}</pre></div>
              ))}
            </div>
            <div className="pf">
              <button className="btn quiet" onClick={() => setShowSent((s) => !s)}>{showSent ? "Hide" : "Show"} exactly what is sent</button>
              <button className="btn accent" onClick={run} disabled={busy}>{busy ? <><Spinner />Drafting, about a minute</> : <><Icon name="spark" />Send and draft tests</>}</button>
            </div>
          </section>
        )}

        {draft && (
          <>
            <section className="panel">
              <div className="ph">
                <div className="stack"><h2>Your current model</h2><p>Every test also runs on it, as the baseline. Your code names <span className="mono">{call.workload.call.model.value}</span>.</p></div>
                <label className="row small muted" style={{ gap: 8 }}>Calls per day
                  <input className="field num" type="number" min={1} value={perDay} onChange={(e) => setPerDay(Number(e.target.value))} style={{ width: 110 }} /></label>
              </div>
              <div className="pb"><ModelPicker models={frontier} value={current} onChange={setCurrent} hints={hints} /></div>
              {picked && (
                <div className="pb route-sec">
                  <span className="te-h">How to call it</span>
                  <div className="routes" role="radiogroup" aria-label="How to call your current model">
                    <Route on={direct} disabled={!lab} onPick={() => setRoute("direct")} logo={picked.provider}
                      title={lab ? `${lab.name} API` : `${picked.provider} API`} tag={lab ? "Recommended" : undefined}
                      text={lab ? "Straight to the lab, as your app calls it, so speed and behaviour match."
                        : `${picked.provider} has no API of its own that Observatory can call. Use OpenRouter.`}
                      env={lab?.key_env} ok={!!lab && !!keys?.[lab.key_env]} />
                    <Route on={!direct} onPick={() => setRoute("openrouter")} logo="OpenRouter" title="OpenRouter"
                      text="One key for every model. Speed can differ from your app." env="OPENROUTER_API_KEY" ok={!!keys?.OPENROUTER_API_KEY} />
                  </div>
                  {direct && lab && (
                    <div className="route-detail">
                      <label className="stack" style={{ gap: 4 }}><span className="small muted">Model name at {lab.name}</span>
                        <input className="field mono" value={nativeEdit ?? guess} onChange={(e) => setNativeEdit(e.target.value)} spellCheck={false} /></label>
                      <div className="stack" style={{ gap: 4 }}><span className="small muted">Address</span><span className="mono route-url">{lab.base_url}</span></div>
                    </div>
                  )}
                  {keys && !keys[direct ? keyEnv : "OPENROUTER_API_KEY"] && (
                    <p className="small muted">Set it with <span className="mono">export {direct ? keyEnv : "OPENROUTER_API_KEY"}=…</span> in the terminal that starts Observatory, then restart it.</p>
                  )}
                </div>
              )}
            </section>

            <PromptCard draft={draft} setDraft={setDraft} />
            <TestEditor draft={draft} setDraft={setDraft} onMore={more} drafting={drafting} />
            <div className="row between"><span className="small muted">Saved under <span className="mono">.observatory/</span> in your project.</span>
              <span className="row">{blocked && <span className="small muted">{blocked}</span>}
                <button className="btn accent" onClick={save} disabled={busy || !!blocked}>Approve {draft.cases.length} tests<Icon name="arrow" /></button></span></div>
          </>
        )}
      </div>
    </>
  );
}

// --- the request every test sends: read from the app's code, or marked as a reconstruction ------

function PromptCard({ draft, setDraft }: { draft: Draft; setDraft: (d: Draft) => void }) {
  const r = draft.request;
  const [open, setOpen] = useState(!r.copied);
  const literal = (t: string) => t.replace(/\{\{/g, "{").replace(/\}\}/g, "}");
  const fill = (t: string) => t.split(/(\{\{|\}\}|\{\w+\})/g).map((p, i) => /^\{\w+\}$/.test(p) ? <span key={i} className="ph-pill">{p.slice(1, -1)}</span> : literal(p));
  const settings = [...Object.entries(r.settings).map(([k, v]) => k === "response_format" ? `answer format: ${(v as { type?: string }).type ?? "set"}` : `${k} ${v}`),
    ...(r.max_tokens ? [`max ${r.max_tokens} tokens`] : [])];
  return (
    <section className="panel">
      <div className="ph">
        <div className="stack"><h2>{r.copied ? "Your app's prompt" : "Reconstructed prompt"}</h2>
          <p>{r.copied ? <>Read from <span className="mono">{r.files.join(", ")}</span>. Every model gets exactly this.</> : "Check it against your app, and correct it here."}</p></div>
        {r.copied && <button className="btn ghost" onClick={() => setOpen((o) => !o)} aria-expanded={open}>{open ? "Hide" : "Show"}</button>}
      </div>
      <div className="pb stack" style={{ gap: 14 }}>
        {!r.copied && <div className="callout warn"><Icon name="warn" /><span><b>This is a guess, not your app's prompt.</b> Observatory couldn't read all of it from the code, so an AI model filled it in.</span></div>}
        {r.not_copied.length > 0 && <div className="callout warn"><Icon name="info" /><span><b>Not copied:</b> {r.not_copied.join("; ")}.</span></div>}
        <div className="row small" style={{ gap: 6 }}><span className="muted">Settings</span>
          {settings.length ? settings.map((s) => <span key={s} className="badge outline">{s}</span>) : <span className="muted">none found, so each model uses its defaults</span>}</div>
        {draft.json_output && (
          <label className="row small" style={{ gap: 8 }}>
            <input type="checkbox" checked={r.parsing.code_fence} onChange={(e) => setDraft({ ...draft, request: { ...r, parsing: { ...r.parsing, code_fence: e.target.checked } } })} />
            <span>My app accepts JSON inside a <span className="mono">```</span> code block <span className="muted">· when off, such an answer counts as wrong format</span></span>
          </label>
        )}
        {open && (r.copied ? (
          <div className="msgs">
            {draft.system && <div className="msg system"><span className="te-h">Instructions</span><pre className="answer">{r.fill_system ? fill(draft.system) : draft.system}</pre></div>}
            <div className="msg user"><span className="te-h">Message</span><pre className="answer">{fill(draft.user)}</pre>
              {r.prefill && <span className="small muted">The answer is started for the model with <span className="mono">{r.prefill}</span></span>}</div>
          </div>
        ) : (
          <div className="msgs">
            {(["system", "user"] as const).map((role) => (
              <label key={role} className="msg"><span className="te-h">{role === "system" ? "Instructions" : "Message"}</span>
                <textarea className="field mono" rows={8} value={draft[role]} onChange={(e) => setDraft({ ...draft, [role]: e.target.value })} /></label>
            ))}
          </div>
        ))}
      </div>
    </section>
  );
}

// --- the test editor: a filterable list on the left, one test at a time on the right ---------

const CRITICAL = "\u0000critical";

function hasAnswer(c: DraftCase, json: boolean): boolean {
  if ("contains" in c.expect) return String(c.expect.contains ?? "").trim() !== "";
  return json || Object.keys(c.expect).length > 0;
}

function answerLine(c: DraftCase): string {
  if ("contains" in c.expect) return `contains “${String(c.expect.contains ?? "")}”`;
  const e = Object.entries(c.expect);
  return e.length ? e.map(([k, v]) => `${k} = ${typeof v === "string" ? v : JSON.stringify(v)}`).join(", ") : "no right answer yet";
}

function TestEditor({ draft, setDraft, onMore, drafting }: { draft: Draft; setDraft: (d: Draft) => void; onMore: (n: number) => void; drafting: boolean }) {
  const [filter, setFilter] = useState<string | null>(null);
  const [sel, setSel] = useState(0);
  const cases = draft.cases;

  const tags = useMemo(() => {
    const m = new Map<string, number>();
    cases.forEach((c) => c.tags.forEach((t) => m.set(t, (m.get(t) ?? 0) + 1)));
    return [...m.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  }, [cases]);
  const crit = cases.filter((c) => c.critical).length;
  const visible = cases.map((c, i) => [c, i] as const)
    .filter(([c]) => filter === null || (filter === CRITICAL ? c.critical : c.tags.includes(filter)));
  const at = Math.max(0, visible.findIndex(([, i]) => i === sel));
  const cur = visible[at];

  const update = (i: number, c: DraftCase | null) => {
    const next = c ? cases.map((x, j) => (j === i ? c : x)) : cases.filter((_, j) => j !== i);
    setDraft({ ...draft, cases: next });
    if (!c) setSel(Math.max(0, Math.min(i, next.length - 1)));
  };
  const add = () => {
    const c: DraftCase = { id: `test-${cases.length + 1}`, tags: filter && filter !== CRITICAL ? [filter] : [], why: "", critical: filter === CRITICAL,
      input: Object.fromEntries(draft.inputs.map((k) => [k, ""])), expect: draft.json_output ? {} : { contains: "" } };
    setDraft({ ...draft, cases: [...cases, c] }); setSel(cases.length);
  };
  const step = (d: number) => { const n = visible[at + d]; if (n) setSel(n[1]); };

  return (
    <section className="panel">
      <div className="ph">
        <div className="stack"><h2>{cases.length} tests</h2><p>Pick a test to edit it. Answers are checked by fixed rules, never by a model.</p></div>
        <div className="row" style={{ gap: 8 }}>
          <button className="btn ghost" onClick={add}><Icon name="plus" size={14} />Write one</button>
          <button className="btn" onClick={() => onMore(5)} disabled={drafting}>{drafting ? <><Spinner />Drafting 5 more</> : <><Icon name="spark" size={14} />Draft 5 more</>}</button>
        </div>
      </div>
      <div className="filters" role="group" aria-label="Filter tests">
        <button aria-pressed={filter === null} onClick={() => setFilter(null)}>All <i>{cases.length}</i></button>
        {crit > 0 && <button aria-pressed={filter === CRITICAL} onClick={() => setFilter(CRITICAL)}><span className="cdot" />Critical <i>{crit}</i></button>}
        {tags.map(([t, n]) => <button key={t} aria-pressed={filter === t} onClick={() => setFilter(t)}>{t} <i>{n}</i></button>)}
      </div>
      <div className="te">
        <div className="te-list" role="listbox" aria-label="Tests">
          {visible.map(([c, i], n) => {
            const ok = hasAnswer(c, draft.json_output);
            return (
              <button key={i} role="option" aria-selected={cur?.[1] === i} className={`trow ${cur?.[1] === i ? "on" : ""}`} onClick={() => setSel(i)}>
                <span className="tn num">{String(n + 1).padStart(2, "0")}</span>
                <span className="stack" style={{ gap: 3, minWidth: 0 }}>
                  <span className="row" style={{ gap: 6, flexWrap: "nowrap" }}><b className="tid">{c.id}</b>{c.critical && <span className="cdot" title="Critical" />}</span>
                  <span className={`tans mono ${ok ? "" : "bad"}`}>{ok ? `→ ${answerLine(c)}` : "! no right answer yet"}</span>
                </span>
              </button>
            );
          })}
          {visible.length === 0 && <p className="small muted" style={{ padding: 16 }}>No tests here.</p>}
        </div>
        {cur ? <CaseEditor key={cur[1]} c={cur[0]} json={draft.json_output} inputs={draft.inputs} pos={`${at + 1} of ${visible.length}`}
          onPrev={at > 0 ? () => step(-1) : undefined} onNext={at < visible.length - 1 ? () => step(1) : undefined}
          onChange={(c) => update(cur[1], c)} /> : <div className="te-edit muted">Add a test to start.</div>}
      </div>
    </section>
  );
}

function CaseEditor({ c, json, inputs, pos, onPrev, onNext, onChange }: {
  c: DraftCase; json: boolean; inputs: string[]; pos: string; onPrev?: () => void; onNext?: () => void; onChange: (c: DraftCase | null) => void;
}) {
  const keys = [...new Set([...inputs, ...Object.keys(c.input)])];
  return (
    <div className="te-edit fade">
      <div className="row between" style={{ flexWrap: "nowrap" }}>
        <input className="te-id" aria-label="Test name" value={c.id} onChange={(e) => onChange({ ...c, id: e.target.value.replace(/\s+/g, "-") })} />
        <div className="row" style={{ gap: 4, flexWrap: "nowrap" }}>
          <span className="small muted num" style={{ marginRight: 6 }}>{pos}</span>
          <button className="btn quiet icon" disabled={!onPrev} onClick={onPrev} aria-label="Previous test"><Icon name="prev" size={15} /></button>
          <button className="btn quiet icon" disabled={!onNext} onClick={onNext} aria-label="Next test"><Icon name="chev" size={15} /></button>
          <button className="btn quiet icon" onClick={() => onChange(null)} aria-label={`Delete ${c.id}`} title="Delete this test"><Icon name="trash" size={15} /></button>
        </div>
      </div>

      <div className="row between" style={{ gap: 16 }}>
        <TagInput tags={c.tags} onChange={(tags) => onChange({ ...c, tags })} />
        <label className="switch">
          <input type="checkbox" checked={c.critical} onChange={(e) => onChange({ ...c, critical: e.target.checked })} />
          <span className="track" aria-hidden="true" /><span>Critical <span className="muted">· one miss rules a model out</span></span>
        </label>
      </div>

      <div className="te-sec">
        <span className="te-h">Input</span>
        {keys.map((k) => (
          <label key={k} className="kv">
            <span className="mono">{`{${k}}`}</span>
            <textarea className="field" rows={Math.min(8, Math.max(1, Math.ceil((c.input[k] ?? "").length / 70) + (c.input[k] ?? "").split("\n").length - 1))}
              value={c.input[k] ?? ""} onChange={(e) => onChange({ ...c, input: { ...c.input, [k]: e.target.value } })} />
          </label>
        ))}
      </div>

      <div className="te-sec">
        <span className="te-h">Right answer</span>
        <AnswerEditor expect={c.expect} json={json} onChange={(expect) => onChange({ ...c, expect })} />
      </div>

      <div className="te-sec">
        <span className="te-h">Why it matters</span>
        <textarea className="field" rows={2} value={c.why ?? ""} placeholder="What goes wrong in the app if a model gets this one wrong"
          onChange={(e) => onChange({ ...c, why: e.target.value })} />
      </div>
    </div>
  );
}

function TagInput({ tags, onChange }: { tags: string[]; onChange: (t: string[]) => void }) {
  const [v, setV] = useState("");
  const add = () => { const t = v.trim().replace(/,$/, ""); if (t && !tags.includes(t)) onChange([...tags, t]); setV(""); };
  return (
    <div className="tags">
      {tags.map((t) => <span key={t} className="tag">{t}<button aria-label={`Remove tag ${t}`} onClick={() => onChange(tags.filter((x) => x !== t))}><Icon name="x" size={11} /></button></span>)}
      <input aria-label="Add a tag" placeholder={tags.length ? "+ tag" : "+ add a tag"} value={v} onChange={(e) => setV(e.target.value)} onBlur={add}
        onKeyDown={(e) => { if (e.key === "Enter" || e.key === ",") { e.preventDefault(); add(); } else if (e.key === "Backspace" && !v && tags.length) onChange(tags.slice(0, -1)); }} />
    </div>
  );
}

const show = (v: unknown) => (typeof v === "string" ? v : JSON.stringify(v));
const read = (s: string): unknown => { try { const x = JSON.parse(s); return typeof x === "string" ? s : x; } catch { return s; } };

function AnswerEditor({ expect, json, onChange }: { expect: Record<string, unknown>; json: boolean; onChange: (e: Record<string, unknown>) => void }) {
  const mode = "contains" in expect ? "contains" : "fields";
  const rows = Object.entries(expect);
  const set = (i: number, k: string, v: unknown) => onChange(Object.fromEntries(rows.map((r, j) => (j === i ? [k, v] : r))));
  return (
    <div className="stack" style={{ gap: 10 }}>
      <div className="seg" role="group" aria-label="How the answer is checked">
        <button aria-pressed={mode === "contains"} onClick={() => mode !== "contains" && onChange({ contains: "" })}>Answer contains</button>
        <button aria-pressed={mode === "fields"} onClick={() => mode !== "fields" && onChange({})}>JSON fields equal</button>
      </div>
      {mode === "contains" ? (
        <input className="field" aria-label="Text the answer must contain" value={String(expect.contains ?? "")} placeholder="Text the answer must contain"
          onChange={(e) => onChange({ contains: e.target.value })} />
      ) : (
        <div className="stack" style={{ gap: 6 }}>
          {rows.map(([k, v], i) => (
            <div key={i} className="frow">
              <input className="field mono" aria-label="Field" value={k} placeholder="field.path" onChange={(e) => set(i, e.target.value, v)} />
              <span className="muted">=</span>
              <input className="field mono" aria-label={`Value of ${k}`} value={show(v)} placeholder="value" onChange={(e) => set(i, k, read(e.target.value))} />
              <button className="btn quiet icon" aria-label={`Remove ${k}`} onClick={() => onChange(Object.fromEntries(rows.filter((_, j) => j !== i)))}><Icon name="x" size={13} /></button>
            </div>
          ))}
          <button className="btn quiet" style={{ alignSelf: "flex-start" }} onClick={() => onChange({ ...expect, [`field${rows.length ? rows.length + 1 : ""}`]: "" })}>
            <Icon name="plus" size={13} />Add a field</button>
          {json && rows.length === 0 && <span className="small muted">With no fields, any valid JSON answer passes.</span>}
        </div>
      )}
    </div>
  );
}

function Route({ on, onPick, logo, title, tag, text, env, ok, disabled }: {
  on: boolean; onPick: () => void; logo: string; title: string; tag?: string; text: string; env?: string; ok: boolean; disabled?: boolean;
}) {
  return (
    <button role="radio" aria-checked={on} className={`route ${on ? "on" : ""}`} onClick={onPick} disabled={disabled}>
      <Logo name={logo} size={34} />
      <span className="stack" style={{ gap: 4, minWidth: 0 }}>
        <span className="row" style={{ gap: 8 }}><b>{title}</b>{tag && <span className="badge accent">{tag}</span>}</span>
        <span className="small muted">{text}</span>
        {env && <span className={`keypill ${ok ? "ok" : "miss"}`}><Icon name={ok ? "check" : "key"} size={12} /><span className="mono">{env}</span>{ok ? "set" : "not set"}</span>}
      </span>
      <span className="route-radio" aria-hidden="true" />
    </button>
  );
}

