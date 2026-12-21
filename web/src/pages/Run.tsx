import { useEffect, useRef, useState } from "react";
import { api, q, type Estimate, type RunStatus, usd } from "../api";
import { Bar, Icon, Spinner } from "../ui";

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
  const errors = status ? Object.values(status.cells).flatMap((c) => Object.values(c)).filter((x) => x === "error").length : 0;

  return (
    <>
      <Bar crumb={<><span>Run</span><Icon name="chev" size={12} /><b>{workload}</b></>}>
        {!status && est && <button className="btn accent" onClick={start}>Run {est.requests} requests<Icon name="arrow" /></button>}
        {status && !status.done && <span className="row small muted"><Spinner />Running</span>}
      </Bar>
      <div className="content">
        <section className="intro"><div className="stack">
          <h1>{status ? (status.done ? "All answers are in" : "Asking every model every test") : "Ready to run"}</h1>
          <p className="lede">Each call is timed on this machine and saved with its raw request and response. Failed calls are kept and shown, never dropped.</p>
        </div></section>
        {error && <p className="error" role="alert">{error}</p>}

        {est && !status && (
          <section className="panel">
            <div className="ph"><div className="stack"><h2>The bill, before you run</h2><p>Sent to {est.destinations.join(", ")}.</p></div></div>
            <div className="stats">
              <div className="stat"><span className="k">Requests</span><span className="v">{est.requests}</span><span className="d">tests × models</span></div>
              <div className="stat"><span className="k">Typical cost</span><span className="v">{usd(est.typical_usd, 2)}</span><span className="d">about 4 characters a token</span></div>
              <div className="stat"><span className="k">At most</span><span className="v">{usd(est.ceiling_usd, 2)}</span><span className="d">if every answer runs long</span></div>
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
          <section className="panel">
            <div className="ph">
              <div className="stack"><h2>{status.finished} of {status.planned ?? "?"} answered</h2>
                <p>{errors ? `${errors} without an answer after retries; they stay in the results.` : "Black is an answer, red is no answer after retries."}</p></div>
              <span className="num" style={{ fontSize: 24 }}>{pct}%</span>
            </div>
            <div className="pb stack" style={{ gap: 16 }}>
              <div className="bar-h"><span style={{ width: `${pct}%`, background: "var(--accent)" }} /></div>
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
      </div>
    </>
  );
}
