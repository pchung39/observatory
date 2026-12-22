import { useEffect, useState } from "react";
import { api, q, type Assessment as A, type Cell, type ModelResult, secs, type Step, times, type TimeSplit, usd } from "../api";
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
  const [open, setOpen] = useState(0);
  const [filter, setFilter] = useState<Filter>("all");

  useEffect(() => {
    api<A>(`/api/assessment/${runId}?${q({ path: root })}`).then((x) => setA({ ...x, models: ordered(x.models) })).catch((e) => setError(e.message));
  }, [root, runId]);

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
      <Method open={method} onClose={() => setMethod(false)} start="grading" />
      <div className="content">
        {a.fidelity && (
          <div className="callout warn"><Icon name="info" size={18} />
            <div className="stack" style={{ gap: 2 }}><b>Not exactly your app's call</b><span>{a.fidelity}</span></div></div>
        )}

        <section className="night verdict">
          <div className="v-main">
            <div className="v-say">
              <h1>{a.headline}</h1>
              <p className="lede">{a.subline}</p>
              {a.next.length > 0 && <button className="btn on-night" onClick={() => document.getElementById("next")?.scrollIntoView({ behavior: "smooth" })}>{best?.verdict === "replace" ? "How to switch" : "What to do next"}<Icon name="arrow" size={14} /></button>}
            </div>
            {best && <Swap a={a} best={best} cur={cur} jump={jump} />}
          </div>
        </section>

        <section className="stack" style={{ gap: 14 }}>
          <div className="sec-h"><h2>Side by side</h2><p>Every model took the same tests. Red marks where it falls behind yours.</p></div>
          <Compare a={a} cur={cur} critCount={critCount} />
        </section>

        <Timing models={a.models} note={a.speed_note} />

        <EveryTest a={a} open={open} setOpen={setOpen} filter={filter} setFilter={setFilter} />

        <NextSteps a={a} onGo={onGo} onRead={() => jump(best?.broken?.[0] ?? a.tests.find((t) => a.grid[cur.id]?.[t.id]?.kind !== "pass")?.id ?? a.tests[0].id)} />
      </div>
    </>
  );
}

/** The verdict turned into actions: the settings to switch, then how to make the evidence firmer. */
function NextSteps({ a, onGo, onRead }: { a: A; onGo: (step: number) => void; onRead: () => void }) {
  if (!a.next.length) return null;
  const s = a.switch;
  const cur = a.models.find((m) => m.current)!;
  return (
    <section className="panel nx" id="next">
      <div className="ph"><h2>What to do next</h2></div>
      <ol className="nx-list">
        {a.next.map((step) => (
          <li key={step.title}><div className="nx-say"><b>{step.title}</b><p>{step.text}</p></div>
            {step.action === "copy" && s ? <Handoff s={s} from={cur.name} /> : <NextAction step={step} onGo={onGo} onRead={onRead} />}</li>
        ))}
      </ol>
    </section>
  );
}

function NextAction({ step, onGo, onRead }: { step: Step; onGo: (step: number) => void; onRead: () => void }) {
  const go = step.action === "tests" ? () => onGo(1) : step.action === "models" ? () => onGo(2)
    : step.action === "grid" ? onRead : null;
  if (!go) return null;
  const [icon, label] = step.action === "tests" ? ["plus", "Go to your tests"] : step.action === "models" ? ["search", "Pick other models"] : ["eye", "Open it"];
  return <button className="btn ghost" onClick={go}><Icon name={icon} size={14} />{label}<Icon name="arrow" size={14} /></button>;
}

function Copy({ text, label = "Copy", dark }: { text: string; label?: string; dark?: boolean }) {
  const [done, setDone] = useState(false);
  const copy = () => navigator.clipboard?.writeText(text).then(() => { setDone(true); setTimeout(() => setDone(false), 1400); });
  return <button className={`hx-copy ${dark ? "dark" : ""}`} onClick={copy} aria-label={`${label}: ${text.slice(0, 40)}`}><Icon name={done ? "check" : "copy"} size={13} />{done ? "Copied" : label}</button>;
}

/** From your model to the open one: what changes, where, and the exact values to paste. */
function Handoff({ s, from }: { s: NonNullable<A["switch"]>; from: string }) {
  const via = s.base_url?.includes("openrouter") ? "OpenRouter" : s.host ?? "its host";
  const key = s.key_env ? "$" + s.key_env : "";
  const extra = Object.keys(s.params).length ? JSON.stringify(s.params) : "";
  const rows = ([["base_url", s.base_url ?? ""], ["model", s.model], ["api_key", key], ["extra_body", extra]] as const).filter(([, v]) => v);
  const all = rows.map(([k, v]) => `${k}: ${v}`).join(String.fromCharCode(10));
  return (
    <div className="hx">
      <p className="hx-swap"><Logo name={from} size={22} /><span>{from}</span><Icon name="arrow" size={16} /><Logo name={s.name} size={22} /><b>{s.name}</b>
        <span className="muted">through {via}{s.host && via !== s.host ? `, hosted by ${s.host}` : ""}</span></p>
      {s.where.length > 0 && <p className="hx-fact"><span className="muted">Change the call in</span>{s.where.map((w) => <code key={w}>{w}</code>)}</p>}
      <div className="hx-code">
        <div className="hx-code-head"><span>New settings</span><Copy text={all} label="Copy all" dark /></div>
        {rows.map(([k, v]) => (
          <div key={k} className="hx-line"><span className="hx-key">{k}</span><code className="hx-val">{v}</code><Copy text={v} dark /></div>
        ))}
      </div>
      <p className="small muted">Your prompt, and the code that reads the answer, stay the same.{extra && " extra_body keeps the same host the test used, so price and speed match what you saw."}</p>
    </div>
  );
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
    { k: monthly ? "Cost a month" : "Cost a call", sub: monthly && a.calls_per_month ? `${a.calls_per_month.toLocaleString()} calls` : "", was: money(cur), now: money(best), d: cheaper },
    { k: "Answer time", sub: "median", was: secs(cur.median_ms), now: secs(best.median_ms), d: faster, bars: true },
  ];
  const slowest = Math.max(cur.median_ms ?? 0, best.median_ms ?? 0);
  return (
    <table className="swap">
      <thead><tr><td>If every call moved</td><th scope="col"><span><Logo name={cur.name} size={20} />{cur.name}</span></th><th scope="col" className="to"><span><Logo name={best.name} size={20} />{best.name}</span></th></tr></thead>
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
                <td data-k="First word">{m.time && m.median_ms ? secs(m.median_ms - m.time.writing_ms) : "—"}</td>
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

/** The tests on the left with a mark for each model, and the chosen one in full on the right. */
function EveryTest({ a, open, setOpen, filter, setFilter }: { a: A; open: number; setOpen: (i: number) => void; filter: Filter; setFilter: (f: Filter) => void }) {
  const kind = (m: ModelResult, id: string) => a.grid[m.id]?.[id]?.kind ?? "missing";
  const all = a.tests.map((t, i) => ({ t, i }));
  const views = {
    all, critical: all.filter(({ t }) => t.critical),
    differ: all.filter(({ t }) => new Set(a.models.map((m) => kind(m, t.id) === "pass")).size > 1),
  };
  const list = views[filter];
  const at = Math.max(0, list.findIndex((x) => x.i === open));
  const cur = list[at];
  const used = Object.keys(OUTCOME).filter((k) => a.models.some((m) => a.tests.some((t) => kind(m, t.id) === k)));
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
          <div className="et-row et-head" style={cols}><span>Right, out of {list.length}</span>{a.models.map((m) => {
            const right = list.filter(({ t }) => kind(m, t.id) === "pass").length;
            return <span key={m.id} title={`${m.name}: ${right} of ${list.length} right`}><Logo name={m.name} size={24} /><b>{right}</b></span>;
          })}</div>
          {list.map(({ t, i }) => (
            <button key={t.id} className={`et-row ${cur?.i === i ? "on" : ""}`} style={cols} aria-pressed={cur?.i === i} onClick={() => setOpen(i)}
              aria-label={`${t.id}${t.critical ? ", critical" : ""}. ${a.models.map((m) => `${m.name}: ${OUTCOME[kind(m, t.id)]}`).join(", ")}`}>
              <span className="et-name"><span><b>{t.id}</b>{t.critical && <em>Critical</em>}</span><small>{excerpt(t.input)}</small></span>
              {a.models.map((m) => <span key={m.id} title={`${m.name}: ${OUTCOME[kind(m, t.id)]}`}><Tile kind={kind(m, t.id)} /></span>)}
            </button>
          ))}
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
  const text = cell?.answer ?? "";
  const long = text.length > 600;
  return (
    <li>
      <div className="ea-head">
        <Logo name={name} size={22} /><b>{name}</b>{current && <span className="small muted">your model now</span>}
        <span className={`ea-kind ${k}`}><Mark kind={k} size={16} />{OUTCOME[k]}</span>
        {cell?.ms != null && <span className="small muted num">{secs(cell.ms)}{cell.cost != null ? ` · ${usd(cell.cost, 4)}` : ""}</span>}
      </div>
      {k !== "pass" && cell?.detail && <p className="small ea-why">{cell.detail.replace(/^[^:]+:\s*/, "")}</p>}
      {text ? (
        <>
          <pre className={`ans-text ${long && !full ? "clip" : ""}`}>{text}</pre>
          {long && <button className="btn quiet" style={{ alignSelf: "flex-start" }} onClick={() => setFull((f) => !f)}>{full ? "Show less" : "Show the whole answer"}</button>}
        </>
      ) : <span className="small muted">{k === "cutoff" ? "The model used all its room thinking and wrote no answer." : "It sent back no text."}</span>}
    </li>
  );
}

function describe(e: Record<string, unknown>): string {
  const t = String(e.type);
  if (t === "field_equals") return `${e.field} is ${JSON.stringify(e.value)}`;
  if (t === "field_in") return `${e.field} is one of ${JSON.stringify(e.values)}`;
  if (t === "json_object") return "is valid JSON";
  if (t === "json_schema") return "matches the answer schema";
  if (t === "contains") return `mentions “${e.value}”`;
  if (t === "exact_text") return `is exactly “${e.value}”`;
  if (t === "regex") return `matches ${e.pattern}`;
  return Object.entries(e).map(([k, v]) => `${k}: ${JSON.stringify(v)}`).join(", ");
}
