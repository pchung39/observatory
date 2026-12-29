// Which size of a model fits the job: every size it comes in, small to large, on the same tests. Before the other
// sizes are tested this says what that takes. After, it names the one that fits and what broke the rest.

import { type CSSProperties, type ReactNode, useCallback, useEffect, useMemo, useState } from "react";
import { api, finish, q, secs, type Assessment, type ModelResult, type SizeCheck, type SizeFamily, type SizeRow, times, usd } from "../api";
import { Note } from "../Desk";
import { grouped, type Listed } from "../groups";
import { Icon, Logo, OUTCOME, Spinner } from "../ui";

/** The sizes of this run's models, and the way to test the rest. `left` is the calls to go while they run. */
export function useSizes(root: string, runId: string, onDone: () => Promise<unknown>) {
  const [sizes, setSizes] = useState<SizeCheck | null>(null);
  const [left, setLeft] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const url = `/api/run/${runId}/sizes`;

  const follow = useCallback(async () => {
    await finish(root, runId, setLeft);
    await onDone();
    setSizes(await api<SizeCheck>(`${url}?${q({ path: root })}`));
  }, [root, runId, url, onDone]);

  useEffect(() => {
    let on = true;
    api<SizeCheck>(`${url}?${q({ path: root })}`).then(async (s) => {
      if (!on) return;
      setSizes(s);
      if (s.running) { setLeft(0); await follow(); setLeft(null); } // the page was reloaded while they ran
    }).catch((e) => { if (on) { setError(e.message); setLeft(null); } });
    return () => { on = false; };
  }, [root, url, follow]);

  const start = async () => {
    setLeft(sizes?.offer?.calls ?? 0); setError(null);
    try { await api(url, { path: root }); await follow(); }
    catch (e) { setError((e as Error).message); }
    finally { setLeft(null); }
  };
  return { sizes, left, error, start };
}

const and = (xs: string[]) => (xs.length < 2 ? xs.join("") : `${xs.slice(0, -1).join(", ")} and ${xs[xs.length - 1]}`);

const FIG = 48, TURN = 2.399963; // the angle that packs a sunflower's seeds
/** The size as a sign: one dot for each billion parameters. If the name says only part of the model works on each word
    (active), the rest is pale. `most` is the biggest size beside it. Small ones get bigger dots, or 9B would be a speck. */
function Dots({ of, active, most }: { of: number; active: number | null; most: number }) {
  const [on, off, dot, box] = useMemo(() => {
    const n = Math.max(1, Math.round(of)), solid = active ? Math.max(1, Math.round(active)) : n, top = Math.max(n, most);
    const step = Math.min(4, ((FIG / 2 - 1) / Math.sqrt(top)) * (top / n) ** 0.25), d = ["", ""];
    for (let i = 0; i < n; i++) {
      const r = step * Math.sqrt(i + 0.5);
      d[i < solid ? 0 : 1] += `M${(FIG / 2 + r * Math.cos(i * TURN)).toFixed(1)} ${(FIG / 2 + r * Math.sin(i * TURN)).toFixed(1)}h0`;
    }
    return [d[0], d[1], step * 1.12, Math.min(FIG, Math.ceil(2 * step * (Math.sqrt(n) + 0.7)))] as const;
  }, [of, active, most]);
  return (
    <svg className="sz-dots" width={box} height={box} viewBox={`${(FIG - box) / 2} ${(FIG - box) / 2} ${box} ${box}`} fill="none" stroke="currentColor" strokeWidth={dot} strokeLinecap="round" aria-hidden="true">
      <path d={on} />{off && <path d={off} opacity={0.32} />}
    </svg>
  );
}

/** What became of one test: a tick, a cross, or dots for an answer that never finished. An outline is still to come. */
type Look = "right" | "wrong" | "short" | "wait";
const look = (kind?: string): Look => (kind === "pass" ? "right" : kind === "wrong" || kind === "format" ? "wrong" : "short");
const SHAPE: Record<Look, string> = { right: "M7 2v14", wrong: "M3 5l8 8M11 5l-8 8", short: "M3 9h0M7 9h0M11 9h0", wait: "M7 2v14" };
const Tick = ({ as }: { as: Look }) => <svg className={`sz-tick ${as}`} width="14" height="18" viewBox="0 0 14 18" fill="none" stroke="currentColor" strokeLinecap="round" aria-hidden="true"><path d={SHAPE[as]} /></svg>;

/** Opens the test breakdown on one family, at one test if given. */
export type ShowSizes = (family: string, test?: string) => void;

export default function SizeFit({ a, sizes, left, error, start, show }: { a: Assessment; show: ShowSizes } & ReturnType<typeof useSizes>) {
  if (!sizes && !error) return null;
  const offer = sizes?.offer, running = left !== null, families = sizes?.families ?? [];
  if (!error && !running && !families.length) return null;
  return (
    <section className="part sz" id="size">
      <header><span className="art"><Icon name="sizes" size={18} /></span>
        <div><h2>The right size</h2><p>{offer || running ? `${and(families.map((f) => f.name)) || "Some of these"} come${families.length === 1 ? "s" : ""} in other sizes. A smaller one may do the job for less, or a bigger one may fix what went wrong.`
          : "The same tests at every size, small to large. Choose a mark to read the answers."}</p></div>
        {(offer || running) && <div className="sz-go">
          <button className="btn go" disabled={running} onClick={start}>{running ? <><Spinner />{left ? `${left} call${left === 1 ? "" : "s"} to go` : "Grading"}</> : <>Test {offer!.sizes === 1 ? "the other size" : `${offer!.sizes} more sizes`}<Icon name="arrow" size={17} /></>}</button>
          {offer && !running && <small title={offer.hosts.length ? `Sent to ${and(offer.hosts)}` : undefined}>{offer.calls} calls{offer.max_usd > 0 ? `, at most ${usd(offer.max_usd)}` : ""}</small>}
        </div>}
      </header>
      {error && <Note title="That didn't work." tone="bad">{error}</Note>}
      {families.map((f) => <Family key={f.name} f={f} a={a} running={running} show={show} />)}
      {families.length > 0 && <div className="fine sz-key"><span><Tick as="right" />Right</span><span><Tick as="wrong" />Wrong</span><span><Tick as="short" />No full answer</span>
        <p>One dot is a billion parameters.{families.some((f) => f.rows.some((r) => r.active_b)) && " Pale dots sit out on each word, so that model can be faster and cheaper than its size suggests."}</p></div>}
    </section>
  );
}

function Family({ f, a, running, show }: { f: SizeFamily; a: Assessment; running: boolean; show: ShowSizes }) {
  const cur = a.models.find((m) => m.current)!, most = Math.max(...f.rows.map((r) => r.size_b)), tested = f.rows.filter((r) => r.state === "tested").length;
  const cols = f.rows.map((r) => ({ r, m: a.models.find((m) => m.id === r.id && r.state === "tested"), fit: f.fit === r.id && !!r.id }));
  const groups = grouped(a.tests), first = a.priority === "first_word";
  const why = (r: SizeRow) => (r.state === "unfit" ? `${r.why!.charAt(0).toUpperCase()}${r.why!.slice(1)}.` : r.caution ? `Note: ${r.caution}` : "");
  const cost = (m: ModelResult) => m.monthly_cost ?? m.cost_per_call, wait = (m: ModelResult) => (first ? m.first_word_ms : m.median_ms);

  /** One row of numbers: yours first, then each size and how it compares. */
  const row = (name: string, value: (m: ModelResult) => ReactNode, than?: (m: ModelResult) => string | undefined) => (
    <tr><th scope="row">{name}</th><td className="now">{value(cur)}</td>
      {cols.map(({ r, m, fit }) => <td key={r.model} className={fit ? "fit" : ""}>{m ? <>{value(m)}{than && <small>{than(m)}</small>}</> : <i>–</i>}</td>)}</tr>
  );
  const marks = (m: ModelResult | undefined, r: SizeRow | null, tests: Listed<Assessment["tests"][number]>[]) => (
    <span className="sz-marks">{tests.map(({ t }) => {
      if (!m) return r?.state === "ready" && <Tick key={t.id} as="wait" />;
      const kind = a.grid[m.id]?.[t.id]?.kind ?? "missing", say = `${t.id}${t.critical ? " (critical)" : ""}: ${(OUTCOME[kind] ?? kind).toLowerCase()}`;
      return <button key={t.id} title={say} aria-label={`${m.name}, ${say}`} onClick={() => show(f.name, t.id)}><Tick as={look(kind)} /></button>;
    })}</span>
  );
  return (
    <div className="sz-fam">
      <div className="sz-say"><Logo name={f.rows[0].model} size={36} />
        <div><h3>{(f.title ?? f.name).replace(/ (?=\d)/g, "\u00a0")}</h3><p>{f.text ?? `${f.rows.length} sizes, ${tested} tested so far.`}
          {f.fit && a.best && a.best !== f.fit && !f.rows.some((r) => r.id === a.best) && ` ${a.models.find((m) => m.id === a.best)?.name} is still the better match overall.`}</p></div>
        {tested > 1 && <button className="btn sm" onClick={() => show(f.name)}>Compare answers</button>}</div>
      <div className="sz-scroll"><table className={running ? "busy" : ""} style={{ "--n": f.rows.length } as CSSProperties}>
        <thead><tr><td />
          <th scope="col" className="now"><span className="sz-status">Your model</span><span className="sz-size"><Logo name={cur.name} size={30} /></span><small>{cur.name}</small></th>
          {cols.map(({ r, m, fit }) => {
            const [size, active] = r.label.split(", ");
            const status = fit ? "Right size" : m ? (r.match ? "Match" : "Not ready") : r.state === "ready" ? (running ? "Testing" : "Not tested") : "Can't be tested";
            return (
              <th scope="col" key={r.model} className={`${fit ? "fit" : ""} ${m ? "" : "off"}`}><span className={`sz-status ${m ? (r.match ? "good" : "bad") : ""}`}>{fit && <Icon name="check" size={14} />}{status}</span>
                <span className="sz-size"><b>{size}</b><Dots of={r.size_b} active={r.active_b} most={most} /></span>
                <small>{r.name}{active && !r.name.includes(` A${parseFloat(active)}B`) && `, ${active}`}</small><small>{m ? m.reasons?.[0] : why(r)}</small></th>
            );
          })}</tr></thead>
        <tbody>
          {groups.map((g) => <tr key={g.name} title={g.about || undefined}><th scope="row">{groups.length > 1 ? g.name : "Tests"}</th><td className="now">{marks(cur, null, g.tests)}</td>
            {cols.map(({ r, m, fit }) => <td key={r.model} className={fit ? "fit" : ""}>{marks(m, r, g.tests)}</td>)}</tr>)}
        </tbody>
        <tbody className="sums">
          {row("Tests right", (m) => <>{m.passed}<i>/{m.total}</i></>)}
          {row(cur.monthly_cost == null ? "Cost a call" : "Cost a month", (m) => usd(cost(m), m.monthly_cost == null ? 4 : 2), (m) => times(cost(m), cost(cur), "cheaper", "the cost")?.text)}
          {row(first ? "To first word" : "Time an answer", (m) => secs(wait(m)), (m) => times(wait(m), wait(cur), "faster", "the wait")?.text)}
        </tbody>
      </table></div>
      {f.note && <Note title="Add tests to be sure.">{f.note}</Note>}
    </div>
  );
}
