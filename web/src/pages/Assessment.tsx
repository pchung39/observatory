import { useEffect, useState } from "react";
import { api, q, type Assessment as A, type Cell, type ModelResult, secs, type Step, times, usd } from "../api";
import Method from "../Method";
import { Bar, Icon, Logo, Mark, OUTCOME, Spinner } from "../ui";

const VERDICT = { replace: ["No problems found", "good"], partial: ["Matches on part", "accent"], not_yet: ["Falls short", "bad"], unclear: ["No verdict", "none"] } as const;
const RANK = { replace: 0, partial: 1, not_yet: 2, unclear: 2 } as const;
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
  const cands = a.models.filter((m) => !m.current);
  const tags = [...new Set(cands.flatMap((m) => m.parts?.map((p) => p.tag) ?? []))];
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
              {a.next.length > 0 && <button className="btn on-night" onClick={() => document.getElementById("next")?.scrollIntoView({ behavior: "smooth" })}>{a.switch ? "How to switch" : "What to do next"}<Icon name="arrow" size={14} /></button>}
            </div>
            {best && <Swap a={a} best={best} cur={cur} jump={jump} />}
          </div>
        </section>

        <section className="stack" style={{ gap: 14 }}>
          <div className="sec-h"><h2>Side by side</h2><p>Right answers kept, critical tests and calls answered decide each verdict.</p></div>
          <Compare a={a} cur={cur} critCount={critCount} />
        </section>

        <EveryTest a={a} open={open} setOpen={setOpen} filter={filter} setFilter={setFilter} />

        {tags.length > 1 && !a.health && (
          <section className="panel">
            <div className="ph"><div className="stack"><h2>Parts of the job</h2><p>A tick means the model got right everything yours did there, with no critical miss.</p></div></div>
            <div className="parts">
              {tags.map((tag) => {
                const base = cands[0]?.parts?.find((p) => p.tag === tag);
                return (
                  <div key={tag} className="part">
                    <div className="stack" style={{ gap: 2 }}><b>{tag}</b><span className="small muted">{base?.tests} test{base?.tests === 1 ? "" : "s"} · yours gets {base?.current_passed} right</span></div>
                    <div className="part-models">
                      {cands.map((m) => {
                        const p = m.parts?.find((x) => x.tag === tag);
                        return (
                          <span key={m.id} className={`pm ${p?.can_move ? "yes" : ""}`} title={`${m.name}: ${p?.passed}/${p?.tests} right`}>
                            {p?.can_move ? <Icon name="check" size={12} /> : <span className="pm-dash" />}<span>{m.name}</span><span className="num faint">{p?.passed}/{p?.tests}</span>
                          </span>
                        );
                      })}
                    </div>
                  </div>
                );
              })}
            </div>
          </section>
        )}

        <NextSteps a={a} onGo={onGo} />
      </div>
    </>
  );
}

/** The verdict turned into actions: the settings to switch, then how to make the evidence firmer. */
function NextSteps({ a, onGo }: { a: A; onGo: (step: number) => void }) {
  if (!a.next.length) return null;
  const s = a.switch;
  const cur = a.models.find((m) => m.current)!;
  const main = s && a.next[0].action === "copy" ? a.next[0] : null;
  const rest = main ? a.next.slice(1) : a.next;
  return (
    <section className="panel nx" id="next">
      <div className="ph"><div className="stack"><h2>What to do next</h2>{!s && <p>{a.health ? "Get the tests right first, then compare." : "No open model is ready for this job yet."}</p>}</div></div>
      <ol className="nx-list">
        {main && s && (
          <li><div className="nx-say"><b>{main.title}</b><p>{main.text}</p></div><Handoff s={s} from={cur.name} /></li>
        )}
        {rest.map((step) => (
          <li key={step.title}><div className="nx-say"><b>{step.title}</b><p>{step.text}</p></div><NextAction step={step} onGo={onGo} /></li>
        ))}
      </ol>
    </section>
  );
}

function NextAction({ step, onGo }: { step: Step; onGo: (step: number) => void }) {
  const go = step.action === "tests" ? () => onGo(1) : step.action === "models" ? () => onGo(2)
    : step.action === "grid" ? () => document.getElementById("every-test")?.scrollIntoView({ behavior: "smooth" }) : null;
  if (!go) return null;
  const [icon, label] = step.action === "tests" ? ["plus", "Go to your tests"] : step.action === "models" ? ["search", "Pick other models"] : ["eye", "Go to the tests"];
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
      {s.parts?.length ? <p className="hx-fact"><span className="muted">Only for</span>{s.parts.map((p) => <span key={p} className="badge">{p}</span>)}<span className="muted">requests. The rest stay on {from}.</span></p> : null}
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
  const cheaper = times(cost(best), cost(cur), "cheaper", "the cost"), faster = times(best.median_ms, cur.median_ms, "faster", "the wait");
  const q = best.passed - cur.passed;
  const rows = [
    { k: "Tests right", sub: `of ${best.total}`, was: `${cur.passed}`, now: `${best.passed}`, d: { text: q === 0 ? "same" : `${Math.abs(q)} ${q > 0 ? "more" : "fewer"}`, tone: q > 0 ? "good" : q < 0 ? "bad" : "same" } },
    { k: monthly ? "Cost a month" : "Cost a call", sub: monthly && a.calls_per_month ? `${a.calls_per_month.toLocaleString()} calls` : "", was: usd(cost(cur), monthly ? 2 : 4), now: usd(cost(best), monthly ? 2 : 4), d: cheaper },
    { k: "Answer time", sub: "median", was: secs(cur.median_ms), now: secs(best.median_ms), d: faster },
  ];
  return (
    <table className="swap">
      <thead><tr><td>If every call moved</td><th scope="col"><span><Logo name={cur.name} size={20} />{cur.name}</span></th><th scope="col" className="to"><span><Logo name={best.name} size={20} />{best.name}</span></th></tr></thead>
      <tbody>
        {rows.map((x) => (
          <tr key={x.k}><th scope="row">{x.k}{x.sub && <small>{x.sub}</small>}</th><td>{x.was}</td><td className="to"><b>{x.now}</b>{x.d && <small className={x.d.tone}>{x.d.text}</small>}</td></tr>
        ))}
        <tr><th scope="row">New mistakes<small>right today, wrong after</small></th><td>–</td>
          <td className="to"><b>{broken.length}</b>{broken.length > 0 ? <button onClick={() => jump(broken[0])}>{critBroken ? `${critBroken} critical` : broken.length === 1 ? "See it" : "See them"}<Icon name="arrow" size={13} /></button> : <small className="good">nothing breaks</small>}</td></tr>
      </tbody>
    </table>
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
          ["Calls answered", m.total - m.errors, m.total],
        ];
        const metrics = [
          { v: usd(m.monthly_cost ?? m.cost_per_call, m.monthly_cost == null ? 4 : 2), k: m.monthly_cost == null ? "Cost a call" : "Cost a month", d: times(m.monthly_cost ?? m.cost_per_call, cur.monthly_cost ?? cur.cost_per_call, "cheaper", "the cost") },
          { v: secs(m.median_ms), k: "Typical answer", d: times(m.median_ms, cur.median_ms, "faster", "the wait") },
        ];
        const status = m.current ? ["Your model now", "none"] : VERDICT[m.verdict ?? "unclear"];
        return (
          <article key={m.id} className={`card ${m.current ? "now" : ""} ${m.id === a.best && m.verdict !== "not_yet" ? "best" : ""}`}>
            <header>
              <Logo name={m.name} size={38} />
              <div><h3>{m.name}</h3><span className={`cd-status ${status[1]}`}>{status[0]}</span></div>
            </header>
            <p className="cd-score"><b>{m.passed}</b><span>/{m.total}</span><em>{m.current ? "tests right" : diff === 0 ? "same as yours" : `${Math.abs(diff)} ${diff > 0 ? "more" : "fewer"} than yours`}</em></p>
            <dl className="cd-metrics">
              {metrics.map((x) => (
                <div key={x.k}><dt>{x.k}</dt><dd><b>{x.v}</b><span className={a.health ? "" : x.d?.tone}>{m.current ? "\u00a0" : x.d?.text ?? "\u00a0"}</span></dd></div>
              ))}
            </dl>
            <dl className="cd-checks">
              {checks.map(([label, n, of]) => (
                <div key={label}><dt>{m.current && label.startsWith("Your") ? "Right answers to match" : label}</dt><dd className={!m.current && !a.health && n < of ? "no" : ""}>{n}<span>/{of}</span></dd></div>
              ))}
            </dl>
            <footer>
              <span className="cd-q">{m.current ? "Runs today" : "Could take over"}</span>
              {m.current ? <b>The whole job</b> : m.verdict === "partial" ? <b>{m.movable?.map((t, i) => <span key={t}>{i > 0 && ", "}<span className="nowrap">{t}</span></span>)}</b>
                : <b className={m.verdict === "replace" ? "" : "none"}>{m.verdict === "replace" ? "The whole job" : m.verdict === "unclear" ? "Can't tell until the tests are right" : "Nothing yet"}</b>}
              {!m.current && m.cutoff > 0 && <p>{m.cutoff} cut off by {m.cap ? `your app's ${m.cap}-token limit` : "the length limit"}</p>}
            </footer>
          </article>
        );
      })}
    </div>
  );
}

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
  const cols = { gridTemplateColumns: `minmax(0, 1fr) repeat(${a.models.length}, 30px)` };
  return (
    <section className="panel" id="every-test">
      <div className="ph">
        <h2>Every test</h2>
        <div className="mk-key">{used.map((k) => <span key={k}><Mark kind={k} size={16} />{OUTCOME[k]}</span>)}</div>
      </div>
      <div className="filters" role="group" aria-label="Filter tests">
        {([["all", "All"], ["differ", "Models disagree"], ["critical", "Critical"]] as const).filter(([k]) => k === "all" || views[k].length > 0).map(([k, label]) => (
          <button key={k} aria-pressed={filter === k} onClick={() => setFilter(k)}>{k === "critical" && <span className="cdot" />}{label} <i>{views[k].length}</i></button>
        ))}
      </div>
      <div className="et">
        <div className="et-list">
          <div className="et-row et-head" style={cols}><span>Test</span>{a.models.map((m) => <span key={m.id} title={m.name}><Logo name={m.name} size={20} /></span>)}</div>
          {list.map(({ t, i }) => (
            <button key={t.id} className={`et-row ${cur?.i === i ? "on" : ""}`} style={cols} aria-pressed={cur?.i === i} onClick={() => setOpen(i)}
              aria-label={`${t.id}${t.critical ? ", critical" : ""}. ${a.models.map((m) => `${m.name}: ${OUTCOME[kind(m, t.id)]}`).join(", ")}`}>
              <span className="et-name"><span>{t.id}</span>{t.critical && <span className="cdot" title="Critical test" />}</span>
              {a.models.map((m) => <span key={m.id} title={`${m.name}: ${OUTCOME[kind(m, t.id)]}`}><Mark kind={kind(m, t.id)} /></span>)}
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
