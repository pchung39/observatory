// Which size of a model fits the job: every size it comes in, small to large, on the same tests. Before the other
// sizes are tested this says what that takes. After, it names the one that fits and what broke the rest.

import { useCallback, useEffect, useState } from "react";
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
/** Wide enough to tell 9B from 27B, and still fit 2,400B: the width follows the size on a log scale. */
const disc = (b: number) => Math.round(10 + 10 * Math.log10(Math.max(1, b)));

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
      {families.length > 0 && <p className="fine">8B means 8 billion parameters.{families.some((f) => f.rows.some((r) => r.active_b)) && " “Active” is the part that works on each word, so a model with a small active part can be faster and cheaper than its size suggests."}</p>}
    </section>
  );
}

function Family({ f, a, running }: { f: SizeFamily; a: Assessment; running: boolean }) {
  return (
    <div className="sz-fam">
      <div className="sz-say"><Logo name={f.rows[0].model} size={30} /><div><h3>{f.title ?? f.name}</h3>{f.text && <p>{f.text}</p>}
        {f.fit && a.best && a.best !== f.fit && !f.rows.some((r) => r.id === a.best) && <p>{a.models.find((m) => m.id === a.best)?.name} is still the better match overall.</p>}</div></div>
      <ul>{f.rows.map((r) => <Size key={r.model} r={r} fit={f.fit === r.id && !!r.id} m={a.models.find((m) => m.id === r.id && r.state === "tested")} a={a} running={running} />)}</ul>
      {f.note && <Note title="Add tests to be sure.">{f.note}</Note>}
    </div>
  );
}

/** What kinds of test it got wrong, the most first. */
function broke(a: Assessment, m: ModelResult): string {
  const missed = new Set(a.tests.filter((t) => a.grid[m.id]?.[t.id]?.kind !== "pass").map((t) => t.id));
  return grouped(a.tests).map((g) => [g.name, g.tests.filter(({ t }) => missed.has(t.id)).length] as const).filter(([, n]) => n > 0)
    .sort((x, y) => y[1] - x[1]).map(([name, n]) => `${name} ${n}`).join(", ");
}

function Size({ r, fit, m, a, running }: { r: SizeRow; fit: boolean; m?: ModelResult; a: Assessment; running: boolean }) {
  const w = disc(r.size_b), [size, active] = r.label.split(", "), missed = m ? broke(a, m) : "";
  const status = fit ? "Right size" : r.state === "tested" ? (r.match ? "Match" : "Not ready") : r.state === "ready" ? (running ? "Testing" : "Not tested") : "Can't be tested";
  return (
    <li className={fit ? "fit" : r.state}>
      <span className="sz-disc" aria-hidden="true"><i className={m ? (r.match ? "yes" : "no") : ""} style={{ width: w, height: w }} /></span>
      <span className="sz-name"><b>{size}</b>{active && <em>{active}</em>}<small>{r.name}</small></span>
      {m ? (
        <>
          <span className="sz-num"><b>{m.passed}<i>/{m.total}</i></b><small>{missed ? `Missed: ${missed}` : "tests right"}</small></span>
          <span className="sz-num"><b>{usd(m.monthly_cost ?? m.cost_per_call, m.monthly_cost == null ? 4 : 2)}</b><small>{m.monthly_cost == null ? "a call" : "a month"}</small></span>
          <span className="sz-num"><b>{secs(a.priority === "first_word" ? m.first_word_ms : m.median_ms)}</b><small>{a.priority === "first_word" ? "to first word" : "an answer"}</small></span>
        </>
      ) : <span className="sz-why">{r.state === "unfit" ? `${r.why!.charAt(0).toUpperCase()}${r.why!.slice(1)}` : r.caution ? `Note: ${r.caution}` : ""}</span>}
      <span className={`sz-status ${r.state === "tested" ? (r.match ? "good" : "bad") : ""}`}>{status}</span>
    </li>
  );
}
