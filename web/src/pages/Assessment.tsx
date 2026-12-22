import { useEffect, useState } from "react";
import { api, q, type Assessment as A, type Cell, type ModelResult, secs, type Step, usd } from "../api";
import Method from "../Method";
import { Bar, Icon, Logo, Mark, Spinner } from "../ui";

const VERDICT = { replace: ["No problems found", "good"], partial: ["Kept up on part", "accent"], not_yet: ["Not yet", "bad"] } as const;
const WORD: Record<string, string> = { pass: "Right", wrong: "Wrong", format: "Right value, wrong format", cutoff: "Cut off", error: "No answer", missing: "No result" };
const KINDS = ["pass", "wrong", "format", "cutoff", "error"] as const;

export default function Assessment({ root, runId, onGo }: { root: string; runId: string; onGo: (step: number) => void }) {
  const [a, setA] = useState<A | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState<number>(0);
  const [method, setMethod] = useState(false);

  useEffect(() => {
    api<A>(`/api/assessment/${runId}?${q({ path: root })}`).then(setA).catch((e) => setError(e.message));
  }, [root, runId]);

  if (!a) return (<><Bar crumb={<b>Assessment</b>} /><div className="content">{error ? <p className="error" role="alert">{error}</p> : <p className="row muted"><Spinner />Grading</p>}</div></>);

  const cur = a.models.find((m) => m.current)!;
  const best = a.models.find((m) => m.id === a.best);
  const cands = a.models.filter((m) => !m.current);
  const tags = [...new Set(cands.flatMap((m) => m.parts?.map((p) => p.tag) ?? []))];
  const critCount = a.tests.filter((t) => t.critical).length;
  const used = new Set(a.models.flatMap((m) => Object.values(a.grid[m.id] ?? {}).map((c) => c.kind)));

  return (
    <>
      <Bar crumb={<><span>Assessment</span><Icon name="chev" size={12} /><b>{a.workload}</b><span className="faint">· {a.tests.length} tests{a.offline && " · offline sample"}</span></>}>
        <button className="btn ghost" onClick={() => setMethod(true)}><Icon name="info" size={14} />How grading works</button>
      </Bar>
      <Method open={method} onClose={() => setMethod(false)} start="grading" />
      <div className="content">
        {a.health && (
          <div className="callout warn big"><Icon name="warn" size={18} />
            <div className="stack" style={{ gap: 2 }}><b>Read this with care</b><span>{a.health}</span></div></div>
        )}

        {a.fidelity && (
          <div className="callout warn"><Icon name="info" size={18} />
            <div className="stack" style={{ gap: 2 }}><b>Not exactly your app's call</b><span>{a.fidelity}</span></div></div>
        )}

        <section className="panel verdict">
          <div className="v-main">
            {best?.verdict && <span className={`badge ${VERDICT[best.verdict][1]} lg`}>{VERDICT[best.verdict][0]}</span>}
            <h1>{a.headline}</h1>
            <p className="lede">{a.subline}</p>
          </div>
          {best && <Dimensions best={best} cur={cur} a={a} />}
          {a.caveat && <div className="pf" style={{ justifyContent: "flex-start" }}><Icon name="info" size={15} /><span className="small" style={{ color: "var(--ink-2)" }}>{a.caveat}</span></div>}
        </section>

        <section className="panel">
          <div className="ph"><div className="stack"><h2>How they compare</h2><p>Each model against yours, and the fixed rule behind its verdict. No model graded these answers.</p></div></div>
          <div className="cmp-grid" style={{ ["--cols" as string]: a.models.length }}>
            {a.models.map((m) => <Compare key={m.id} m={m} cur={cur} a={a} critCount={critCount} best={m.id === a.best} />)}
          </div>
        </section>

        <NextSteps a={a} onGo={onGo} />

        <section className="panel" id="every-test">
          <div className="ph">
            <div className="stack"><h2>Every test, every model</h2><p>Pick a column to read the answers side by side.</p></div>
            <div className="key small muted">
              {KINDS.filter((k) => used.has(k)).map((k) => <span key={k}><span className={`tile ${k}`} />{WORD[k]}</span>)}
              {critCount > 0 && <span><span className="crit-pin" />Critical test</span>}
            </div>
          </div>
          <div className="matrix-wrap">
            <div className="matrix" style={{ ["--n" as string]: a.tests.length }}>
              <div className="mx-corner" />
              <div className="mx-cols">
                {a.tests.map((t, i) => (
                  <button key={t.id} className={`mx-col ${i === open ? "on" : ""}`} onClick={() => setOpen(i)} title={`${t.id}${t.critical ? " · critical" : ""}`}
                    aria-label={`Test ${i + 1}: ${t.id}${t.critical ? ", critical" : ""}`}>
                    {t.critical && <span className="crit-pin" />}<span className="num">{i + 1}</span>
                  </button>
                ))}
              </div>
              <div className="mx-side" />
              {a.models.map((m) => <Row key={m.id} m={m} a={a} open={open} setOpen={setOpen} best={m.id === a.best} />)}
            </div>
          </div>
          {a.tests[open] && <TestDetail a={a} index={open} onStep={(d) => setOpen((o) => Math.min(a.tests.length - 1, Math.max(0, o + d)))} />}
        </section>

        {tags.length > 1 && (
          <section className="panel">
            <div className="ph"><div className="stack"><h2>Parts of the job</h2><p>A part can move when a model gets right everything your model does there, with no critical miss.</p></div></div>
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

        <p className="mono faint" style={{ fontSize: 11.5, overflowWrap: "anywhere" }}>Raw requests and responses: {a.raw}</p>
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
    <section className="panel nx">
      <div className="ph"><div className="stack"><h2>What to do next</h2>
        <p>{s ? "Make the switch, then make sure of it." : "No open model is ready for this job yet. Two ways to keep looking."}</p></div></div>
      {main && s && (
        <div className="nx-main">
          <div className="nx-title"><span className="nx-n num">1</span><div className="stack" style={{ gap: 3 }}><b>{main.title}</b><span className="muted">{main.text}</span></div></div>
          <Handoff s={s} from={cur.name} />
        </div>
      )}
      <div className="nx-rest">
        {rest.map((step, i) => (
          <div key={step.title} className="nx-card">
            <span className="nx-n num">{i + (main ? 2 : 1)}</span>
            <div className="stack" style={{ gap: 4 }}><b>{step.title}</b><span className="small muted">{step.text}</span></div>
            <NextAction step={step} onGo={onGo} />
          </div>
        ))}
      </div>
    </section>
  );
}

function NextAction({ step, onGo }: { step: Step; onGo: (step: number) => void }) {
  const go = step.action === "tests" ? () => onGo(1) : step.action === "models" ? () => onGo(2)
    : step.action === "grid" ? () => document.getElementById("every-test")?.scrollIntoView({ behavior: "smooth" }) : null;
  if (!go) return null;
  const [icon, label] = step.action === "tests" ? ["plus", "Add tests"] : step.action === "models" ? ["search", "Pick other models"] : ["eye", "Show the tests"];
  return <button className="btn ghost nx-btn" onClick={go}><Icon name={icon} size={14} />{label}<Icon name="arrow" size={14} /></button>;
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
      <div className="hx-ends">
        <div className="hx-end"><span className="hx-k">Now</span><span className="row" style={{ gap: 8 }}><Logo name={from} size={22} /><b>{from}</b></span></div>
        <span className="hx-arrow" aria-hidden="true"><Icon name="arrow" size={18} /></span>
        <div className="hx-end to"><span className="hx-k">Switch to</span>
          <span className="row" style={{ gap: 8 }}><Logo name={s.name} size={22} /><b>{s.name}</b></span>
          <span className="small muted">through {via}{s.host && via !== s.host ? `, hosted by ${s.host}` : ""}</span></div>
      </div>
      {(s.where.length > 0 || s.parts?.length) && (
        <div className="hx-facts">
          {s.where.length > 0 && <span className="hx-fact"><Icon name="target" size={14} /><span className="muted">Change the call in</span>{s.where.map((w) => <code key={w}>{w}</code>)}</span>}
          {s.parts?.length ? <span className="hx-fact"><Icon name="info" size={14} /><span className="muted">Only for</span>{s.parts.map((p) => <span key={p} className="badge outline">{p}</span>)}<span className="muted">requests. Everything else stays on {from}.</span></span> : null}
        </div>
      )}
      <div className="hx-code">
        <div className="hx-code-head"><span>Settings</span><Copy text={all} label="Copy all" dark /></div>
        {rows.map(([k, v]) => (
          <div key={k} className="hx-line"><span className="hx-key">{k}</span><code className="hx-val">{v}</code><Copy text={v} dark /></div>
        ))}
      </div>
      <p className="small muted hx-note">{extra ? "extra_body pins the same host and settings the test used, so price and speed match what you saw. " : ""}
        Your prompt and the code that reads the answer stay the same.</p>
    </div>
  );
}

type Tone = "good" | "bad" | "same";
const pct = (x: number) => `${Math.round(Math.abs(x) * 100)}%`;

/** The best open model against yours on the three things people weigh: cost, quality, speed. */
function Dimensions({ best, cur, a }: { best: ModelResult; cur: ModelResult; a: A }) {
  const critMiss = (m: ModelResult) => a.tests.filter((t) => t.critical && a.grid[m.id]?.[t.id]?.kind !== "pass").length;
  const costDiff = best.monthly_cost != null && cur.monthly_cost ? best.monthly_cost / cur.monthly_cost - 1 : null;
  const speedDiff = best.median_ms != null && cur.median_ms ? best.median_ms / cur.median_ms - 1 : null;
  const q = best.passed - cur.passed;
  const dims: { k: string; icon: string; v: string; d: string; tone: Tone }[] = [
    { k: "Cost", icon: "coin", tone: costDiff == null ? "same" : costDiff < -0.02 ? "good" : costDiff > 0.02 ? "bad" : "same",
      v: costDiff == null ? "—" : costDiff < 0 ? `${pct(costDiff)} less` : `${pct(costDiff)} more`,
      d: best.monthly_cost != null && cur.monthly_cost != null ? `${usd(best.monthly_cost)} vs ${usd(cur.monthly_cost)} a month` : "at your traffic" },
    { k: "Quality", icon: "target", tone: q > 0 ? "good" : q < 0 || critMiss(best) > critMiss(cur) ? "bad" : "same",
      v: `${best.passed}/${best.total} right`,
      d: `${q === 0 ? "same as" : q > 0 ? `${q} more than` : `${-q} fewer than`} yours${critMiss(best) ? ` · ${critMiss(best)} critical missed` : ""}` },
    { k: "Speed", icon: "bolt", tone: speedDiff == null ? "same" : speedDiff < -0.05 ? "good" : speedDiff > 0.05 ? "bad" : "same",
      v: speedDiff == null ? "—" : speedDiff < 0 ? `${pct(speedDiff)} faster` : `${pct(speedDiff)} slower`,
      d: `${secs(best.median_ms)} vs ${secs(cur.median_ms)} a typical answer` },
  ];
  return (
    <div className="dims">
      {dims.map((x) => (
        <div key={x.k} className={`dim ${x.tone}`}>
          <span className="dim-k"><Icon name={x.icon} size={14} />{x.k}<span className="dim-tag">{x.tone === "good" ? "better" : x.tone === "bad" ? "worse" : "same"}</span></span>
          <span className="dim-v">{x.v}</span>
          <span className="small muted">{x.d}</span>
        </div>
      ))}
    </div>
  );
}

const BAD = /^(Missed|Wrong|No answer)|cut off/;

function Compare({ m, cur, a, critCount, best }: { m: ModelResult; cur: ModelResult; a: A; critCount: number; best: boolean }) {
  const maxCost = Math.max(...a.models.map((x) => x.monthly_cost ?? 0)) || 1;
  const maxMs = Math.max(...a.models.map((x) => x.median_ms ?? 0)) || 1;
  const missed = a.tests.filter((t) => t.critical && a.grid[m.id]?.[t.id]?.kind !== "pass").length;
  const curMissed = a.tests.filter((t) => t.critical && a.grid[cur.id]?.[t.id]?.kind !== "pass").length;
  const answered = m.total - m.errors - m.cutoff;
  const curAnswered = cur.total - cur.errors - cur.cutoff;
  const vs = (mine: number | null, theirs: number | null, lowerIsBetter: boolean): Tone | null => {
    if (m.current || mine == null || theirs == null) return null;
    if (Math.abs(mine - theirs) <= Math.abs(theirs) * 0.03) return "same";
    return (mine < theirs) === lowerIsBetter ? "good" : "bad";
  };
  const rows: { k: string; v: string; bar?: number; tone: Tone | null }[] = [
    { k: "Quality", v: `${m.passed}/${m.total} right`, bar: m.passed / Math.max(1, m.total), tone: vs(m.passed, cur.passed, false) },
    { k: "Critical tests", v: critCount ? `${missed} of ${critCount} missed` : "none marked", tone: critCount ? vs(missed, curMissed, true) : null },
    { k: "Cost", v: `${usd(m.monthly_cost)} / month`, bar: (m.monthly_cost ?? 0) / maxCost, tone: vs(m.monthly_cost, cur.monthly_cost, true) },
    { k: "Speed", v: secs(m.median_ms), bar: (m.median_ms ?? 0) / maxMs, tone: vs(m.median_ms, cur.median_ms, true) },
    { k: "Answered", v: `${answered}/${m.total}`, bar: answered / Math.max(1, m.total), tone: vs(answered, curAnswered, false) },
  ];
  const reasons = m.current ? [] : m.reasons ?? (m.why ? [m.why] : []);
  return (
    <div className={`cmp ${m.current ? "base" : ""} ${best ? "best" : ""}`}>
      <div className="cmp-head">
        {best && <span className="cmp-ribbon">Best pick</span>}
        <b>{m.name}</b>
        <span className="small muted">{m.current ? "your model now" : "open model"}</span>
        {m.verdict ? <span className={`badge ${VERDICT[m.verdict][1]}`}>{VERDICT[m.verdict][0]}</span> : <span className="badge outline">Baseline</span>}
      </div>
      <div className="cmp-rows">
        {rows.map((r) => (
          <div key={r.k} className="cmp-row">
            <div className="row between"><span className="small muted">{r.k}</span>
              <span className="row" style={{ gap: 6 }}><span className="num cmp-v">{r.v}</span>{r.tone && <span className={`tone ${r.tone}`} title={r.tone === "same" ? "same as yours" : `${r.tone === "good" ? "better" : "worse"} than yours`} />}</span></div>
            {r.bar != null && <div className="mini" aria-hidden="true"><span style={{ width: `${Math.max(2, r.bar * 100)}%`, background: r.tone === "bad" ? "var(--bad)" : r.tone === "good" ? "var(--good)" : undefined }} /></div>}
          </div>
        ))}
      </div>
      <div className="cmp-why">
        <span className="te-h">{m.current ? "Baseline" : "Why"}</span>
        {m.current ? <span className="small muted">What every open model is measured against.</span> : (
          <ul>{reasons.map((r) => <li key={r} className={BAD.test(r) ? "bad" : "good"}><Icon name={BAD.test(r) ? "x" : "check"} size={13} /><span>{r}</span></li>)}</ul>
        )}
      </div>
    </div>
  );
}

function Row({ m, a, open, setOpen, best }: { m: ModelResult; a: A; open: number; setOpen: (i: number) => void; best: boolean }) {
  return (
    <>
      <div className={`mx-name ${best ? "best" : ""}`}>
        <b>{m.name}</b>
        <span className="small muted">{m.current ? "your model now" : best ? "best open model" : "open model"}</span>
      </div>
      <div className="mx-cells">
        {a.tests.map((t, i) => {
          const c = a.grid[m.id]?.[t.id];
          const k = c?.kind ?? "missing";
          return <button key={t.id} className={`tile ${k} ${i === open ? "on" : ""}`} onClick={() => setOpen(i)}
            aria-label={`${t.id} on ${m.name}: ${WORD[k]}`} title={`${t.id}: ${c?.detail ?? WORD[k]}`} />;
        })}
      </div>
      <div className="mx-side">
        <span className="num"><b>{m.passed}</b><span className="faint">/{m.total}</span></span>
        <span className="small muted num">{usd(m.monthly_cost)}/mo · {secs(m.median_ms)}</span>
        {m.verdict ? <span className={`badge ${VERDICT[m.verdict][1]}`}>{VERDICT[m.verdict][0]}</span> : <span className="badge outline">Baseline</span>}
      </div>
    </>
  );
}

function TestDetail({ a, index, onStep }: { a: A; index: number; onStep: (d: number) => void }) {
  const t = a.tests[index];
  return (
    <div className="detail fade" key={t.id}>
      <div className="detail-head">
        <div className="stack" style={{ gap: 6 }}>
          <span className="small muted">Test {index + 1} of {a.tests.length}</span>
          <span className="row" style={{ gap: 8 }}>
            <b className="detail-id">{t.id}</b>
            {t.critical && <span className="badge bad"><span className="crit-pin" style={{ position: "static" }} />Critical</span>}
            {t.tags.map((g) => <span key={g} className="badge">{g}</span>)}
          </span>
        </div>
        <div className="row" style={{ gap: 4 }}>
          <button className="btn quiet icon" disabled={index === 0} onClick={() => onStep(-1)} aria-label="Previous test"><Icon name="prev" size={15} /></button>
          <button className="btn quiet icon" disabled={index === a.tests.length - 1} onClick={() => onStep(1)} aria-label="Next test"><Icon name="chev" size={15} /></button>
        </div>
      </div>
      <div className="detail-body">
        <div className="given">
          <span className="te-h">Input</span>
          <dl className="kvlist">{Object.entries(t.input).map(([k, v]) => <div key={k}><dt className="mono">{k}</dt><dd>{v || <span className="faint">(empty)</span>}</dd></div>)}</dl>
          <span className="te-h">A right answer</span>
          <ul className="expect">{t.expect.map((e, i) => <li key={i}><Icon name="check" size={13} />{describe(e)}</li>)}</ul>
        </div>
        <div className="answers">
          {a.models.map((m) => <Answer key={m.id} name={m.name} current={m.current} cell={a.grid[m.id]?.[t.id]} />)}
        </div>
      </div>
    </div>
  );
}

function Answer({ name, current, cell }: { name: string; current: boolean; cell?: Cell }) {
  const [full, setFull] = useState(false);
  const k = cell?.kind ?? "missing";
  const text = cell?.answer ?? "";
  const long = text.length > 600;
  return (
    <div className={`ans ${k}`}>
      <div className="ans-head">
        <span className="row" style={{ gap: 8 }}><Mark kind={k} size={12} /><b>{name}</b>{current && <span className="small muted">now</span>}</span>
        <span className={`ans-k ${k}`}>{WORD[k]}</span>
      </div>
      {k !== "pass" && cell?.detail && <span className="ans-why">{cell.detail.replace(/^[^:]+:\s*/, "")}</span>}
      {text ? (
        <>
          <pre className={`ans-text ${full ? "full" : ""}`}>{text}</pre>
          {long && <button className="btn quiet" style={{ alignSelf: "flex-start" }} onClick={() => setFull((f) => !f)}>{full ? "Show less" : "Show the whole answer"}</button>}
        </>
      ) : <span className="small faint">{k === "cutoff" ? "The model used all its room thinking and wrote no answer." : "No answer text."}</span>}
      {cell?.ms != null && <span className="small faint num">{secs(cell.ms)}{cell.cost != null ? ` · ${usd(cell.cost, 4)}` : ""}</span>}
    </div>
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
