import { useEffect, useRef, useState } from "react";
import { api, q, type Estimate, type RunStatus, usd } from "../api";
import { Icon, Ring } from "../ui";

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
          if (s.error) setError(s.error); else window.setTimeout(() => onDone(run_id), 900);
        }
      }, 600);
    } catch (e) { setError((e as Error).message); }
  };

  const plan = est as (Estimate & { plan?: { deployments: { id: string }[]; case_ids?: string[] } }) | null;
  const deps = status ? Object.keys(status.names).filter((d) => plan?.plan?.deployments.some((x) => x.id === d) ?? true) : [];
  const perModel = status?.planned && deps.length ? Math.round(status.planned / deps.length) : 0;

  return (
    <main className="stack" style={{ gap: 32 }}>
      <section className="stack">
        <span className="eyebrow"><span className="pip" />Step 4 · Run {workload}</span>
        <h1 className="md">Every test, on every model.</h1>
        <p className="lede">Each call is timed on this machine and saved with its raw request and response. Failed calls are kept and
          shown, never dropped.</p>
      </section>
      {error && <div className="error" role="alert">{error}</div>}

      {est && !status && (
        <section className="row fade" style={{ alignItems: "stretch", gap: 16 }}>
          <div className="card dark stack" style={{ flex: "1 1 420px", gap: 0 }}>
            <span className="label" style={{ paddingBottom: 14 }}>The bill, before you run</span>
            <div className="cost"><span>Requests</span><span className="num">{est.requests}</span></div>
            <div className="cost"><span>Typical cost</span><span className="num">{usd(est.typical_usd, 4)}</span></div>
            <div className="cost"><span>At most</span><span className="num">{usd(est.ceiling_usd, 4)}</span></div>
            <div className="cost"><span>Sent to</span><span>{est.destinations.join(", ")}</span></div>
          </div>
          <div className="card stack" style={{ flex: "1 1 300px", justifyContent: "space-between" }}>
            <div className="stack" style={{ gap: 8 }}>
              <label htmlFor="budget" className="label">Stop if it would cost more than</label>
              <div className="row" style={{ gap: 8 }}><span className="num" style={{ fontSize: 28 }}>$</span>
                <input id="budget" className="field num" type="number" min={0.01} step={0.5} value={budget} onChange={(e) => setBudget(Number(e.target.value))}
                  style={{ width: 140, fontSize: 24 }} /></div>
              <p className="note">The run refuses to start if its worst case is over this.</p>
            </div>
            <button className="btn accent" onClick={start}>Run {est.requests} requests<Icon name="arrow" /></button>
          </div>
        </section>
      )}

      {status && (
        <section className="card stack fade" style={{ gap: 24 }}>
          <div className="row" style={{ gap: 28 }}>
            <span style={{ color: status.done ? "var(--ink)" : "var(--accent)" }}><Ring value={status.finished} total={status.planned ?? 0} label={status.done ? "done" : "running"} /></span>
            <div className="stack" style={{ gap: 6 }}>
              <h2>{status.done ? "All answers are in." : "Asking every model every test…"}</h2>
              <p className="note">Black: answered. Red: no answer after retries (kept and shown in the assessment). Grading happens next, by fixed rules.</p>
            </div>
          </div>
          <div className="live">
            {deps.map((d) => {
              const got = status.cells[d] ?? {};
              const n = Math.max(perModel, Object.keys(got).length);
              const states = Object.values(got);
              return (
                <div key={d} className="live-row">
                  <span style={{ fontFamily: "var(--display)", fontWeight: 600, fontSize: 14 }}>{status.names[d] ?? d}</span>
                  <div className="cells" aria-label={`${states.length} of ${n} answered for ${status.names[d] ?? d}`}>
                    {Array.from({ length: n }, (_, i) => <span key={i} className={`cell ${states[i] ?? (i === states.length && !status.done ? "wait" : "")}`} />)}
                  </div>
                  <span className="num" style={{ textAlign: "right" }}>{states.length}/{n}</span>
                </div>
              );
            })}
          </div>
        </section>
      )}
    </main>
  );
}
