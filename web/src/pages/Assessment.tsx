import { Fragment, type ReactNode, type UIEvent, useCallback, useEffect, useState } from "react";
import { api, callText, finish, q, type Assessment as A, type Cell, type Kind, type ModelResult, type Out, secs, times, type TimeSplit, usd } from "../api";
import { arrows, Band, Desk, Foot, Note } from "../Desk";
import { Engraving } from "../Engraving";
import { grouped, type Listed } from "../groups";
import Method from "../Method";
import { Icon, Logo, Mark, OUTCOME, Spinner, Tile } from "../ui";
import SizeFit, { useSizes } from "./SizeFit";

const VERDICT = { replace: ["Match", "good"], close: ["Match", "good"], not_yet: ["Not ready", "bad"], unclear: ["No verdict", "none"] } as const;
const RANK = { replace: 0, close: 1, not_yet: 2, unclear: 2 } as const;
/** Yours first, then the best verdict, then the most tests right. The same order everywhere on the page. */
const ordered = (models: ModelResult[]) => [...models].sort((x, y) => Number(y.current) - Number(x.current)
  || RANK[x.verdict ?? "unclear"] - RANK[y.verdict ?? "unclear"] || y.passed - x.passed);
type Filter = "all" | "differ" | "critical";
type Jump = (test: string, who?: string) => void;
const PICKED = "Side by side"; // the models you picked, as a choice in the test breakdown

export default function Assessment({ kind, root, runId, onGo }: { kind: Kind; root: string; runId: string; onGo: (step: number) => void }) {
  const [a, setA] = useState<A | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [method, setMethod] = useState(false);
  const [open, setOpen] = useState(-1); // none chosen yet: the first in the list
  const [filter, setFilter] = useState<Filter>("all");
  const [set, setSet] = useState(PICKED); // whose answers the test breakdown shows
  const [at, setAt] = useState("verdict"); // the section being read

  const load = useCallback(() => api<A>(`/api/assessment/${runId}?${q({ path: root })}`).then((x) => setA({ ...x, models: ordered(x.models) })).catch((e) => setError(e.message)), [root, runId]);
  useEffect(() => { load(); }, [load]);
  const fit = useSizes(root, runId, load);

  if (!a) return (
    <Desk phone="only" side={<h2>In this assessment</h2>} foot={<Foot say={error ? "Nothing to show" : <span className="live"><Spinner />Grading the answers</span>} />}>
      <Band kicker="Assessment" title={error ? "This run can't be opened" : "Grading the answers"} />{error && <Note title="That didn't work." tone="bad">{error}</Note>}</Desk>
  );

  const cur = a.models.find((m) => m.current)!;
  const best = a.models.find((m) => m.id === a.best);
  const visit = (id: string) => { document.getElementById(id)?.scrollIntoView({ behavior: "smooth" }); setAt(id); };
  const jump: Jump = (test, who = PICKED) => { setSet(who); setFilter("all"); setOpen(Math.max(0, a.tests.findIndex((t) => t.id === test))); visit("every-test"); };
  const critCount = a.tests.filter((t) => t.critical).length;
  // the models you picked, and any other size that turned out to be the one to use; the rest are under "The right size"
  const fits = new Set(fit.sizes?.families.map((f) => f.fit));
  const main = a.models.filter((m) => !m.size_only || m.id === a.best || fits.has(m.id));
  const many = main.length > 1;
  const matches = main.filter((m) => m.verdict === "replace" || m.verdict === "close").length;
  /** Who the test breakdown shows at a time: all of them at once would be too many columns to read. */
  const sets: [string, ModelResult[]][] = [[PICKED, main], ...(a.models.length > main.length ? fit.sizes?.families ?? [] : [])
    .map((f): [string, ModelResult[]] => [f.name, [cur, ...f.rows.flatMap((r) => a.models.find((m) => m.id === r.id) ?? [])]])];
  const right = fit.sizes?.families.filter((f) => f.fit).map((f) => f.rows.find((r) => r.id === f.fit)!.name) ?? [];
  const differ = a.tests.filter((t) => new Set(main.map((m) => a.grid[m.id]?.[t.id]?.kind === "pass")).size > 1).length;
  const faster = best && times(best.median_ms, cur.median_ms, "faster", "the wait");

  /** Every section, with what it found, so the list on the left is a summary too. */
  const parts: [id: string, icon: string, name: string, found: string][] = [
    ["verdict", "target", "Verdict", best ? (best.verdict === "not_yet" ? `Keep ${cur.name}` : best.name) : a.health ? "Fix the tests first" : "No match yet"],
    ...(many ? [["compare", "scale", "Side by side", `${matches} of ${main.length - 1} open model${main.length === 2 ? "" : "s"} match${matches === 1 ? "es" : ""}`] as [string, string, string, string]] : []),
    ...(fit.sizes?.families.length || fit.left !== null ? [["size", "sizes", "The right size", fit.left !== null ? "Testing the other sizes" : fit.sizes?.offer ? `${fit.sizes.offer.sizes} more to test` : right.length ? right.join(", ") : "None does the job yet"] as [string, string, string, string]] : []),
    ...(a.out.length ? [["outs", "rule", "Out in the tryout", `${a.out.length} went no further`] as [string, string, string, string]] : []),
    ...(many && main.some((m) => m.time) ? [["timing", "clock", "Where the time goes", faster ? `${best.name}: ${faster.text}` : `${main.length} models timed`] as [string, string, string, string]] : []),
    ["every-test", "check", "Test breakdown", differ ? `Models disagree on ${differ} of ${a.tests.length}` : `${a.tests.length} tests, all agree`],
    ["next", "arrow", "What to do next", a.next.title],
  ];
  const follow = (e: UIEvent<HTMLDivElement>) => { // mark the section being read, and the last one at the very end
    const box = e.currentTarget, line = box.getBoundingClientRect().top + box.clientHeight / 3;
    const read = parts.filter(([id]) => (document.getElementById(id)?.getBoundingClientRect().top ?? Infinity) <= line).pop()?.[0] ?? "verdict";
    setAt(box.scrollTop + box.clientHeight >= box.scrollHeight - 4 ? "next" : read);
  };

  return (
    <Desk phone="only" onScroll={follow}
      side={<>
        <h2>In this assessment</h2>
        <div className="side-scroll"><ul onKeyDown={arrows}>{parts.map(([id, icon, name, found]) => (
          <li key={id}><button aria-current={at === id || undefined} onClick={() => visit(id)}><span className="art"><Icon name={icon} size={18} /></span><b>{name}</b><small className="say" title={found}>{found}</small></button></li>))}</ul></div>
      </>}
      foot={
        <Foot say={a.workload} more={`${a.tests.length} tests, graded by fixed rules.${a.offline ? " Demo mode: the answers are made up." : ""}`}>
          <button className="btn" onClick={() => setMethod(true)}>How grading works</button>
          <button className="btn go" onClick={() => visit("next")}>{a.switch ? "Try this call" : "What to do next"}<Icon name="arrow" size={17} /></button>
        </Foot>}>
      <Method open={method} onClose={() => setMethod(false)} start="grades" />
      <section id="verdict">
        <Band tall kicker={`Assessment of ${a.workload}`} title={a.headline} art={<Engraving kind={kind} id={a.workload} wide />}><p className="sub">{a.subline}</p></Band>
        {best && <Swap a={a} best={best} cur={cur} jump={jump} />}
        {best && best.verdict !== "not_yet" && !!best.shared?.length && (
          <Note title={`Both models get ${best.shared.length === 1 ? "this critical test" : "these critical tests"} wrong:`} tone="warn">
            {best.shared.map((t, i) => <Fragment key={t}>{i > 0 && ","}<button className="link" onClick={() => jump(t)}>{t}</button></Fragment>)}. Switching won't fix {best.shared.length === 1 ? "it" : "them"}, but it's worth reading what each one answered.</Note>
        )}
        {a.fidelity && <Note title="Not exactly your app's call." tone="warn">{a.fidelity}</Note>}
        {a.old_tests && <Note title="An older run." tone="warn">{a.old_tests} Run it again for a result that won't change.</Note>}
        {a.first_step && <Note title="First step only.">These tests check each model's first reply, before any tool has run. What your app does after that wasn't tested.</Note>}
      </section>

      {many && (
        <section className="part" id="compare">
          <Head icon="scale" title="Side by side"><p>{a.out.length ? "The finalists took every test." : "Every model took the same tests."} Red marks where one falls behind yours.</p>
            {a.brought_back.map((b) => <p key={b.id}><b>{b.name}</b> is here because you chose it. The tryout had put it out: {b.why.charAt(0).toLowerCase() + b.why.slice(1)}.</p>)}</Head>
          <Compare a={{ ...a, models: main }} cur={cur} critCount={critCount} />
        </section>
      )}
      <SizeFit a={a} {...fit} show={(family, test) => { if (test) return jump(test, family); setSet(family); setFilter("differ"); setOpen(-1); visit("every-test"); }} />
      {a.out.length > 0 && <WentOut a={a} root={root} onDone={load} />}
      {many && <Timing models={main} note={a.speed_note} />}
      <EveryTest a={a} sets={sets} set={set} setSet={setSet} open={open} setOpen={setOpen} filter={filter} setFilter={setFilter} />
      <Next a={a} onGo={onGo} jump={jump} />
    </Desk>
  );
}

/** The bar that opens each section, with the icon it has in the list on the left. */
function Head({ icon, title, legend, children }: { icon: string; title: string; legend?: ReactNode; children: ReactNode }) {
  return <header><span className="art"><Icon name={icon} size={18} /></span><div><h2>{title}</h2>{children}</div>{legend}</header>;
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
      await finish(root, a.run_id, setLeft);
      await onDone();
    } catch (e) { setError((e as Error).message); }
    finally { setGoing(null); }
  };

  return (
    <section className="part outs" id="outs">
      <Head icon="rule" title="Out in the tryout"><p>These took {a.tryout.length} tests and went no further. Three tests can be bad luck, so you can give any of them the rest.</p></Head>
      {error && <Note title="That didn't work." tone="bad">{error}</Note>}
      {a.out.map((o) => {
        const cells = a.tryout.map((t) => [t, a.grid[o.id]?.[t]] as const);
        const wrong = cells.filter(([, c]) => c && c.kind !== "pass");
        return (
          <details key={o.id}>
            <summary>
              <Logo name={o.name} size={26} /><b>{o.name}</b>
              <span className="marks" role="img" aria-label={`${o.passed} of ${o.total} right`}>{cells.map(([t, c]) => <Mark key={t} kind={c?.kind ?? "missing"} size={20} />)}</span>
              <span className="because">{o.why}</span>
              <Icon name="chev" size={15} />
            </summary>
            <div className="o-body">
              {wrong.length > 0 && (
                <ul>
                  {wrong.map(([t, c]) => (
                    <li key={t}><Mark kind={c!.kind} size={18} />
                      <div><b>{t}</b> {t === o.test ? "critical, " : ""}{(OUTCOME[c!.kind] ?? c!.kind).toLowerCase()}
                        <code>{c!.calls?.length ? c!.calls.map((x) => callText(x.name, x.arguments)).join(", ") : c!.answer || "(no answer)"}</code></div></li>
                  ))}
                </ul>
              )}
              {o.rest_calls > 0 && (
                <p className="give">
                  <button className="btn sm" disabled={going !== null} onClick={() => give(o)}>{going === o.id ? <><Spinner />{left ? `${left} to go` : "Grading"}</> : "Give it the full test"}</button>
                  {o.rest_calls} more calls{a.models.length === 1 ? ", half of them to your model" : ""}{o.rest_usd > 0 ? `, at most ${usd(o.rest_usd)}` : ""}
                </p>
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
      <section className="part nx" id="next">
        <Head icon="arrow" title={step.title}><p>{step.text}</p></Head>
        <div className="nx-say"><button className="btn sm" onClick={go}>{label}<Icon name="arrow" size={14} /></button></div>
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
    <section className={`part nx ${s.code ? "with-code" : ""}`} id="next">
      <Head icon="arrow" title={step.title}><p>{step.text}</p></Head>
      <div className="nx-say">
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
  return <button className="btn sm" onClick={copy}><Icon name={done ? "check" : "copy"} size={13} />{done ? "Copied" : "Copy code"}</button>;
}

/** What changes if every call moved: the four figures to decide on, each beside today's. When the
 *  verdict is to stay, they are for a model you were told not to use, so they say whose they are
 *  and start with what rules it out. */
function Swap({ a, best, cur, jump }: { a: A; best: ModelResult; cur: ModelResult; jump: Jump }) {
  const crit = new Set(a.tests.filter((t) => t.critical).map((t) => t.id));
  const broken = [...(best.broken ?? [])].sort((x, y) => Number(crit.has(y)) - Number(crit.has(x)));
  const critBroken = broken.filter((id) => crit.has(id)).length;
  const monthly = best.monthly_cost != null && cur.monthly_cost != null;
  const cost = (m: ModelResult) => (monthly ? m.monthly_cost : m.cost_per_call);
  const money = (m: ModelResult) => usd(cost(m), !monthly ? 4 : (cost(m) ?? 0) >= 1000 ? 0 : 2);
  const keep = best.verdict === "not_yet";
  const more = best.passed - cur.passed, slowest = Math.max(cur.median_ms ?? 0, best.median_ms ?? 0);
  const figs: { k: string; was: ReactNode; now: string; d: { text: string; tone: string } | null; bars?: boolean }[] = [
    { k: "Tests right", was: cur.passed, now: `${best.passed}/${best.total}`, d: { text: more === 0 ? "the same" : `${Math.abs(more)} ${more > 0 ? "more" : "fewer"}`, tone: more > 0 ? "good" : more < 0 ? "bad" : "same" } },
    { k: monthly ? "Cost a month" : "Cost a call", was: money(cur), now: money(best), d: times(cost(best), cost(cur), "cheaper", "the cost") },
    ...(a.priority === "first_word" ? [{ k: "First word", was: secs(cur.first_word_ms), now: secs(best.first_word_ms), d: times(best.first_word_ms, cur.first_word_ms, "faster", "the wait") }] : []),
    { k: "Answer time", was: secs(cur.median_ms), now: secs(best.median_ms), d: times(best.median_ms, cur.median_ms, "faster", "the wait"), bars: true },
  ];
  const mistakes = (
    <div><dt>New mistakes</dt><dd>{broken.length}{broken.length === 0 && !keep && <em className="good">nothing breaks</em>}<small>right today, wrong after</small>
      {broken.length > 0 && <button className="link red" onClick={() => jump(broken[0])}>{critBroken ? `${critBroken} critical` : broken.length === 1 ? "See it" : "See them"}<Icon name="arrow" size={13} /></button>}</dd></div>
  );
  return (
    <>
      {keep && <header className="closest"><Logo name={best.name} size={36} /><div><small>The closest open model</small><h2>{best.name}</h2></div><span className="cd-status bad">{VERDICT.not_yet[0]}</span></header>}
      <dl className="figs swap">
        {keep && mistakes}
        {figs.map((x) => (
          <div key={x.k}><dt>{x.k}</dt><dd>{x.now}{x.d && <em className={x.d.tone}>{x.d.text}</em>}<small>{cur.name}: {x.was}</small>
            {x.bars && <span className="bars"><TimeBar m={best} max={slowest} /><TimeBar m={cur} max={slowest} /></span>}</dd></div>
        ))}
        {!keep && mistakes}
      </dl>
      <p className="fine">If every {a.first_step ? "first step" : "call"} moved to {best.name}{monthly && a.calls_per_month ? `: ${a.calls_per_month.toLocaleString()} a month` : ""}. Answer time is the median.</p>
    </>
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
    <section className="part tm" id="timing">
      <Head icon="clock" title="Where the time goes" legend={<div className="tm-key"><span><i className="wait" />Waiting</span>{thought && <span><i className="think" />Thinking</span>}<span><i className="write" />Writing</span></div>}>
        <p>{note ?? "A typical answer from each model, on the same time scale."}</p>
      </Head>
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
      <p className="fine">Waiting is the network, the host's queue and reading your prompt. They can't be told apart from here.{hidden && " Where thinking is joined to waiting, the host didn't show when it began."} The cost of right answers includes what the wrong ones cost.</p>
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
        const critOk = a.tests.filter((t, i) => t.critical && kind(m, i) === "pass").length;
        const checks: [label: string, n: number, of: number, behind?: boolean][] = [
          ["Your right answers kept", kept, cur.passed, kept < cur.passed],
          ...(critCount ? [["Critical tests right", critOk, critCount, !!m.critical?.length] as [string, number, number, boolean]] : []),
          ["Finished answers", m.total - m.errors - m.cutoff, m.total, m.errors + m.cutoff > 0],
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
              {checks.map(([label, n, of, behind]) => (
                <div key={label}><dt>{m.current && label.startsWith("Your") ? "Right answers to match" : label}</dt><dd className={!m.current && !a.health && behind ? "no" : ""}>{n}<span>/{of}</span></dd></div>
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
function EveryTest({ a: whole, sets, set, setSet, open, setOpen, filter: wanted, setFilter }: { a: A; sets: [string, ModelResult[]][]; set: string; setSet: (name: string) => void; open: number; setOpen: (i: number) => void; filter: Filter; setFilter: (f: Filter) => void }) {
  const [shownSet, models] = sets.find(([name]) => name === set) ?? sets[0];
  const a = { ...whole, models };
  const kind = (m: ModelResult, id: string) => a.grid[m.id]?.[id]?.kind ?? "missing";
  const groups = grouped(a.tests);
  const all = groups.flatMap((g) => g.tests);
  const views = {
    all, critical: all.filter(({ t }) => t.critical),
    differ: all.filter(({ t }) => new Set(a.models.map((m) => kind(m, t.id) === "pass")).size > 1),
  };
  const filter = views[wanted].length ? wanted : "all"; // these models may agree on every test
  const list = views[filter];
  const at = Math.max(0, list.findIndex((x) => x.i === open));
  const cur = list[at];
  const used = Object.keys(OUTCOME).filter((k) => a.models.some((m) => a.tests.some((t) => kind(m, t.id) === k)));
  const right = (m: ModelResult, tests: Listed<A["tests"][number]>[]) => tests.filter(({ t }) => kind(m, t.id) === "pass").length;
  const crit = filter === "critical" ? [] : list.filter(({ t }) => t.critical);
  const cols = { gridTemplateColumns: `minmax(0, 1fr) repeat(${a.models.length}, 44px)` };
  return (
    <section className="part" id="every-test">
      <Head icon="check" title="Test breakdown" legend={<div className="mk-key">{used.map((k) => <span key={k}><Mark kind={k} size={16} />{OUTCOME[k]}</span>)}</div>}>
        <p>Every answer to every test. Choose one to read what each model said.</p>
      </Head>
      <div className="et-tools"><div className="seg" role="group" aria-label="Filter tests">
        {([["all", "All"], ["differ", "Models disagree"], ["critical", "Critical"]] as const).filter(([k]) => k === "all" || views[k].length > 0).map(([k, label]) => (
          <button key={k} aria-pressed={filter === k} onClick={() => setFilter(k)}>{label} <i>{views[k].length}</i></button>
        ))}
      </div>
      {sets.length > 1 && <div className="seg" role="group" aria-label="Models to show">{sets.map(([name], i) => (
        <button key={name} aria-pressed={shownSet === name} onClick={() => setSet(name)}>{i ? `${name} sizes` : name}</button>))}</div>}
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
      <p className="fine">Raw requests and responses are saved in <code>{a.raw}</code></p>
    </section>
  );
}

function TestDetail({ a, index, pos, onPrev, onNext }: { a: A; index: number; pos: string; onPrev?: () => void; onNext?: () => void }) {
  const t = a.tests[index];
  return (
    <div className="et-detail fade" key={t.id}>
      <div className="et-top">
        <div><h3>{t.id}</h3><p>{t.critical && <em>Critical</em>}{t.tags.join(", ").replace(/-/g, " ")}</p></div>
        <span>{pos}</span>
        <button className="turn" disabled={!onPrev} onClick={onPrev} aria-label="Previous test"><Icon name="prev" size={15} /></button>
        <button className="turn" disabled={!onNext} onClick={onNext} aria-label="Next test"><Icon name="chev" size={15} /></button>
      </div>
      <dl className="et-ask">
        {Object.entries(t.input).map(([k, v]) => <div key={k}><dt>{Object.keys(t.input).length > 1 ? k : "Input"}</dt><dd>{v || <i>(empty)</i>}</dd></div>)}
        <div className="key"><dt>Right answer</dt><dd>{t.expect.map((e, i) => <span key={i}>{describe(e)}</span>)}</dd></div>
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
        <Logo name={name} size={22} /><b>{name}</b>{current && <small>your model now</small>}
        <span className={`ea-kind ${k}`}><Mark kind={k} size={16} />{OUTCOME[k]}</span>
        {cell?.ms != null && <small>{secs(cell.ms)}{cell.cost != null ? `, ${usd(cell.cost, 4)}` : ""}</small>}
      </div>
      {k !== "pass" && cell?.detail && <p className="ea-why">{cell.detail.replace(/^[^:]+:\s*/, "")}</p>}
      {calls.map((c, i) => <Called key={i} name={c.name} raw={c.arguments} />)}
      {text ? (
        <>
          <pre className={`ans-text ${long && !full ? "clip" : ""}`}>{text}</pre>
          {long && <button className="link" onClick={() => setFull((f) => !f)}>{full ? "Show less" : "Show the whole answer"}</button>}
        </>
      ) : calls.length > 0 ? null : <p className="ea-why">{k === "cutoff" ? "The model used all its room thinking and wrote no answer." : "It sent back no text."}</p>}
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
