import { Fragment, type ReactNode, useCallback, useEffect, useState } from "react";
import { api, callText, q, type Assessment as A, type Cell, type ModelResult, type Out, type RunStatus, secs, times, type TimeSplit, usd } from "../api";
import Method from "../Method";
import { Bar, Icon, Logo, Mark, OUTCOME, Spinner, Tile } from "../ui";

const VERDICT = { replace: ["Match", "accent"], close: ["Match", "accent"], not_yet: ["Not ready", "bad"], unclear: ["No verdict", "none"] } as const;
const RANK = { replace: 0, close: 1, not_yet: 2, unclear: 2 } as const;
/** Yours first, then the best verdict, then the most tests right. The same order everywhere on the page. */
const ordered = (models: ModelResult[]) => [...models].sort((x, y) => Number(y.current) - Number(x.current)
  || RANK[x.verdict ?? "unclear"] - RANK[y.verdict ?? "unclear"] || y.passed - x.passed);
type Filter = "all" | "differ" | "critical";
type Jump = (test: string) => void;

export default function Assessment({ root, runId, onGo }: { root: string; runId: string; onGo: (step: number) => void }) {
  const [a, setA] = useState<A | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [method, setMethod] = useState(false);
  const [open, setOpen] = useState(-1); // none chosen yet: the first in the list
  const [filter, setFilter] = useState<Filter>("all");

  const load = useCallback(() => api<A>(`/api/assessment/${runId}?${q({ path: root })}`).then((x) => setA({ ...x, models: ordered(x.models) })).catch((e) => setError(e.message)), [root, runId]);
  useEffect(() => { load(); }, [load]);

  if (!a) return (<><Bar crumb={<b>Assessment</b>} /><div className="content">{error ? <p className="problem" role="alert">{error}</p> : <p className="row muted"><Spinner />Grading the answers</p>}</div></>);

  const cur = a.models.find((m) => m.current)!;
  const best = a.models.find((m) => m.id === a.best);
  const jump: Jump = (test) => {
    setFilter("all");
    setOpen(Math.max(0, a.tests.findIndex((t) => t.id === test)));
    document.getElementById("every-test")?.scrollIntoView({ behavior: "smooth" });
  };
  const critCount = a.tests.filter((t) => t.critical).length;

  return (
    <>
      <Bar crumb={<><span>Assessment</span><Icon name="chev" size={12} /><b>{a.workload}</b><span className="faint">· {a.tests.length} tests{a.offline && " · made-up answers"}</span></>}>
        <button className="btn ghost" onClick={() => setMethod(true)}><Icon name="info" size={14} />How grading works</button>
      </Bar>
      <Method open={method} onClose={() => setMethod(false)} start="grades" />
      <div className="content">
        {a.fidelity && (
          <div className="callout warn"><Icon name="info" size={18} />
            <div className="stack" style={{ gap: 2 }}><b>Not exactly your app's call</b><span>{a.fidelity}</span></div></div>
        )}

        {a.old_tests && (
          <div className="callout warn"><Icon name="info" size={18} />
            <div className="stack" style={{ gap: 2 }}><b>An older run</b><span>{a.old_tests} Run it again for a result that won't change.</span></div></div>
        )}

        {a.first_step && (
          <div className="callout info"><Icon name="info" size={18} />
            <div className="stack" style={{ gap: 2 }}><b>First step only</b><span>These tests check each model's first reply, before any tool has run. What your app does after that wasn't tested.</span></div></div>
        )}

        <section className="night verdict">
          <div className="v-main">
            <div className="v-say">
              <h1>{a.headline}</h1>
              <p className="lede">{a.subline}</p>
              <button className="btn on-night" onClick={() => document.getElementById("next")?.scrollIntoView({ behavior: "smooth" })}>{a.switch ? "Try this call" : "What to do next"}<Icon name="arrow" size={14} /></button>
            </div>
            {best && <Swap a={a} best={best} cur={cur} jump={jump} />}
          </div>
        </section>

        {a.models.length > 1 && (
          <section className="stack" style={{ gap: 14 }}>
            <div className="sec-h"><h2>Side by side</h2><p>{a.out.length ? "The finalists took every test." : "Every model took the same tests."} Red marks where one falls behind yours.</p>
              {a.brought_back.map((b) => <p key={b.id}><b>{b.name}</b> is here because you chose it. The tryout had put it out: {b.why.charAt(0).toLowerCase() + b.why.slice(1)}.</p>)}</div>
            <Compare a={a} cur={cur} critCount={critCount} />
          </section>
        )}

        {a.out.length > 0 && <WentOut a={a} root={root} onDone={load} />}

        {a.models.length > 1 && <Timing models={a.models} note={a.speed_note} />}

        <EveryTest a={a} open={open} setOpen={setOpen} filter={filter} setFilter={setFilter} />

        <Next a={a} onGo={onGo} jump={jump} />
      </div>
    </>
  );
}

/** The models that went no further than the tryout. Three tests can be bad luck, so any of them can take the rest. */
function WentOut({ a, root, onDone }: { a: A; root: string; onDone: () => Promise<unknown> }) {
  const [going, setGoing] = useState<string | null>(null);
  const [left, setLeft] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);

  const give = async (o: Out) => {
    setGoing(o.id); setLeft(o.rest_calls); setError(null);
    try {
      await api(`/api/run/${a.run_id}/full`, { path: root, model: o.id });
      for (;;) {
        const s = await api<RunStatus>(`/api/run/${a.run_id}?${q({ path: root })}`);
        setLeft(Math.max(0, (s.planned ?? 0) - s.finished));
        if (s.error) throw new Error(s.error);
        if (s.done) break;
        await new Promise((r) => setTimeout(r, 700));
      }
      await onDone();
    } catch (e) { setError((e as Error).message); }
    finally { setGoing(null); }
  };

  return (
    <section className="panel outs">
      <div className="ph"><div className="stack"><h2>Out in the tryout</h2><p>These took {a.tryout.length} tests and went no further. Three tests can be bad luck, so you can give any of them the rest.</p></div></div>
      {error && <p className="problem" role="alert" style={{ margin: 16 }}>{error}</p>}
      {a.out.map((o) => {
        const cells = a.tryout.map((t) => [t, a.grid[o.id]?.[t]] as const);
        const wrong = cells.filter(([, c]) => c && c.kind !== "pass");
        return (
          <details key={o.id}>
            <summary>
              <span className="o-name"><Logo name={o.name} size={22} />{o.name}</span>
              <span className="o-marks" role="img" aria-label={`${o.passed} of ${o.total} right`}>{cells.map(([t, c]) => <Mark key={t} kind={c?.kind ?? "missing"} size={18} />)}</span>
              <span className="o-why">{o.why}</span>
              <Icon name="chev" size={16} />
            </summary>
            <div className="o-body">
              {wrong.length > 0 && (
                <ul>
                  {wrong.map(([t, c]) => (
                    <li key={t}><Mark kind={c!.kind} size={18} />
                      <div><b>{t}</b> <span className="muted">· {t === o.test ? "critical, " : ""}{(OUTCOME[c!.kind] ?? c!.kind).toLowerCase()}</span>
                        <span className="excerpt">{c!.calls?.length ? c!.calls.map((x) => callText(x.name, x.arguments)).join(", ") : c!.answer || "(no answer)"}</span></div></li>
                  ))}
                </ul>
              )}
              {o.rest_calls > 0 && (
                <span className="row">
                  <button className="btn ghost" disabled={going !== null} onClick={() => give(o)}>{going === o.id ? <><Spinner />{left ? `${left} to go` : "Grading"}</> : "Give it the full test"}</button>
                  <span className="muted">{o.rest_calls} more calls{a.models.length === 1 ? ", half of them to your model" : ""}{o.rest_usd > 0 ? `, at most ${usd(o.rest_usd)}` : ""}</span>
                </span>
              )}
            </div>
          </details>
        );
      })}
    </section>
  );
}

/** The one next step. For a match it is the call itself, ready to paste. */
function Next({ a, onGo, jump }: { a: A; onGo: (step: number) => void; jump: Jump }) {
  const step = a.next, s = a.switch;
  const cur = a.models.find((m) => m.current)!;
  const best = a.models.find((m) => m.id === a.best);
  if (step.action !== "copy" || !s) {
    const failed = best?.broken?.[0] ?? a.tests.find((t) => a.grid[cur.id]?.[t.id]?.kind !== "pass")?.id ?? a.tests[0].id;
    const [label, go] = step.action === "models" ? ["Pick open models", () => onGo(2)] as const : ["Open the first one", () => jump(failed)] as const;
    return (
      <section className="panel nx" id="next">
        <div className="nx-say"><h2>{step.title}</h2><p>{step.text}</p><button className="btn" onClick={go}>{label}<Icon name="arrow" size={14} /></button></div>
      </section>
    );
  }
  const via = s.base_url?.includes("openrouter") ? "OpenRouter" : s.host;
  const facts: [string, ReactNode][] = [
    ...(s.where.length ? [["Replaces", s.where.map((w) => <code key={w}>{w}</code>)] as [string, ReactNode]] : []),
    ...(via ? [["Runs on", s.host && s.host !== via ? `${s.host}, through ${via}` : via] as [string, ReactNode]] : []),
    ...(s.key_env ? [["Needs", <><code>{s.key_env}</code> and the <code>openai</code> library</>] as [string, ReactNode]] : []),
    ...(step.read.length ? [["Read first", <span className="nx-read">{step.read.map((id) => <button key={id} onClick={() => jump(id)}>{id}<Icon name="arrow" size={12} /></button>)}
      <small>{step.read.length === 1 ? "The one test" : "The tests"} {cur.name} got right and {s.name} didn't.</small></span>] as [string, ReactNode]] : []),
  ];
  return (
    <section className={`panel nx ${s.code ? "with-code" : ""}`} id="next">
      <div className="nx-say">
        <h2>{step.title}</h2><p>{step.text}</p>
        <dl>{facts.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
      </div>
      {s.code && (
        <figure className="nx-code">
          <figcaption><span>{s.language === "typescript" ? "TypeScript" : "Python"}, with the settings the tests used</span><Copy text={s.code} /></figcaption>
          <pre tabIndex={0}><code>{paint(s.code)}</code></pre>
        </figure>
      )}
    </section>
  );
}

/** Just enough colour to read code by: text in quotes, and comments. */
const paint = (code: string) => code.split(/("(?:[^"\\]|\\.)*"|(?:#|\/\/).*)/).map((x, i) => i % 2 === 0 ? x : <span key={i} className={x[0] === '"' ? "str" : "note"}>{x}</span>);

function Copy({ text }: { text: string }) {
  const [done, setDone] = useState(false);
  const copy = () => navigator.clipboard?.writeText(text).then(() => { setDone(true); setTimeout(() => setDone(false), 1400); });
  return <button className="nx-copy" onClick={copy}><Icon name={done ? "check" : "copy"} size={13} />{done ? "Copied" : "Copy code"}</button>;
}

/** The swap as a spec sheet: today's model beside the open one, a line for each thing that changes. */
function Swap({ a, best, cur, jump }: { a: A; best: ModelResult; cur: ModelResult; jump: Jump }) {
  const crit = new Set(a.tests.filter((t) => t.critical).map((t) => t.id));
  const broken = [...(best.broken ?? [])].sort((x, y) => Number(crit.has(y)) - Number(crit.has(x)));
  const critBroken = broken.filter((id) => crit.has(id)).length;
  const monthly = best.monthly_cost != null && cur.monthly_cost != null;
  const cost = (m: ModelResult) => (monthly ? m.monthly_cost : m.cost_per_call);
  const money = (m: ModelResult) => usd(cost(m), !monthly ? 4 : (cost(m) ?? 0) >= 1000 ? 0 : 2);
  const cheaper = times(cost(best), cost(cur), "cheaper", "the cost"), faster = times(best.median_ms, cur.median_ms, "faster", "the wait");
  const q = best.passed - cur.passed;
  const rows: { k: string; sub: string; was: string; now: string; d: { text: string; tone: string } | null; bars?: boolean }[] = [
    { k: "Tests right", sub: `of ${best.total}`, was: `${cur.passed}`, now: `${best.passed}`, d: { text: q === 0 ? "same" : `${Math.abs(q)} ${q > 0 ? "more" : "fewer"}`, tone: q > 0 ? "good" : q < 0 ? "bad" : "same" } },
    { k: monthly ? "Cost a month" : "Cost a call", sub: monthly && a.calls_per_month ? `${a.calls_per_month.toLocaleString()} ${a.first_step ? "first steps" : "calls"}` : "", was: money(cur), now: money(best), d: cheaper },
    ...(a.priority === "first_word" ? [{ k: "First word", sub: "median", was: secs(cur.first_word_ms), now: secs(best.first_word_ms), d: times(best.first_word_ms, cur.first_word_ms, "faster", "the wait") }] : []),
    { k: "Answer time", sub: "median", was: secs(cur.median_ms), now: secs(best.median_ms), d: faster, bars: true },
  ];
  const slowest = Math.max(cur.median_ms ?? 0, best.median_ms ?? 0);
  return (
    <table className="swap">
      <thead><tr><td>{a.first_step ? "If every first step moved" : "If every call moved"}</td><th scope="col"><span><Logo name={cur.name} size={20} />{cur.name}</span></th><th scope="col" className="to"><span><Logo name={best.name} size={20} />{best.name}</span></th></tr></thead>
      <tbody>
        {rows.map((x) => (
          <tr key={x.k}><th scope="row">{x.k}{x.sub && <small>{x.sub}</small>}</th><td>{x.was}{x.bars && <TimeBar m={cur} max={slowest} />}</td><td className="to"><b>{x.now}</b>{x.d && <small className={x.d.tone}>{x.d.text}</small>}{x.bars && <TimeBar m={best} max={slowest} />}</td></tr>
        ))}
        <tr><th scope="row">New mistakes<small>right today, wrong after</small></th><td>–</td>
          <td className="to"><b>{broken.length}</b>{broken.length > 0 ? <button onClick={() => jump(broken[0])}>{critBroken ? `${critBroken} critical` : broken.length === 1 ? "See it" : "See them"}<Icon name="arrow" size={13} /></button> : <small className="good">nothing breaks</small>}</td></tr>
      </tbody>
    </table>
  );
}

/** The parts of one answer, in the order they happen. A hidden thought is part of the wait. */
const phases = (t: TimeSplit) => ([
  ["wait", t.hidden ? "waiting and thinking" : "waiting", t.waiting_ms], ["think", "thinking", t.thinking_ms], ["write", "writing", t.writing_ms],
] as [string, string, number | null][]).filter((p): p is [string, string, number] => (p[2] ?? 0) > 0);
const inWords = (t: TimeSplit) => phases(t).map(([, k, ms]) => `${secs(ms)} ${k}`).join(", ");

function TimeBar({ m, max }: { m: ModelResult; max: number }) {
  if (!m.median_ms || !m.time) return null;
  return (
    <span className="tbar" role="img" aria-label={inWords(m.time)} title={inWords(m.time)} style={{ width: `calc(var(--span, 100%) * ${m.median_ms / max})` }}>
      {phases(m.time).map(([c, , ms]) => <i key={c} className={c} style={{ flexGrow: ms }} />)}
    </span>
  );
}

/** Every model's typical answer on one time scale, like a request in the browser's network tab. */
function Timing({ models, note }: { models: ModelResult[]; note?: string | null }) {
  if (!models.some((m) => m.time)) return null;
  const max = Math.max(...models.map((m) => m.median_ms ?? 0));
  const speed = models.some((m) => m.writing_speed != null);
  const thought = models.some((m) => (m.time?.thinking_ms ?? 0) > 0);
  const hidden = models.some((m) => m.time?.hidden);
  return (
    <section className="panel tm">
      <div className="ph">
        <div><h2>Where the time goes</h2><p className="small muted">{note ?? "A typical answer from each model, on the same time scale."}</p></div>
        <div className="tm-key"><span><i className="wait" />Waiting</span>{thought && <span><i className="think" />Thinking</span>}<span><i className="write" />Writing</span></div>
      </div>
      <div className="tm-scroll">
        <table>
          <thead><tr><th scope="col">Model</th><th scope="col">A typical answer</th><th scope="col">First word</th>{speed && <th scope="col">Writing speed</th>}<th scope="col">Cost of 1,000 right</th></tr></thead>
          <tbody>
            {models.map((m) => (
              <tr key={m.id}>
                <th scope="row"><span className="tm-name"><Logo name={m.name} size={28} /><span><b>{m.name}</b><small>{m.current ? `Yours${m.thinking ? `, thinking ${m.thinking}` : ""}` : m.thinking ? `Thinking ${m.thinking}` : "Open model"}</small></span></span></th>
                <td className="tm-bar">
                  {m.time && m.median_ms ? (
                    <><span className="tm-track"><TimeBar m={m} max={max} /><b>{secs(m.median_ms)}</b></span>
                      <small>{phases(m.time).map(([c, k, ms]) => <span key={c}>{secs(ms)} {k}</span>)}</small></>
                  ) : <small>{m.median_ms ? `${secs(m.median_ms)}. It thinks inside its answer, so the time can't be split.` : "No finished answers."}</small>}
                </td>
                <td data-k="First word">{m.time ? secs(m.first_word_ms) : "—"}</td>
                {speed && <td data-k="Writing speed">{m.writing_speed != null ? <>{Math.round(m.writing_speed)} <small>tokens/s</small></> : "—"}</td>}
                <td data-k="Cost of 1,000 right">{usd(m.cost_per_right == null ? null : m.cost_per_right * 1000)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="tm-note small muted">Waiting is the network, the host's queue and reading your prompt. They can't be told apart from here.{hidden && " Where thinking is joined to waiting, the host didn't show when it began."} The cost of right answers includes what the wrong ones cost.</p>
    </section>
  );
}

/** A card for each model. The rows share one grid, so the same question sits at the same height in all. */
function Compare({ a, cur, critCount }: { a: A; cur: ModelResult; critCount: number }) {
  const kind = (m: ModelResult, i: number) => a.grid[m.id]?.[a.tests[i].id]?.kind ?? "missing";
  return (
    <div className="cards">
      {a.models.map((m) => {
        const diff = m.passed - cur.passed;
        const kept = cur.passed - (m.broken?.length ?? 0);
        const critOk = m.current ? a.tests.filter((t, i) => t.critical && kind(m, i) === "pass").length : critCount - (m.critical?.length ?? 0);
        const checks: [string, number, number][] = [
          ["Your right answers kept", kept, cur.passed],
          ...(critCount ? [["Critical tests right", critOk, critCount] as [string, number, number]] : []),
          ["Finished answers", m.total - m.errors - m.cutoff, m.total],
        ];
        const metrics = [
          { v: usd(m.monthly_cost ?? m.cost_per_call, m.monthly_cost == null ? 4 : 2), k: m.monthly_cost == null ? "a call" : "a month", d: times(m.monthly_cost ?? m.cost_per_call, cur.monthly_cost ?? cur.cost_per_call, "cheaper", "the cost") },
          { v: secs(m.median_ms), k: "an answer", d: times(m.median_ms, cur.median_ms, "faster", "the wait") },
        ];
        const status = m.current ? ["Your model now", "none"] : VERDICT[m.verdict ?? "unclear"];
        return (
          <article key={m.id} className={`card ${m.current ? "now" : ""} ${m.id === a.best && m.verdict !== "not_yet" ? "best" : ""}`}>
            <header><Logo name={m.name} size={36} /><span className={`cd-status ${status[1]}`}>{status[0]}</span></header>
            <h3>{m.name}{m.thinking && <small>Thinking {m.thinking}</small>}</h3>
            <p className="cd-score"><b>{m.passed}</b><span>/{m.total}</span><em>{m.current ? "tests right" : diff === 0 ? "same as yours" : `${Math.abs(diff)} ${diff > 0 ? "more" : "fewer"} than yours`}</em></p>
            <ul className="cd-metrics">
              {metrics.map((x) => (
                <li key={x.k}><b>{x.v}</b> <span>{x.k}</span>{!m.current && x.d && <em className={a.health ? "" : x.d.tone}>{x.d.text}</em>}</li>
              ))}
            </ul>
            <dl className="cd-checks">
              {checks.map(([label, n, of]) => (
                <div key={label}><dt>{m.current && label.startsWith("Your") ? "Right answers to match" : label}</dt><dd className={!m.current && !a.health && n < of ? "no" : ""}>{n}<span>/{of}</span></dd></div>
              ))}
            </dl>
          </article>
        );
      })}
    </div>
  );
}

/** The first thing the test sends, on one line. */
const excerpt = (input: Record<string, string>) => (Object.values(input).find((v) => v?.trim()) ?? "").replace(/\s+/g, " ").trim().slice(0, 140) || "Empty input";

/** The four kinds of test, in the order they are read. Other tags follow, as their own groups. */
const KINDS: Record<string, [string, string]> = {
  "common-path": ["Common path", "What your app sees most days"], "edge-case": ["Edge cases", "Unusual, but valid"],
  ambiguous: ["Ambiguous", "Unclear, or could mean two things"], adversarial: ["Adversarial", "Made to trick the model"],
};
type Listed = { t: A["tests"][number]; i: number };

/** Tests sorted into groups by tag. A tag only one test has says nothing about a group, so those go last, together. */
function grouped(tests: A["tests"]): { name: string; about: string; tests: Listed[] }[] {
  const shared = (g: string) => tests.filter((t) => t.tags.includes(g)).length > 1;
  const kindOf = (t: Listed["t"]) => t.tags.find((g) => g in KINDS) ?? t.tags.find(shared) ?? "";
  const found = [...new Set(tests.map(kindOf))].filter((g) => g && !(g in KINDS));
  return [...Object.keys(KINDS), ...found, ""].map((g) => {
    const name = g.replace(/[-_]+/g, " ");
    const [label, about] = KINDS[g] ?? [name ? name[0].toUpperCase() + name.slice(1) : "Other", ""];
    return { name: label, about, tests: tests.map((t, i) => ({ t, i })).filter((x) => kindOf(x.t) === g) };
  }).filter((g) => g.tests.length > 0);
}

/** The tests on the left with a mark for each model, and the chosen one in full on the right. */
function EveryTest({ a, open, setOpen, filter, setFilter }: { a: A; open: number; setOpen: (i: number) => void; filter: Filter; setFilter: (f: Filter) => void }) {
  const kind = (m: ModelResult, id: string) => a.grid[m.id]?.[id]?.kind ?? "missing";
  const groups = grouped(a.tests);
  const all = groups.flatMap((g) => g.tests);
  const views = {
    all, critical: all.filter(({ t }) => t.critical),
    differ: all.filter(({ t }) => new Set(a.models.map((m) => kind(m, t.id) === "pass")).size > 1),
  };
  const list = views[filter];
  const at = Math.max(0, list.findIndex((x) => x.i === open));
  const cur = list[at];
  const used = Object.keys(OUTCOME).filter((k) => a.models.some((m) => a.tests.some((t) => kind(m, t.id) === k)));
  const right = (m: ModelResult, tests: Listed[]) => tests.filter(({ t }) => kind(m, t.id) === "pass").length;
  const crit = filter === "critical" ? [] : list.filter(({ t }) => t.critical);
  const cols = { gridTemplateColumns: `minmax(0, 1fr) repeat(${a.models.length}, 44px)` };
  return (
    <section className="panel" id="every-test">
      <div className="ph">
        <h2>Test breakdown</h2>
        <div className="mk-key">{used.map((k) => <span key={k}><Mark kind={k} size={16} />{OUTCOME[k]}</span>)}</div>
      </div>
      <div className="filters" role="group" aria-label="Filter tests">
        {([["all", "All"], ["differ", "Models disagree"], ["critical", "Critical"]] as const).filter(([k]) => k === "all" || views[k].length > 0).map(([k, label]) => (
          <button key={k} aria-pressed={filter === k} onClick={() => setFilter(k)}>{k === "critical" && <span className="cdot" />}{label} <i>{views[k].length}</i></button>
        ))}
      </div>
      <div className="et">
        <div className="et-list">
          <div className="et-row et-head" style={cols}>
            <span><span>Right, out of {list.length}</span>{crit.length > 0 && <small>Critical, out of {crit.length}</small>}</span>
            {a.models.map((m) => (
              <span key={m.id} title={`${m.name}: ${right(m, list)} of ${list.length} right`}><Logo name={m.name} size={24} /><b>{right(m, list)}</b>
                {crit.length > 0 && <small className={right(m, crit) < crit.length ? "no" : ""}>{right(m, crit)}</small>}</span>
            ))}
          </div>
          {groups.map((g) => {
            const shown = g.tests.filter((x) => list.some((y) => y.i === x.i));
            if (!shown.length) return null;
            return (
              <Fragment key={g.name}>
                {groups.length > 1 && (
                  <div className="et-row et-group" style={cols}>
                    <span><b>{g.name}</b>{g.about && <small>{g.about}</small>}</span>
                    {a.models.map((m) => <span key={m.id} className={right(m, shown) < shown.length ? "" : "full"} title={`${m.name}: ${right(m, shown)} of ${shown.length} right`}>{right(m, shown)}/{shown.length}</span>)}
                  </div>
                )}
                {shown.map(({ t, i }) => (
                  <button key={t.id} className={`et-row ${cur?.i === i ? "on" : ""}`} style={cols} aria-pressed={cur?.i === i} onClick={() => setOpen(i)}
                    aria-label={`${t.id}${t.critical ? ", critical" : ""}. ${a.models.map((m) => `${m.name}: ${OUTCOME[kind(m, t.id)]}`).join(", ")}`}>
                    <span className="et-name"><span><b>{t.id}</b>{t.critical && <em>Critical</em>}</span><small>{excerpt(t.input)}</small></span>
                    {a.models.map((m) => <span key={m.id} title={`${m.name}: ${OUTCOME[kind(m, t.id)]}`}><Tile kind={kind(m, t.id)} /></span>)}
                  </button>
                ))}
              </Fragment>
            );
          })}
        </div>
        {cur && <TestDetail a={a} index={cur.i} pos={`${at + 1} of ${list.length}`} onPrev={at > 0 ? () => setOpen(list[at - 1].i) : undefined}
          onNext={at < list.length - 1 ? () => setOpen(list[at + 1].i) : undefined} />}
      </div>
      <p className="raw small muted">Raw requests and responses are saved in <span className="mono">{a.raw}</span></p>
    </section>
  );
}

function TestDetail({ a, index, pos, onPrev, onNext }: { a: A; index: number; pos: string; onPrev?: () => void; onNext?: () => void }) {
  const t = a.tests[index];
  return (
    <div className="et-detail fade" key={t.id}>
      <div className="row between" style={{ flexWrap: "nowrap", alignItems: "flex-start" }}>
        <div className="stack" style={{ gap: 8, minWidth: 0 }}>
          <h3>{t.id}</h3>
          <span className="row" style={{ gap: 6 }}>{t.critical && <span className="badge bad">Critical</span>}{t.tags.map((g) => <span key={g} className="badge">{g}</span>)}</span>
        </div>
        <div className="row" style={{ gap: 4, flexWrap: "nowrap" }}>
          <span className="small muted num">{pos}</span>
          <button className="btn quiet icon" disabled={!onPrev} onClick={onPrev} aria-label="Previous test"><Icon name="prev" size={15} /></button>
          <button className="btn quiet icon" disabled={!onNext} onClick={onNext} aria-label="Next test"><Icon name="chev" size={15} /></button>
        </div>
      </div>
      <dl className="et-ask">
        {Object.entries(t.input).map(([k, v]) => <div key={k}><dt>{Object.keys(t.input).length > 1 ? k : "Input"}</dt><dd>{v || <span className="faint">(empty)</span>}</dd></div>)}
        <div><dt>Right answer</dt><dd>{t.expect.map((e, i) => <span key={i} className="et-want"><Icon name="check" size={13} />{describe(e)}</span>)}</dd></div>
      </dl>
      <ul className="et-answers">{a.models.map((m) => <Answer key={m.id} name={m.name} current={m.current} cell={a.grid[m.id]?.[t.id]} />)}</ul>
    </div>
  );
}

function Answer({ name, current, cell }: { name: string; current: boolean; cell?: Cell }) {
  const [full, setFull] = useState(false);
  const k = cell?.kind ?? "missing";
  const text = cell?.answer ?? "", calls = cell?.calls ?? [];
  const long = text.length > 600;
  return (
    <li>
      <div className="ea-head">
        <Logo name={name} size={22} /><b>{name}</b>{current && <span className="small muted">your model now</span>}
        <span className={`ea-kind ${k}`}><Mark kind={k} size={16} />{OUTCOME[k]}</span>
        {cell?.ms != null && <span className="small muted num">{secs(cell.ms)}{cell.cost != null ? ` · ${usd(cell.cost, 4)}` : ""}</span>}
      </div>
      {k !== "pass" && cell?.detail && <p className="small ea-why">{cell.detail.replace(/^[^:]+:\s*/, "")}</p>}
      {calls.map((c, i) => <Called key={i} name={c.name} raw={c.arguments} />)}
      {text ? (
        <>
          <pre className={`ans-text ${long && !full ? "clip" : ""}`}>{text}</pre>
          {long && <button className="btn quiet" style={{ alignSelf: "flex-start" }} onClick={() => setFull((f) => !f)}>{full ? "Show less" : "Show the whole answer"}</button>}
        </>
      ) : calls.length > 0 ? null : <span className="small muted">{k === "cutoff" ? "The model used all its room thinking and wrote no answer." : "It sent back no text."}</span>}
    </li>
  );
}

/** A tool the model asked for: its name, then each value it passed. Broken arguments are shown as they came. */
function Called({ name, raw }: { name: string; raw: string }) {
  let args: unknown = {};
  try { args = raw.trim() ? JSON.parse(raw) : {}; } catch { args = null; }
  const rows = args && typeof args === "object" && !Array.isArray(args) ? Object.entries(args) : null;
  return (
    <div className="called">
      <span><Icon name="arrow" size={12} />Calls <b>{name || "a tool with no name"}</b></span>
      {rows ? rows.length > 0 && <dl>{rows.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{typeof v === "string" ? v : JSON.stringify(v)}</dd></div>)}</dl> : <pre>{raw}</pre>}
    </div>
  );
}

function describe(e: Record<string, unknown>): string {
  const t = String(e.type);
  if (t === "tool_call") return `calls ${callText(String(e.name), e.arguments)}`;
  if (t === "no_tool_call") return e.name ? `doesn't call ${e.name}` : "answers without a tool";
  if (t === "field_equals") return `${e.field} is ${JSON.stringify(e.value)}`;
  if (t === "field_in") return `${e.field} is one of ${JSON.stringify(e.values)}`;
  if (t === "json_object") return "is valid JSON";
  if (t === "json_schema") return "matches the answer schema";
  if (t === "contains") return `mentions “${e.value}”`;
  if (t === "exact_text") return `is exactly “${e.value}”`;
  if (t === "regex") return `matches ${e.pattern}`;
  return Object.entries(e).map(([k, v]) => `${k}: ${JSON.stringify(v)}`).join(", ");
}
