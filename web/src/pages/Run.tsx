import { useEffect, useRef, useState } from "react";
import { api, FINALISTS, q, type Estimate, type RunStatus, secs, usd } from "../api";
import { Bar, Icon, Logo, Mark, OUTCOME, Spinner, Strip } from "../ui";

type Plan = Estimate & { plan?: { deployments: { id: string; name?: string | null }[]; case_ids: string[]; tryout: string[] } };

const clock = (ms: number) => { const s = Math.max(0, Math.round(ms / 1000)); return s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${String(s % 60).padStart(2, "0")}s`; };

export default function Run({ root, workload, onDone }: { root: string; workload: string; onDone: (runId: string) => void }) {
  const [budget, setBudget] = useState(1);
  const [est, setEst] = useState<Plan | null>(null);
  const [status, setStatus] = useState<RunStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [started, setStarted] = useState<number | null>(null);
  const [now, setNow] = useState(Date.now());
  const timer = useRef<number | undefined>(undefined);

  useEffect(() => {
    setError(null);
    api<Plan>(`/api/run/estimate?${q({ path: root, workload, budget_usd: budget })}`).then(setEst).catch((e) => setError(e.message));
  }, [root, workload, budget]);
  useEffect(() => () => window.clearInterval(timer.current), []);
  useEffect(() => {
    if (!started || status?.done) return;
    const t = window.setInterval(() => setNow(Date.now()), 500);
    return () => window.clearInterval(t);
  }, [started, status?.done]);

  const start = async () => {
    setError(null);
    try {
      const { run_id } = await api<{ run_id: string }>("/api/run", { path: root, workload, budget_usd: budget });
      setStarted(Date.now());
      timer.current = window.setInterval(async () => {
        const s = await api<RunStatus>(`/api/run/${run_id}?${q({ path: root })}`);
        setStatus(s);
        if (s.done) { window.clearInterval(timer.current); if (s.error) setError(s.error); }
      }, 700);
    } catch (e) { setError((e as Error).message); }
  };

  const deps = est?.plan?.deployments.map((d) => d.id) ?? Object.keys(status?.names ?? {});
  const tests = est?.plan?.case_ids ?? [];
  const tryout = est?.plan?.tryout ?? [];
  const rest = tests.length - tryout.length;
  const decided = status?.finalists ?? null; // who went on, best first; null until the tryout is over
  const on = tryout.length && decided ? deps.filter((d) => !status?.out[d]).sort((x, y) => decided.indexOf(x) - decided.indexOf(y)) : deps;
  const gone = decided ? deps.filter((d) => status?.out[d]) : [];
  const over = !!est && est.ceiling_usd > budget;
  const planned = status?.planned ?? est?.requests ?? 0;
  const pct = planned ? Math.round(((status?.finished ?? 0) / planned) * 100) : 0;
  const elapsed = started ? now - started : 0;
  const eta = status && status.finished > 0 && !status.done ? (elapsed / status.finished) * (planned - status.finished) : null;
  const spent = status ? Object.values(status.stats).reduce((a, s) => a + s.cost, 0) : 0;
  const cur = status?.stats.current;
  const cutoffs = status ? Object.values(status.stats).reduce((a, s) => a + s.cutoff, 0) : 0;

  const ids = tests.length ? tests : [...new Set(Object.values(status?.cells ?? {}).flatMap((row) => Object.keys(row)))];
  const seen = new Set(Object.values(status?.cells ?? {}).flatMap((row) => Object.values(row)));
  const kinds = ["pass", "wrong", "format", "cutoff", "error"].filter((k) => k === "pass" || k === "wrong" || seen.has(k));

  return (
    <>
      <Bar crumb={<><span>Run</span><Icon name="chev" size={12} /><b>{workload}</b></>}>
        {status && !status.done && <span className="row small muted"><Spinner />Running</span>}
        {status?.done && !status.error && <button className="btn accent" onClick={() => onDone(status.run_id)}>See the assessment<Icon name="arrow" /></button>}
      </Bar>
      <div className="content">
        <section className="intro"><div className="stack">
          <h1>{!status ? "Ready to run" : status.done ? "All answers are in" : !tryout.length ? "Running your tests" : decided ? "The final" : "The tryout"}</h1>
          <p className="lede">{!status ? (tryout.length ? "A quick tryout, then a final. Fixed rules grade each answer as it arrives." : "Every model takes every test. Fixed rules grade each answer as it arrives.")
            : status.done ? (decided?.length === 0 ? "No open model got through the tryout, so the run stopped there." : "Every answer is graded and saved, failed calls included.")
              : !tryout.length ? "Every model is taking the same tests. Failed calls are kept and shown."
                : decided ? `The best ${decided.length === 1 ? "one takes" : `${decided.length} take`} the other ${rest} tests, next to your model.`
                  : `Every model takes the same ${tryout.length} tests. The best ${FINALISTS} go on.`}</p>
        </div></section>
        {error && <p className="problem" role="alert">{error}</p>}

        {est && !status && (
          <section className="panel">
            <div className="ph"><div className="stack"><h2>What it will cost</h2><p>{est.destinations.every((d) => d.startsWith("offline")) ? "Demo mode: nothing is sent." : `Your tests go to ${est.destinations.join(", ")}${est.hosts.length ? `, which passes them to ${est.hosts.join(", ")}` : ""}.`}</p></div></div>
            {tryout.length > 0 && (
              <ol className="legs">
                <li><b>Tryout</b><span>All {deps.length} models take your {tryout.length} most telling tests: {tryout.map((t, i) => <span key={t}>{i > 0 && ", "}<code>{t}</code></span>)}.</span></li>
                <li><b>Final</b><span>The best {FINALISTS} and your model take the other {rest}. A model that misses a critical test yours got right goes out.</span></li>
              </ol>
            )}
            <div className="stats">
              <div className="stat"><span className="k">Requests</span><span className="v">{est.requests}</span><span className="d">{tryout.length ? `at most: ${deps.length} × ${tryout.length}, then ${FINALISTS + 1} × ${rest}` : `${tests.length} tests × ${deps.length} models`}</span></div>
              <div className="stat"><span className="k">Typical cost</span><span className="v">{usd(est.typical_usd, 2)}</span><span className="d">for answers of a usual length</span></div>
              <div className="stat"><span className="k">At most</span><span className="v">{usd(est.ceiling_usd, 2)}</span><span className="d">if every answer is as long as allowed</span></div>
            </div>
            <div className="pf">
              <label className="row small" style={{ gap: 10 }}>Don't start if it could cost more than
                <span className="row" style={{ gap: 4 }}>$<input className="field num" type="number" min={0.01} step={0.5} value={budget}
                  onChange={(e) => setBudget(Number(e.target.value))} style={{ width: 96 }} /></span></label>
              <span className="row">{over && <span className="small is-bad">It could cost up to {usd(est.ceiling_usd, 2)}</span>}
                <button className="btn accent" onClick={start} disabled={over}>{tryout.length ? "Start the tryout" : `Run ${est.requests} requests`}<Icon name="arrow" /></button></span>
            </div>
          </section>
        )}

        {status && (
          <>
            <section className="night watch">
              <div className="watch-top">
                <p className="watch-count"><b>{status.finished}</b> of {planned} answers in</p>
                <dl className="watch-now">
                  <div><dt>Time so far</dt><dd>{clock(elapsed)}</dd></div>
                  <div><dt>Time left</dt><dd>{status.done ? "Done" : eta != null ? `~${clock(eta)}` : "…"}</dd></div>
                  <div><dt>Spent</dt><dd>{usd(spent, 2)}{!!est?.typical_usd && <span> of ~{usd(est.typical_usd, 2)}</span>}</dd></div>
                </dl>
              </div>
              <div className="watch-bar" role="progressbar" aria-label="Answers in" aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct}><span style={{ width: `${pct}%` }} /></div>
              <ul className="watch-models">
                {on.map((d) => {
                  const s = status.stats[d], name = status.names[d] ?? d;
                  const note = [d === "current" ? "Your model now" : "Open model", s?.cutoff ? `${s.cutoff} cut off` : null, s?.errors ? `${s.errors} no answer` : null].filter(Boolean).join(" · ");
                  return (
                    <li key={d}>
                      <span className="wm-name"><Logo name={name} size={28} /><span><b>{name}</b><span>{note}</span></span></span>
                      <Strip kinds={(tryout.length && !decided?.length ? tryout : ids).map((t) => status.cells[d]?.[t])} names={ids} of={ids.length} live={!status.done} />
                      <span className="wm-score"><b>{s?.passed ?? 0}</b> of {s?.answered ?? 0} right</span>
                      <span className="wm-meta">{secs(s?.median_ms)}<br />{usd(s?.cost ?? 0, 3)}</span>
                    </li>
                  );
                })}
              </ul>
              {gone.length > 0 && (
                <div className="watch-out fade">
                  <h2>Out in the tryout</h2>
                  <ul>
                    {gone.map((d) => (
                      <li key={d}>
                        <span className="wm-name"><Logo name={status.names[d] ?? d} size={20} /><b>{status.names[d] ?? d}</b></span>
                        <span className="wo-why"><Strip kinds={tryout.map((t) => status.cells[d]?.[t])} names={tryout} of={ids.length} /><span>{status.out[d]}</span></span>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              <div className="strip-key">{kinds.map((k) => <span key={k}><i className={k} />{OUTCOME[k]}</span>)}</div>
            </section>
            {cur && cur.answered >= 4 && cur.passed * 2 < cur.answered && (
              <div className="callout warn"><Icon name="warn" />
                <span><b>Your current model is missing most tests so far</b> ({cur.passed} of {cur.answered} right). The tests may expect something your
                  app doesn't, or answers may be getting cut off. Check that before you trust the comparison.</span></div>
            )}
            {cutoffs > 0 && (
              <div className="callout plain"><Icon name="info" />
                <span><b>{cutoffs} answer{cutoffs === 1 ? "" : "s"} hit the length limit.</b> They count as cut off, not wrong.</span></div>
            )}

            {status.latest.length > 0 && (
              <section className="panel">
                <div className="ph"><div className="stack"><h2>Latest answers</h2></div></div>
                <ul className="feed">
                  {status.latest.map((l) => (
                    <li key={`${l.model}-${l.test}`} className="fade">
                      <Mark kind={l.kind} size={18} />
                      <div className="stack" style={{ gap: 4, minWidth: 0 }}>
                        <span className="small"><b>{l.name}</b> <span className="muted">on</span> <span className="mono">{l.test}</span>
                          <span className="muted"> · {(OUTCOME[l.kind] ?? l.kind).toLowerCase()} · {secs(l.ms)}</span></span>
                        <span className="excerpt mono">{l.excerpt || "(empty answer)"}</span>
                      </div>
                    </li>
                  ))}
                </ul>
              </section>
            )}
          </>
        )}
      </div>
    </>
  );
}
