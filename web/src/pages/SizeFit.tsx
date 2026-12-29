// Which size of a model fits the job: every size it comes in, small to large, on the same tests. Before the other
// sizes are tested this says what that takes. After, it names the one that fits and what broke the rest.

import { type CSSProperties, useCallback, useEffect, useMemo, useState } from "react";
import { api, finish, q, secs, type Assessment, type ModelResult, type SizeCheck, type SizeFamily, type SizeRow, usd } from "../api";
import { Note } from "../Desk";
import { grouped } from "../groups";
import { Icon, Logo, Spinner } from "../ui";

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

const FIG = 152, BIG = 8.5, TURN = 2.399963, RINGS = 9; // the angle that packs a sunflower's seeds
/** The drawing is the number: one dot for each billion parameters. If the name says only part of
    the model works on each word (active), the rest is pale. If it doesn't say, every dot looks the same.
    `most` is the biggest size beside it. Small sizes get slightly bigger dots, or 9B would be a speck next to 397B. */
function Dots({ of, active, most, look }: { of: number; active: number | null; most: number; look: string }) {
  const rings = useMemo(() => {
    const n = Math.max(1, Math.round(of)), on = active ? Math.max(1, Math.round(active)) : n, step = Math.min(BIG, ((FIG / 2 - 3) / Math.sqrt(Math.max(n, most))) * (Math.max(n, most) / n) ** 0.17);
    const out = Array.from({ length: RINGS }, () => ["", ""]);
    for (let i = 0; i < n; i++) {
      const r = step * Math.sqrt(i + 0.5), x = FIG / 2 + r * Math.cos(i * TURN), y = FIG / 2 + r * Math.sin(i * TURN);
      out[Math.floor(Math.sqrt(i / n) * RINGS)][i < on ? 0 : 1] += `M${x.toFixed(1)} ${y.toFixed(1)}h0`;
    }
    return { out, dot: step * 1.12 };
  }, [of, active, most]);
  const box = Math.max(104, Math.min(FIG, 2 * BIG * Math.sqrt(most) + 16)), edge = (FIG - box) / 2; // small families need less room
  return (
    <svg className={`sz-dots ${look}`} viewBox={`${edge} ${edge} ${box} ${box}`} style={{ "--h": `${box}px` } as CSSProperties} fill="none" stroke="currentColor" strokeWidth={rings.dot} strokeLinecap="round" aria-hidden="true">
      {rings.out.map(([on, off], i) => <g key={i} style={{ "--i": i } as CSSProperties}>{on && <path d={on} />}{off && <path d={off} opacity={0.36} />}</g>)}
    </svg>
  );
}

export default function SizeFit({ a, sizes, left, error, start }: { a: Assessment } & ReturnType<typeof useSizes>) {
  if (!sizes && !error) return null;
  const offer = sizes?.offer, running = left !== null, families = sizes?.families ?? [];
  if (!error && !running && !families.length) return null;
  return (
    <section className="part sz" id="size">
      <header><span className="art"><Icon name="sizes" size={18} /></span>
        <div><h2>The right size</h2><p>{offer || running ? `${and(families.map((f) => f.name)) || "Some of these"} come${families.length === 1 ? "s" : ""} in other sizes. A smaller one may do the job for less, or a bigger one may fix what went wrong.`
          : "Every size took the same tests as your model."}</p></div>
        {(offer || running) && <div className="sz-go">
          <button className="btn go" disabled={running} onClick={start}>{running ? <><Spinner />{left ? `${left} call${left === 1 ? "" : "s"} to go` : "Grading"}</> : <>Test {offer!.sizes === 1 ? "the other size" : `${offer!.sizes} more sizes`}<Icon name="arrow" size={17} /></>}</button>
          {offer && !running && <small title={offer.hosts.length ? `Sent to ${and(offer.hosts)}` : undefined}>{offer.calls} calls{offer.max_usd > 0 ? `, at most ${usd(offer.max_usd)}` : ""}</small>}
        </div>}
      </header>
      {error && <Note title="That didn't work." tone="bad">{error}</Note>}
      {families.map((f) => <Family key={f.name} f={f} a={a} running={running} />)}
      {families.length > 0 && <p className="fine">One dot is a billion parameters, so 8B has 8.{families.some((f) => f.rows.some((r) => r.active_b)) && " Where a model's name says only part of it works on each word, that part is solid and the rest is pale. Those models can be faster and cheaper than their size suggests."}</p>}
    </section>
  );
}

function Family({ f, a, running }: { f: SizeFamily; a: Assessment; running: boolean }) {
  const tested = f.rows.filter((r) => r.state === "tested").length, most = Math.max(...f.rows.map((r) => r.size_b));
  return (
    <div className="sz-fam">
      <div className={`sz-plate ${f.rows.length > 5 ? "many" : ""}`} style={{ "--n": f.rows.length } as CSSProperties}>
        <div className="sz-say"><Logo name={f.rows[0].model} size={30} /><h3>{(f.title ?? f.name).replace(/ (?=\d)/g, "\u00a0")}</h3>
          <p>{f.text ?? `${f.rows.length} sizes, ${tested} tested so far.`}</p>
          {f.fit && a.best && a.best !== f.fit && !f.rows.some((r) => r.id === a.best) && <p>{a.models.find((m) => m.id === a.best)?.name} is still the better match overall.</p>}</div>
        <div className="sz-keys" aria-hidden="true">{keys(a).map((k) => <span key={k}>{k}</span>)}</div>
        <ul>{f.rows.map((r) => <Size key={r.model} r={r} most={most} fit={f.fit === r.id && !!r.id} m={a.models.find((m) => m.id === r.id && r.state === "tested")} a={a} running={running} />)}</ul>
      </div>
      {f.note && <Note title="Add tests to be sure.">{f.note}</Note>}
    </div>
  );
}

/** The rows of numbers. They are named once, beside the sizes, and in each size on a phone. */
const keys = (a: Assessment) => ["Tests right", a.models[0]?.monthly_cost == null ? "Cost a call" : "Cost a month", a.priority === "first_word" ? "To first word" : "Time an answer", "Got wrong"];

/** What kinds of test it got wrong, the most first. */
function broke(a: Assessment, m: ModelResult): string {
  const missed = new Set(a.tests.filter((t) => a.grid[m.id]?.[t.id]?.kind !== "pass").map((t) => t.id));
  return grouped(a.tests).map((g) => [g.name, g.tests.filter(({ t }) => missed.has(t.id)).length] as const).filter(([, n]) => n > 0)
    .sort((x, y) => y[1] - x[1]).map(([name, n]) => `${name} ${n}`).join(", ");
}

function Size({ r, most, fit, m, a, running }: { r: SizeRow; most: number; fit: boolean; m?: ModelResult; a: Assessment; running: boolean }) {
  const [size, active] = r.label.split(", "), busy = running && r.state === "ready", names = keys(a);
  const status = fit ? "Right size" : r.state === "tested" ? (r.match ? "Match" : "Not ready") : r.state === "ready" ? (running ? "Testing" : "Not tested") : "Can't be tested";
  const why = r.state === "unfit" ? `${r.why!.charAt(0).toUpperCase()}${r.why!.slice(1)}` : r.caution ? `Note: ${r.caution}` : "";
  return (
    <li className={fit ? "fit" : r.state}>
      <span className={`sz-status ${r.state === "tested" ? (r.match ? "good" : "bad") : ""}`}>{fit && <Icon name="check" size={14} />}{status}</span>
      <Dots key={m ? "tested" : "waiting"} of={r.size_b} active={r.active_b} most={most} look={m ? (r.match ? "yes" : "no") : busy ? "busy" : "wait"} />
      <span className="sz-name"><b>{size}</b><small>{r.name}</small>{active && <small>{active}</small>}</span>
      {m ? (
        <dl>
          <div><dt>{names[0]}</dt><dd>{m.passed}<i>/{m.total}</i></dd></div>
          <div><dt>{names[1]}</dt><dd>{usd(m.monthly_cost ?? m.cost_per_call, m.monthly_cost == null ? 4 : 2)}</dd></div>
          <div><dt>{names[2]}</dt><dd>{secs(a.priority === "first_word" ? m.first_word_ms : m.median_ms)}</dd></div>
          <div className="sz-broke"><dt>{names[3]}</dt><dd>{broke(a, m) || "Nothing"}</dd></div>
        </dl>
      ) : why ? <p className="sz-why">{why}</p> : <dl className="none" aria-hidden="true">{names.map((k) => <div key={k}><dd>–</dd></div>)}</dl>}
    </li>
  );
}
