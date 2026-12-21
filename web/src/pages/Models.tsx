import { useEffect, useState } from "react";
import { api, q, type Candidates, usd } from "../api";
import { Bar, Icon, Spinner } from "../ui";

const ROLE: Record<string, [string, string, string]> = {
  strongest: ["Strongest", "Most likely to match your current model", "ink"],
  best_value: ["Best value", "The most quality per dollar", "accent"],
  cheapest: ["Cheapest", "How cheap it can go", "outline"],
};

export default function Models({ root, workload, onUsed }: { root: string; workload: string; onUsed: () => void }) {
  const [data, setData] = useState<Candidates | null>(null);
  const [on, setOn] = useState<Record<string, boolean>>({});
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(true);

  const load = (refresh = false) => {
    setBusy(true); setError(null);
    api<Candidates>(`/api/models?${q({ path: root, workload, refresh })}`)
      .then((d) => { setData(d); setOn(Object.fromEntries(d.picks.map((p) => [p.model, true]))); })
      .catch((e) => setError(e.message)).finally(() => setBusy(false));
  };
  useEffect(() => load(), [root, workload]); // eslint-disable-line react-hooks/exhaustive-deps

  const use = async () => {
    if (!data) return;
    setBusy(true);
    try { await api("/api/models/use", { path: root, deployments: data.picks.filter((p) => on[p.model]).map((p) => p.deployment) }); onUsed(); }
    catch (e) { setError((e as Error).message); setBusy(false); }
  };

  const max = Math.max(data?.current.monthly_cost ?? 0, ...(data?.picks.map((p) => p.monthly_cost ?? 0) ?? [0])) || 1;
  const chosen = data?.picks.filter((p) => on[p.model]).length ?? 0;
  const ruledOut = data ? Object.values(data.excluded).reduce((a, b) => a + b, 0) : 0;

  return (
    <>
      <Bar crumb={<><span>Models</span><Icon name="chev" size={12} /><b>{workload}</b></>}>
        {data && <button className="btn quiet" disabled={busy} onClick={() => load(true)}><Icon name="refresh" size={14} />Refresh</button>}
        <button className="btn accent" disabled={busy || chosen === 0} onClick={use}>Test {chosen} model{chosen === 1 ? "" : "s"}<Icon name="arrow" /></button>
      </Bar>
      <div className="content">
        <section className="intro"><div className="stack">
          <h1>Three open-weight models worth testing</h1>
          <p className="lede">Picked from OpenRouter's live list. Each fits your context window and output format, with a known host, precision and price.</p>
        </div></section>
        {error && <p className="error" role="alert">{error}</p>}
        {busy && !data && <p className="row muted"><Spinner />Reading OpenRouter's live model list</p>}

        {data && (
          <>
            <section className="panel stats">
              <div className="stat"><span className="k">Your model now</span><span className="v" style={{ fontSize: 20 }}>{data.current.model}</span>
                <span className="d">{usd(data.current.monthly_cost)} per month</span></div>
              <div className="stat"><span className="k">Fit this job</span><span className="v">{data.eligible}</span><span className="d">open-weight models</span></div>
              <div className="stat"><span className="k">Ruled out</span><span className="v">{ruledOut}</span><span className="d">context, format or price</span></div>
            </section>

            <div className="grid3">
              {data.picks.map((p) => {
                const [role, tag, tone] = ROLE[p.role] ?? [p.role, "", "outline"];
                return (
                  <section key={p.model} className="panel" style={{ opacity: on[p.model] ? 1 : 0.5, display: "flex", flexDirection: "column" }}>
                    <div className="ph"><span className={`badge ${tone}`}>{role}</span><span className="small muted">{tag}</span></div>
                    <div className="pb stack" style={{ gap: 14, flex: 1 }}>
                      <div><h2 style={{ fontSize: 19 }}>{p.name}</h2><span className="mono faint">{p.model}</span></div>
                      <div className="row" style={{ alignItems: "baseline", gap: 6 }}>
                        <span className="num" style={{ fontSize: 32 }}>{usd(p.monthly_cost)}</span><span className="small muted">/ month</span>
                        {p.monthly_savings != null && p.monthly_savings > 0 && <span className="badge good">−{usd(p.monthly_savings)}</span>}
                      </div>
                      <p className="small" style={{ color: "var(--ink-2)" }}>{p.hypothesis}</p>
                      <dl className="dl">
                        <dt>Host</dt><dd>{p.host}{p.precision ? ` · ${p.precision}` : ""}</dd>
                        <dt>Per M tokens</dt><dd className="mono">${p.input_per_mtok.toFixed(2)} in · ${p.output_per_mtok.toFixed(2)} out</dd>
                        {p.context ? <><dt>Context</dt><dd className="mono">{p.context.toLocaleString()}</dd></> : null}
                      </dl>
                      {p.risks.length > 0 && <div className="callout plain"><Icon name="info" /><ul className="plain">{p.risks.map((r) => <li key={r}>{r}</li>)}</ul></div>}
                    </div>
                    <div className="pf"><label className="row small" style={{ gap: 8, cursor: "pointer" }}>
                      <input type="checkbox" checked={!!on[p.model]} style={{ width: 16, height: 16 }} onChange={(e) => setOn({ ...on, [p.model]: e.target.checked })} />Include in the run</label></div>
                  </section>
                );
              })}
            </div>

            <section className="panel">
              <div className="ph"><div className="stack"><h2>Cost per month</h2><p>At your traffic, by list price.</p></div></div>
              <div className="pb"><CostBars rows={[{ name: data.current.model, v: data.current.monthly_cost, now: true },
                ...data.picks.map((p) => ({ name: p.name, v: p.monthly_cost, now: false }))]} max={max} /></div>
            </section>

            {(data.shortfall.length > 0 || data.warnings.length > 0) && (
              <div className="callout info"><Icon name="info" /><ul className="plain" style={{ color: "inherit" }}>{[...data.shortfall, ...data.warnings].map((w) => <li key={w}>{w}</li>)}</ul></div>
            )}
          </>
        )}
      </div>
    </>
  );
}

export function CostBars({ rows, max }: { rows: { name: string; v: number | null; now: boolean }[]; max: number }) {
  return (
    <div className="stack" style={{ gap: 14 }} role="list">
      {rows.map((r) => (
        <div key={r.name} role="listitem" style={{ display: "grid", gridTemplateColumns: "minmax(120px, 220px) 1fr 90px", gap: 18, alignItems: "center" }}>
          <span className="small" style={{ fontWeight: r.now ? 600 : 400, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
            {r.name}{r.now && <span className="muted" style={{ fontWeight: 400 }}> · now</span>}</span>
          <div className="bar-h" aria-hidden="true"><span style={{ width: `${Math.max(0.6, ((r.v ?? 0) / max) * 100)}%`, background: r.now ? "var(--ink)" : "var(--accent)" }} /></div>
          <span className="num small" style={{ textAlign: "right" }}>{usd(r.v)}</span>
        </div>
      ))}
    </div>
  );
}
