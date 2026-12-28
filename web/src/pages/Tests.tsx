import { useEffect, useMemo, useState, type ReactNode } from "react";
import { api, callText, type Call, type Draft, type DraftCase, type ExpectedCalls, type Frontier, type Keys, type Lab, type Preview, type Tool, type ToolInput } from "../api";
import ModelPicker from "../ModelPicker";
import { Bar, Icon, Logo, Spinner } from "../ui";

/** Labs and OpenRouter spell versions differently: claude-sonnet-4-5 and claude-sonnet-4.5. */
const dash = (s: string) => s.toLowerCase().replace(/\./g, "-");

type Props = { root: string; call: Call; demo: boolean; onSaved: (workload: string) => void };

export default function Tests({ root, call, demo, onSaved }: Props) {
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
  const [way, setWay] = useState<"ai" | "own">("ai");
  const [blank, setBlank] = useState<Draft | null>(null);  // the untouched blank start, to know if anything was typed
  const [leaving, setLeaving] = useState(false);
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

  const start = async () => {
    setBusy(true); setError(null);
    try { const d = await api<Draft>("/api/tests/blank", { path: root, call: id }); setBlank(d); setDraft(d); }
    catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  };

  const restart = () => { setDraft(null); setBlank(null); setLeaving(false); setError(null); };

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
      await api("/api/tests/save", { path: root, workload: id, draft: { ...draft, cases: ready, sources }, calls_per_day: perDay,
        current: { model: cur.model, name: cur.name, input_per_mtok: cur.input_per_mtok, output_per_mtok: cur.output_per_mtok,
          direct: direct && lab ? { provider: lab.id, model: native } : null } });
      onSaved(id);
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  };

  // Every test sends the same inputs, so one named in the message after a test was written is filled in empty.
  const names = draft ? [...new Set([...draft.inputs, ...(draft.request.copied ? [] : placeholders(draft.user))])] : [];
  const ready = draft ? draft.cases.map((c) => ({ ...c, input: Object.fromEntries(names.map((n) => [n, c.input[n] ?? ""])) })) : [];
  const undone = ready.map((c) => [c, unfinished(c, draft?.request.tools)] as const).filter(([, why]) => why);
  const noKey = !!keys && !keys.OPENROUTER_API_KEY;
  const blocked = !draft ? null : !current ? "Choose your current model first"
    : direct && !native ? "Enter the model name your app sends"
    : keys && !keys[direct ? keyEnv : "OPENROUTER_API_KEY"] ? `Set ${direct ? keyEnv : "OPENROUTER_API_KEY"} first`
    : !draft.user.trim() ? "Write your app's message first"
    : draft.cases.length === 0 ? "Add a test first"
    : undone.length === 1 ? `${undone[0][0].id} has ${undone[0][1]}` : undone.length ? `${undone.length} tests aren't finished` : null;

  // A blank start opens on the tests, since there is nothing else to check first.
  const tests = draft && (
    <>
      <PromptCard draft={draft} setDraft={setDraft} />
      <TestEditor draft={draft} setDraft={setDraft} onMore={more} drafting={drafting} />
    </>
  );

  return (
    <>
      <Bar crumb={<><span>Tests</span><Icon name="chev" size={12} /><b>{id}</b></>}>
        {draft && blocked && <span className="small muted">{blocked}</span>}
        {draft && <button className="btn accent" onClick={save} disabled={busy || !!blocked} title={blocked ?? undefined}>Approve {draft.cases.length} test{draft.cases.length === 1 ? "" : "s"}<Icon name="arrow" /></button>}
      </Bar>
      <div className="content">
        <section className="intro"><div className="stack">
          <h1>{!draft ? "How do you want to write your tests?" : draft.origin === "own" ? "Write your tests" : "Check your tests"}</h1>
          <p className="lede">{!draft ? <>Each test is an example input for <b>{id}</b> and the right answer to it.</>
            : draft.origin === "own" ? "Give each test an input and the right answer. Every model gets all of them."
            : "Every model gets these. Fix any wrong answers, add the cases you worry about, then approve."}</p>
        </div>
          {draft && (leaving
            ? <div className="row small" role="alert" style={{ gap: 8 }}><span>This discards your tests.</span>
                <button className="btn ghost" onClick={() => setLeaving(false)}>Keep them</button><button className="btn danger" onClick={restart}>Discard</button></div>
            : <button className="btn ghost" disabled={busy || drafting} onClick={() => (draft === blank ? restart() : setLeaving(true))}><Icon name="refresh" size={14} />Start over</button>)}
        </section>
        {error && <p className="problem" role="alert">{error}</p>}

        {!draft && (
          <>
            <div className="routes ways" role="radiogroup" aria-label="How to write your tests">
              <Route on={way === "ai"} onPick={() => !busy && setWay("ai")} mark={<Logo name="Mistral" size={34} />} title="Draft them with AI" tag="Recommended"
                text="Mistral 5 Nano reads the code around your call and drafts 10 tests for you to check. Usually under 1 cent."
                env="OPENROUTER_API_KEY" ok={!noKey} />
              <Route on={way === "own"} onPick={() => !busy && setWay("own")} mark={<span className="way-pen"><Icon name="pen" size={18} /></span>} title="Write your own"
                text="Start with a blank test and fill in examples you already know the answer to. Nothing is sent." />
            </div>

            {way === "own" ? (
              <section className="panel" key="own">
                <div className="ph"><div className="stack"><h2>What you fill in</h2><p>Add as many tests as you like. About 10 is a good start.</p></div></div>
                <div className="pb"><dl className="dl">
                  <dt>Input</dt><dd>A real example of what your app sends</dd>
                  <dt>Right answer</dt><dd>{call.request.tools ? "The tool it must call, one it must not, or an answer without a tool" : "Text the answer must contain, or the JSON fields it must have"}</dd>
                  <dt>Critical</dt><dd>Turn this on for mistakes you can't afford. One miss rules a model out.</dd>
                </dl></div>
                <div className="pf"><span className="small muted">Everything stays on this machine at this step.</span>
                  <button className="btn accent" onClick={start} disabled={busy}>{busy ? <><Spinner />Opening</> : <>Start with a blank test<Icon name="arrow" /></>}</button></div>
              </section>
            ) : preview && (
              <section className="panel" key="ai">
                <div className="ph"><div className="stack"><h2>What will be sent</h2><p>Nothing leaves this machine until you press the button.</p></div></div>
                <div className="pb stack" style={{ gap: 16 }}>
                  <dl className="dl">
                    <dt>Sent to</dt><dd>{demo ? "Nowhere. In demo mode the tests are made up." : <>OpenRouter, for <span className="mono">{preview.model}</span></>}</dd>
                    <dt>Files</dt><dd className="mono">{preview.files.join(", ")}</dd>
                    <dt>Size</dt><dd>{preview.characters.toLocaleString()} characters, about {Math.ceil(preview.characters / 4).toLocaleString()} tokens</dd>
                    <dt>Privacy</dt><dd>Only hosts that OpenRouter lists as not collecting your data</dd>
                  </dl>
                  {showSent && (
                    <>
                      <div className="stack" style={{ gap: 6 }}><span className="small muted">settings</span><pre className="answer">{JSON.stringify(preview.settings, null, 2)}</pre></div>
                      {preview.messages.map((m) => (
                        <div key={m.role} className="stack" style={{ gap: 6 }}><span className="small muted">{m.role}</span><pre className="answer">{m.content}</pre></div>
                      ))}
                    </>
                  )}
                  {noKey && <p className="small muted">To draft with AI, run <span className="mono">export OPENROUTER_API_KEY=…</span> in the terminal that starts Observatory, then restart it.</p>}
                </div>
                <div className="pf">
                  <button className="btn quiet" onClick={() => setShowSent((s) => !s)}>{showSent ? "Hide" : "Show"} exactly what is sent</button>
                  <button className="btn accent" onClick={run} disabled={busy || noKey}>{busy ? <><Spinner />Drafting, this can take a few minutes</> : <><Icon name="spark" />Send and draft tests</>}</button>
                </div>
              </section>
            )}
          </>
        )}

        {draft && (
          <>
            {draft.origin === "own" && tests}
            <section className="panel">
              <div className="ph">
                <div className="stack"><h2>Your current model</h2><p>The one to beat: it takes every test too. Your code names <span className="mono">{call.workload.call.model.value}</span>.</p></div>
                <label className="row small muted" style={{ gap: 8 }}>{draft.request.tools ? "First steps per day" : "Calls per day"}
                  <input className="field num" type="number" min={1} value={perDay} onChange={(e) => setPerDay(Number(e.target.value))} style={{ width: 110 }} /></label>
              </div>
              <div className="pb"><ModelPicker models={frontier} value={current} onChange={setCurrent} hints={hints} /></div>
              {picked && (
                <div className="pb route-sec">
                  <span className="te-h">How to call it</span>
                  <div className="routes" role="radiogroup" aria-label="How to call your current model">
                    <Route on={direct} disabled={!lab} onPick={() => setRoute("direct")} mark={<Logo name={picked.provider} size={34} />}
                      title={lab ? `${lab.name} API` : `${picked.provider} API`} tag={lab ? "Recommended" : undefined}
                      text={lab ? "Straight to the lab, as your app calls it, so speed and behaviour match."
                        : `${picked.provider} has no API of its own that Observatory can call. Use OpenRouter.`}
                      env={lab?.key_env} ok={!!lab && !!keys?.[lab.key_env]} />
                    <Route on={!direct} onPick={() => setRoute("openrouter")} mark={<Logo name="OpenRouter" size={34} />} title="OpenRouter"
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

            {draft.origin !== "own" && tests}
            <p className="small muted">Approved tests are saved in <span className="mono">.observatory/</span> in your project.</p>
          </>
        )}
      </div>
    </>
  );
}

// --- the request every test sends: read from the app's code, or marked as a reconstruction ------

const toolSetting = (k: string, v: unknown) => {
  if (k === "parallel_tool_calls") return v ? "several tools at once" : "one tool at a time";
  const name = (v as { function?: { name?: string } })?.function?.name;
  return name ? `must call ${name}` : v === "required" ? "must call a tool" : v === "none" ? "may not call tools" : "may call tools";
};

function PromptCard({ draft, setDraft }: { draft: Draft; setDraft: (d: Draft) => void }) {
  const r = draft.request;
  const [open, setOpen] = useState(!r.copied);
  const literal = (t: string) => t.replace(/\{\{/g, "{").replace(/\}\}/g, "}");
  const fill = (t: string) => t.split(/(\{\{|\}\}|\{\w+\})/g).map((p, i) => /^\{\w+\}$/.test(p) ? <span key={i} className="ph-pill">{p.slice(1, -1)}</span> : literal(p));
  const settings = [...Object.entries(r.settings).map(([k, v]) => k === "response_format" ? `answer format: ${(v as { type?: string }).type ?? "set"}` : k === "tool_choice" || k === "parallel_tool_calls" ? toolSetting(k, v) : `${k} ${v}`),
    ...(r.max_tokens ? [`max ${r.max_tokens} tokens`] : [])];
  return (
    <section className="panel">
      <div className="ph">
        <div className="stack"><h2>{r.copied || draft.origin === "own" ? "Your app's prompt" : "Reconstructed prompt"}</h2>
          <p>{r.copied ? <>Read from <span className="mono">{r.files.join(", ")}</span>. Every model gets exactly this.</> : draft.origin === "own" ? "Observatory couldn't read all of it from your code. Paste it here." : "Check it against your app, and correct it here."}</p></div>
        {r.copied && <button className="btn ghost" onClick={() => setOpen((o) => !o)} aria-expanded={open}>{open ? "Hide" : "Show"}</button>}
      </div>
      <div className="pb stack" style={{ gap: 14 }}>
        {!r.copied && draft.origin !== "own" && <div className="callout warn"><Icon name="warn" /><span><b>This is a guess, not your app's prompt.</b> Observatory couldn't read all of it from the code, so an AI model filled it in.</span></div>}
        {r.not_copied.length > 0 && <div className="callout warn"><Icon name="info" /><span><b>Not copied:</b> {r.not_copied.join("; ")}.</span></div>}
        <div className="row small" style={{ gap: 6 }}><span className="muted">Settings</span>
          {settings.length ? settings.map((s) => <span key={s} className="badge outline">{s}</span>) : <span className="muted">none found, so each model uses its defaults</span>}</div>
        {!!r.tools?.length && <div className="row small" style={{ gap: 6 }}><span className="muted">Tools</span>{r.tools.map((t) => <span key={t.function.name} className="badge outline mono" title={t.function.description}>{t.function.name}</span>)}
          <span className="muted">Observatory never runs them.</span></div>}
        {draft.json_output && (
          <label className="switch on-accent">
            <input type="checkbox" checked={r.parsing.code_fence} onChange={(e) => setDraft({ ...draft, request: { ...r, parsing: { ...r.parsing, code_fence: e.target.checked } } })} />
            <span className="track" aria-hidden="true" />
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
                <textarea className="field mono" rows={8} value={draft[role]} placeholder={role === "user" ? "The message your app sends. Put each input in {braces}, like {ticket}." : "Leave empty if your app sends none."}
                  onChange={(e) => setDraft({ ...draft, [role]: e.target.value, ...(role === "user" ? { inputs: placeholders(e.target.value) } : {}) })} /></label>
            ))}
          </div>
        ))}
      </div>
    </section>
  );
}

// --- the test editor: a filterable list on the left, one test at a time on the right ---------

const CRITICAL = "\u0000critical";

/** The {names} in a message, which are the inputs each test fills in. Doubled braces are literal. */
const placeholders = (t: string) => [...new Set([...t.replace(/\{\{|\}\}/g, "").matchAll(/\{(\w+)\}/g)].map((m) => m[1]))];

/** What a test still needs before it can be approved, in the same words the server uses. */
function unfinished(c: DraftCase, tools?: Tool[] | null): string | null {
  const given = Object.values(c.input);
  if (given.length && !given.some((v) => v.trim())) return "no input";
  if (tools?.length && c.calls) {
    const { must, never, none } = c.calls;
    const named = [...(must?.name ? [must.name] : []), ...never];
    if (named.some((n) => !tools.some((t) => t.function.name === n))) return "a tool your app doesn't have";
    if (must?.name) {
      const takes = inputsOf(tools, must.name);
      const bad = Object.entries(must.arguments).find(([k, v]) => !(k in takes) || !fits(takes[k], v));
      return !bad ? null : bad[0] in takes ? `a wrong value for ${bad[0]}` : `a value for ${bad[0]}, which ${must.name} doesn't take`;
    }
    if (never.length) return null;
    if (!none) return "no right answer";
    if (!Object.keys(c.expect).length) return null;
  }
  const keys = Object.keys(c.expect);
  if (!keys.length || keys.some((k) => !k.trim()) || ("contains" in c.expect && !String(c.expect.contains ?? "").trim())) return "no right answer";
  return null;
}

function answerLine(c: DraftCase): string {
  if (c.calls?.must?.name) return callText(c.calls.must.name, c.calls.must.arguments) + (c.calls.never.length ? `, not ${c.calls.never.join(" or ")}` : "");
  if (c.calls?.never.length) return `doesn't call ${c.calls.never.join(" or ")}`;
  if (c.calls?.none && !Object.keys(c.expect).length) return "answers without a tool";
  if ("contains" in c.expect) return `${c.calls?.none ? "no tool, " : ""}contains “${String(c.expect.contains ?? "")}”`;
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
    let n = cases.length + 1;
    while (cases.some((x) => x.id === `test-${n}`)) n++;
    const c: DraftCase = { id: `test-${n}`, tags: filter && filter !== CRITICAL ? [filter] : [], why: "", critical: filter === CRITICAL,
      input: Object.fromEntries(draft.inputs.map((k) => [k, ""])), expect: draft.json_output || draft.request.tools ? {} : { contains: "" },
      ...(draft.request.tools ? { calls: { must: null, never: [], none: false } } : {}) };
    setDraft({ ...draft, cases: [...cases, c] }); setSel(cases.length);
  };
  const step = (d: number) => { const n = visible[at + d]; if (n) setSel(n[1]); };

  return (
    <section className="panel">
      <div className="ph">
        <div className="stack"><h2>{cases.length} test{cases.length === 1 ? "" : "s"}</h2><p>Answers are checked by fixed rules, never by a model.</p></div>
        <div className="row" style={{ gap: 8 }}>
          <button className="btn ghost" onClick={add}><Icon name="plus" size={14} />Write one</button>
          {draft.origin !== "own" && <button className="btn ghost" onClick={() => onMore(5)} disabled={drafting}>{drafting ? <><Spinner />Drafting 5 more</> : <><Icon name="spark" size={14} />Draft 5 more</>}</button>}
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
            const todo = unfinished(c, draft.request.tools), ok = !todo;
            return (
              <button key={i} role="option" aria-selected={cur?.[1] === i} className={`trow ${cur?.[1] === i ? "on" : ""}`} onClick={() => setSel(i)}>
                <span className="tn num">{String(n + 1).padStart(2, "0")}</span>
                <span className="stack" style={{ gap: 3, minWidth: 0 }}>
                  <span className="row" style={{ gap: 6, flexWrap: "nowrap" }}><b className="tid">{c.id}</b>{c.critical && <span className="cdot" title="Critical" />}</span>
                  <span className={`tans mono ${ok ? "" : "bad"}`}>{ok ? `→ ${answerLine(c)}` : `! ${todo} yet`}</span>
                </span>
              </button>
            );
          })}
          {visible.length === 0 && <p className="small muted" style={{ padding: 16 }}>No tests here.</p>}
        </div>
        {cur ? <CaseEditor key={cur[1]} c={cur[0]} inputs={draft.inputs} tools={draft.request.tools} json={draft.json_output} pos={`${at + 1} of ${visible.length}`}
          onPrev={at > 0 ? () => step(-1) : undefined} onNext={at < visible.length - 1 ? () => step(1) : undefined}
          onChange={(c) => update(cur[1], c)} /> : <div className="te-edit muted">Add a test to start.</div>}
      </div>
    </section>
  );
}

function CaseEditor({ c, inputs, tools, json, pos, onPrev, onNext, onChange }: {
  c: DraftCase; inputs: string[]; tools?: Tool[] | null; json: boolean; pos: string; onPrev?: () => void; onNext?: () => void; onChange: (c: DraftCase | null) => void;
}) {
  const keys = inputs.length ? inputs : Object.keys(c.input);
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
        {keys.length === 0 && <span className="small muted">Your message has no {"{inputs}"} yet, so every test would send the same thing.</span>}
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
        {tools?.length ? <CallsEditor c={c} tools={tools} json={json} onChange={onChange} />
          : <AnswerEditor expect={c.expect} onChange={(expect) => onChange({ ...c, expect })} />}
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

// --- the right answer for a call with tools: a tool it must call, ones it must not, or neither --

const inputsOf = (tools: Tool[], name: string) => tools.find((t) => t.function.name === name)?.function.parameters?.properties ?? {};
const kindOf = (x: ToolInput) => { const t = [x.type ?? "any"].flat().filter((k) => k !== "null"); return t.length === 1 ? t[0] : "any"; };
/** Whether a value typed here is one the tool takes. The server checks it in full. */
const fits = (x: ToolInput, v: unknown) => { const k = kindOf(x); return k === "number" ? typeof v === "number" : k === "integer" ? Number.isInteger(v) : k === "boolean" ? typeof v === "boolean" : true; };
const NO_CALLS: ExpectedCalls = { must: null, never: [], none: false };

function CallsEditor({ c, tools, json, onChange }: { c: DraftCase; tools: Tool[]; json: boolean; onChange: (c: DraftCase) => void }) {
  const calls = c.calls ?? NO_CALLS;
  const [mode, setMode] = useState<"must" | "never" | "none">(calls.none ? "none" : calls.never.length && !calls.must ? "never" : "must");
  const set = (next: Partial<ExpectedCalls>, expect = c.expect) => onChange({ ...c, expect, calls: { ...calls, ...next } });
  const pick = (m: typeof mode) => { if (m !== mode) { setMode(m); set({ must: null, never: m === "none" ? [] : calls.never, none: m === "none" }, {}); } };
  const name = calls.must?.name ?? "", args = calls.must?.arguments ?? {}, takes = Object.entries(inputsOf(tools, name));
  const others = tools.map((t) => t.function.name).filter((n) => mode === "never" || n !== name);
  return (
    <div className="stack" style={{ gap: 12 }}>
      <div className="seg" role="group" aria-label="What the model should do">
        {([["must", "Calls a tool"], ["never", "Must not call"], ["none", "Answers without a tool"]] as const).map(([m, label]) => <button key={m} aria-pressed={mode === m} onClick={() => pick(m)}>{label}</button>)}
      </div>
      {mode === "must" && (
        <>
          <select className="field mono" aria-label="Tool it must call" value={name} onChange={(e) => set({ must: { name: e.target.value, arguments: {} }, never: calls.never.filter((n) => n !== e.target.value) })}>
            <option value="" disabled>Choose a tool</option>
            {name && !tools.some((t) => t.function.name === name) && <option value={name}>{name} (not one of your tools)</option>}
            {tools.map((t) => <option key={t.function.name} value={t.function.name}>{t.function.name}</option>)}
          </select>
          {takes.map(([k, x]) => (
            <ArgField key={`${name}.${k}`} name={k} input={x} value={args[k]}
              onChange={(v) => set({ must: { name, arguments: Object.fromEntries([...Object.entries(args).filter(([n]) => n !== k), ...(v === undefined ? [] : [[k, v]])]) } })} />
          ))}
          {Object.keys(args).filter((k) => !(k in inputsOf(tools, name))).map((k) => (
            <span key={k} className="small muted row" style={{ gap: 6 }}><span className="mono">{k}</span> isn't something this tool takes.
              <button className="btn quiet" onClick={() => set({ must: { name, arguments: Object.fromEntries(Object.entries(args).filter(([n]) => n !== k)) } })}>Remove</button></span>
          ))}
          {takes.length > 0 && <span className="small muted">Fill in only the values that must be exact. Leave free text, like a reason, empty.</span>}
        </>
      )}
      {mode === "none" && (json ? <AnswerEditor expect={c.expect} onChange={(expect) => set({}, expect)} /> : (
        <input className="field" aria-label="Text the answer must contain" value={String(c.expect.contains ?? "")} placeholder="Text the answer must contain (optional)"
          onChange={(e) => set({}, e.target.value ? { contains: e.target.value } : {})} />
      ))}
      {mode !== "none" && others.length > 0 && (mode === "never" || name) && (
        <div className="row tool-picks" role="group" aria-label="Tools it must not call">
          <span className="small muted">{mode === "must" ? "And must not call" : "Any of these is a mistake"}</span>
          {others.map((n) => <button key={n} className="mono" aria-pressed={calls.never.includes(n)} onClick={() => set({ never: calls.never.includes(n) ? calls.never.filter((x) => x !== n) : [...calls.never, n] })}>{calls.never.includes(n) && <Icon name="x" size={11} />}{n}</button>)}
        </div>
      )}
    </div>
  );
}

/** One value the tool takes. Empty means any value is fine. */
function ArgField({ name, input, value, onChange }: { name: string; input: ToolInput; value: unknown; onChange: (v: unknown) => void }) {
  const kind = kindOf(input);
  const [text, setText] = useState(value === undefined ? "" : show(value)); // what was typed, so "12." can become "12.5"
  const options = input.enum ?? (kind === "boolean" ? [true, false] : null);
  const type = (s: string) => {
    setText(s);
    const n = Number(s);
    onChange(!s.trim() ? undefined : kind === "string" ? s : kind === "number" || kind === "integer" ? (Number.isFinite(n) ? n : s) : read(s));
  };
  return (
    <label className="kv"><span className="mono" title={input.description}>{name}</span>
      {options ? (
        <select className="field mono" value={value === undefined ? "" : JSON.stringify(value)} onChange={(e) => onChange(e.target.value ? JSON.parse(e.target.value) : undefined)}>
          <option value="">Any value</option>{options.map((o) => <option key={JSON.stringify(o)} value={JSON.stringify(o)}>{show(o)}</option>)}
        </select>
      ) : <input className="field mono" value={text} placeholder="Any value" inputMode={kind === "number" || kind === "integer" ? "decimal" : undefined} onChange={(e) => type(e.target.value)} />}
    </label>
  );
}

function AnswerEditor({ expect, onChange }: { expect: Record<string, unknown>; onChange: (e: Record<string, unknown>) => void }) {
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
          <button className="btn quiet" style={{ alignSelf: "flex-start" }} onClick={() => onChange({ ...expect, "": "" })} disabled={"" in expect}>
            <Icon name="plus" size={13} />Add a field</button>
          {rows.length === 0 && <span className="small muted">Add the fields a right answer must have.</span>}
        </div>
      )}
    </div>
  );
}

function Route({ on, onPick, mark, title, tag, text, env, ok, disabled }: {
  on: boolean; onPick: () => void; mark: ReactNode; title: string; tag?: string; text: string; env?: string; ok?: boolean; disabled?: boolean;
}) {
  return (
    <button role="radio" aria-checked={on} className={`route ${on ? "on" : ""}`} onClick={onPick} disabled={disabled}>
      {mark}
      <span className="stack" style={{ gap: 4, minWidth: 0 }}>
        <span className="row" style={{ gap: 8 }}><b>{title}</b>{tag && <span className="badge accent">{tag}</span>}</span>
        <span className="small muted">{text}</span>
        {env && <span className={`keypill ${ok ? "ok" : "miss"}`}><Icon name={ok ? "check" : "key"} size={12} /><span className="mono">{env}</span>{ok ? "set" : "not set"}</span>}
      </span>
      <span className="route-radio" aria-hidden="true" />
    </button>
  );
}

