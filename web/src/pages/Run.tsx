import { useEffect, useRef, useState } from "react";
import { api, q, type Estimate, type RunStatus, secs, usd } from "../api";
import { Bar, Icon, Legend, Mark, Spinner } from "../ui";

type Plan = Estimate & { plan?: { deployments: { id: string; name?: string | null }[]; case_ids: string[] } };

const clock = (ms: number) => { const s = Math.max(0, Math.round(ms / 1000)); return s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${String(s % 60).padStart(2, "0")}s`; };
const WORD: Record<string, string> = { pass: "right", wrong: "wrong", format: "right value, wrong format", cutoff: "cut off", error: "no answer" };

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
  const planned = status?.planned ?? est?.requests ?? 0;
  const pct = planned ? Math.round(((status?.finished ?? 0) / planned) * 100) : 0;
  const elapsed = started ? now - started : 0;
  const eta = status && status.finished > 0 && !status.done ? (elapsed / status.finished) * (planned - status.finished) : null;
  const spent = status ? Object.values(status.stats).reduce((a, s) => a + s.cost, 0) : 0;
  const cur = status?.stats.current;
  const cutoffs = status ? Object.values(status.stats).reduce((a, s) => a + s.cutoff, 0) : 0;

  return (
    <>
      <Bar crumb={<><span>Run</span><Icon name="chev" size={12} /><b>{workload}</b></>}>
        {!status && est && <button className="btn accent" onClick={start}>Run {est.requests} requests<Icon name="arrow" /></button>}
        {status && !status.done && <span className="row small muted"><Spinner />Running</span>}
        {status?.done && !status.error && <button className="btn accent" onClick={() => onDone(status.run_id)}>See the assessment<Icon name="arrow" /></button>}
      </Bar>
      <div className="content">
        <section className="intro"><div className="stack">
          <h1>{!status ? "Ready to run" : status.done ? "All answers are in" : "Asking every model every test"}</h1>
          <p className="lede">{!status ? "Every test goes to every model. Answers are graded the moment they arrive, by fixed rules, and saved with the raw request and response."
            : "Answers are graded as they arrive. Failed calls are kept and shown, never dropped."}</p>
        </div></section>
        {error && <p className="error" role="alert">{error}</p>}

        {est && !status && (
          <section className="panel">
            <div className="ph"><div className="stack"><h2>The bill, before you run</h2><p>Sent to {est.destinations.join(", ")}.</p></div></div>
            <div className="stats">
              <div className="stat"><span className="k">Requests</span><span className="v">{est.requests}</span><span className="d">{tests.length} tests × {deps.length} models</span></div>
              <div className="stat"><span className="k">Typical cost</span><span className="v">{usd(est.typical_usd, 2)}</span><span className="d">about 4 characters a token</span></div>
              <div className="stat"><span className="k">At most</span><span className="v">{usd(est.ceiling_usd, 2)}</span><span className="d">if every answer runs to the limit</span></div>
            </div>
            <div className="pf">
              <label className="row small" style={{ gap: 10 }}>Refuse to start above
                <span className="row" style={{ gap: 4 }}>$<input className="field num" type="number" min={0.01} step={0.5} value={budget}
                  onChange={(e) => setBudget(Number(e.target.value))} style={{ width: 96 }} /></span></label>
              <button className="btn accent" onClick={start}>Run {est.requests} requests<Icon name="arrow" /></button>
            </div>
          </section>
        )}

        {status && (
          <>
            <section className="panel">
              <div className="live-head">
                <div className="ring" style={{ ["--p" as string]: `${pct}` }} aria-label={`${pct}% done`}><span className="num">{pct}%</span></div>
                <div className="stats flat">
                  <div className="stat"><span className="k">Answered</span><span className="v">{status.finished}<span className="faint">/{planned}</span></span></div>
                  <div className="stat"><span className="k">Elapsed</span><span className="v">{clock(elapsed)}</span></div>
                  <div className="stat"><span className="k">Time left</span><span className="v">{status.done ? "done" : eta != null ? `~${clock(eta)}` : "…"}</span></div>
                  <div className="stat"><span className="k">Spent</span><span className="v">{usd(spent, 2)}</span><span className="d">of about {usd(est?.typical_usd, 2)}</span></div>
                </div>
              </div>
              {cur && cur.answered >= 4 && cur.passed * 2 < cur.answered && (
                <div className="callout warn flush"><Icon name="warn" />
                  <span><b>Your current model is missing most tests so far</b> ({cur.passed} of {cur.answered} right). That usually means the tests ask for
                    something your app does not, or the answers are being cut off. Worth checking before trusting the comparison.</span></div>
              )}
              {cutoffs > 0 && (
                <div className="callout plain flush"><Icon name="info" />
                  <span><b>{cutoffs} answer{cutoffs === 1 ? "" : "s"} ran out of room.</b> They are marked “cut off”, not wrong.</span></div>
              )}
            </section>

            <section className="panel">
              <div className="ph"><div className="stack"><h2>Live scoreboard</h2><p>One square per test, in the same order for every model.</p></div><Legend /></div>
              <div className="lanes">
                {deps.map((d) => {
                  const s = status.stats[d];
                  const row = status.cells[d] ?? {};
                  const ids = tests.length ? tests : Object.keys(row);
                  const next = ids.findIndex((t) => !row[t]);
                  return (
                    <div key={d} className="lane">
                      <div className="lane-name">
                        <b>{status.names[d] ?? d}</b>
                        <span className="small muted">{d === "current" ? "your model now" : "open model"}</span>
                      </div>
                      <div className="lane-score">
                        <span className="num">{s?.passed ?? 0}</span><span className="faint num">/{s?.answered ?? 0}</span>
                        <span className="small muted">right</span>
                      </div>
                      <div className="tiles" role="img" aria-label={`${s?.passed ?? 0} right of ${s?.answered ?? 0} answered`}>
                        {ids.map((t, i) => {
                          const k = row[t];
                          return <span key={t} className={`tile ${k ?? (i === next && !status.done ? "wait" : "")}`} title={`${t}: ${k ? WORD[k] ?? k : "waiting"}`} />;
                        })}
                      </div>
                      <div className="lane-meta small muted">
                        <span className="row" style={{ gap: 4 }}><Icon name="clock" size={13} />{secs(s?.median_ms)}</span>
                        <span>{usd(s?.cost ?? 0, 3)}</span>
                        {!!s?.cutoff && <span className="badge warn">{s.cutoff} cut off</span>}
                        {!!s?.errors && <span className="badge bad">{s.errors} no answer</span>}
                      </div>
                    </div>
                  );
                })}
              </div>
            </section>

            {status.latest.length > 0 && (
              <section className="panel">
                <div className="ph"><div className="stack"><h2>Just in</h2><p>The latest answers, newest first.</p></div></div>
                <ul className="feed">
                  {status.latest.map((l) => (
                    <li key={`${l.model}-${l.test}`} className="fade">
                      <Mark kind={l.kind} size={12} />
                      <div className="stack" style={{ gap: 4, minWidth: 0 }}>
                        <span className="small"><b>{l.name}</b> <span className="muted">on</span> <span className="mono">{l.test}</span>
                          <span className="muted"> · {WORD[l.kind] ?? l.kind} · {secs(l.ms)}</span></span>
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
