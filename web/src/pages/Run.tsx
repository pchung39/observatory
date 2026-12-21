import { useEffect, useRef, useState } from "react";
import { api, q, type Estimate, type RunStatus, usd } from "../api";

export default function Run({ root, workload, onDone }: { root: string; workload: string; onDone: (runId: string) => void }) {
  const [budget, setBudget] = useState(1);
  const [est, setEst] = useState<Estimate | null>(null);
  const [status, setStatus] = useState<RunStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const timer = useRef<number | undefined>(undefined);

  useEffect(() => {
    setError(null);
    api<Estimate>(`/api/run/estimate?${q({ path: root, workload, budget_usd: budget })}`).then(setEst).catch((e) => setError(e.message));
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
          if (s.error) setError(s.error); else onDone(run_id);
        }
      }, 700);
    } catch (e) { setError((e as Error).message); }
  };

  const pct = status?.planned ? Math.min(100, (status.finished / status.planned) * 100) : 0;
  return (
    <main className="stack" style={{ gap: 32 }}>
      <section className="stack">
        <div className="label">04 · Run · {workload}</div>
        <h1>Every test, on every model.</h1>
        <p className="lede">Each call is timed on this machine and saved with its raw request and response. Failed calls are kept and
          shown, never dropped.</p>
      </section>
      {error && <div className="error" role="alert">{error}</div>}
      {est && (
        <section className="card dark stack" style={{ gap: 0 }}>
          <div className="label" style={{ paddingBottom: 16 }}>Before you run</div>
          <div className="cost"><span>Requests</span><span>{est.requests}</span></div>
          <div className="cost"><span>Typical cost</span><span>{usd(est.typical_usd, 4)}</span></div>
          <div className="cost"><span>At most</span><span>{usd(est.ceiling_usd, 4)}</span></div>
          <div className="cost"><span>Sent to</span><span>{est.destinations.join(", ")}</span></div>
          <div className="cost" style={{ alignItems: "center" }}><label htmlFor="budget">Stop if it would cost more than</label>
            <input id="budget" className="field" type="number" min={0.01} step={0.5} value={budget} onChange={(e) => setBudget(Number(e.target.value))}
              style={{ width: 120, background: "#1d1d1d", color: "#fff", borderColor: "#3a3a3a" }} /></div>
        </section>
      )}
      {!status && <div><button className="btn" onClick={start} disabled={!est}>Run {est?.requests ?? ""} requests</button></div>}
      {status && (
        <section className="card stack">
          <div className="row" style={{ justifyContent: "space-between" }}>
            <h2>{status.done ? "Finished" : "Running"}</h2>
            <span className="mono">{status.finished} / {status.planned ?? "?"}</span>
          </div>
          <div className="bar" role="progressbar" aria-valuenow={Math.round(pct)} aria-valuemin={0} aria-valuemax={100}><span style={{ width: `${pct}%` }} /></div>
        </section>
      )}
    </main>
  );
}
