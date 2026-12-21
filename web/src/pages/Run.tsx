import { useEffect, useRef, useState } from "react";
import { api, q, type Estimate, type RunStatus, usd } from "../api";
import { Icon } from "../ui";

type Plan = Estimate & { plan?: { deployments: { id: string }[] } };

export default function Run({ root, workload, onDone }: { root: string; workload: string; onDone: (runId: string) => void }) {
  const [budget, setBudget] = useState(1);
  const [est, setEst] = useState<Plan | null>(null);
  const [status, setStatus] = useState<RunStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const timer = useRef<number | undefined>(undefined);

  useEffect(() => {
    setError(null);
    api<Plan>(`/api/run/estimate?${q({ path: root, workload, budget_usd: budget })}`).then(setEst).catch((e) => setError(e.message));
  }, [root, workload, budget]);
  useEffect(() => () => window.clearInterval(timer.current), []);

  const start = async () => {
    setError(null);
    try {
      const { run_id } = await api<{ run_id: string }>("/api/run", { path: root, workload, budget_usd: budget });
      timer.current = window.setInterval(async () => {
        const s = await api<RunStatus>(`/api/run/${run_id}?${q({ path: root })}`);
        setStatus(s);
        if (s.done) {
          window.clearInterval(timer.current);
          if (s.error) setError(s.error); else window.setTimeout(() => onDone(run_id), 900);
        }
      }, 600);
    } catch (e) { setError((e as Error).message); }
  };

  const deps = est?.plan?.deployments.map((d) => d.id) ?? Object.keys(status?.names ?? {});
  const perModel = status?.planned && deps.length ? Math.round(status.planned / deps.length) : 0;
  const pct = status?.planned ? Math.round((status.finished / status.planned) * 100) : 0;

  return (
    <>
      <header className="head">
        <div className="stack">
          <span className="kicker">Run <b>{workload}</b></span>
          <h1>{status ? (status.done ? "All answers are in." : `${pct}% done`) : "Every test, on every model."}</h1>
          <p className="lede">Each call is timed on this machine and saved with its raw request and response. Failed calls are kept and shown, never dropped.</p>
        </div>
      </header>
      {error && <p className="error" role="alert" style={{ paddingBottom: 24 }}>{error}</p>}

      {est && !status && (
        <>
          <div className="figures">
            <div className="figure"><span className="v">{est.requests}</span><span className="k">requests</span></div>
            <div className="figure"><span className="v">{usd(est.typical_usd, 2)}</span><span className="k">typical cost</span></div>
            <div className="figure"><span className="v">{usd(est.ceiling_usd, 2)}</span><span className="k">at most</span></div>
          </div>
          <section className="sec" style={{ borderTop: 0 }}>
            <div className="sl"><b>Limit</b>The run refuses to start if its worst case is over this.</div>
            <div className="row between" style={{ alignItems: "flex-end" }}>
              <label className="stack" style={{ gap: 6 }}><span className="small muted">Stop above, in US dollars</span>
                <input className="field num" type="number" min={0.01} step={0.5} value={budget} onChange={(e) => setBudget(Number(e.target.value))} style={{ width: 160, fontSize: 18 }} /></label>
              <div className="row">
                <span className="small muted">Sent to {est.destinations.join(", ")}</span>
                <button className="btn" onClick={start}>Run {est.requests} requests<Icon name="arrow" /></button>
              </div>
            </div>
          </section>
        </>
      )}

      {status && (
        <section className="sec">
          <div className="sl"><b>{status.finished} of {status.planned ?? "?"}</b>Black is an answer. Red is no answer after retries; it stays in the results.</div>
          <div className="stack" style={{ gap: 18 }}>
            <div className="bar"><span style={{ width: `${pct}%` }} /></div>
            {deps.map((d) => {
              const states = Object.values(status.cells[d] ?? {});
              const n = Math.max(perModel, states.length);
              return (
                <div key={d} style={{ display: "grid", gridTemplateColumns: "minmax(120px, 200px) 1fr 50px", gap: 18, alignItems: "center" }}>
                  <span className="small" style={{ fontWeight: 500 }}>{status.names[d] ?? d}</span>
                  <div className="cells" aria-label={`${states.length} of ${n} answered`}>
                    {Array.from({ length: n }, (_, i) => <span key={i} className={`cell ${states[i] ?? (i === states.length && !status.done ? "wait" : "")}`} />)}
                  </div>
                  <span className="num small muted" style={{ textAlign: "right" }}>{states.length}/{n}</span>
                </div>
              );
            })}
          </div>
        </section>
      )}
    </>
  );
}
