import { useEffect, useState } from "react";
import { api, q, type Candidates, usd } from "../api";

const ROLE: Record<string, string> = { strongest: "Strongest", best_value: "Best value", cheapest: "Cheapest" };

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

  return (
    <main className="stack" style={{ gap: 32 }}>
      <section className="stack">
        <div className="label">03 · Models · {workload}</div>
        <h1>Three open-weight models worth testing.</h1>
        <p className="lede">Picked from OpenRouter's live list. Each one fits your context window and output format, and has a known
          host, precision and price. You can drop any of them.</p>
      </section>
      {error && <div className="error" role="alert">{error}</div>}
      {busy && !data && <p className="note">Reading the live model list…</p>}

      {data && (
        <>
          <section className="card stack">
            <div className="row" style={{ justifyContent: "space-between" }}>
              <h2>Cost per month</h2>
              <span className="label">{data.eligible} models fit · {Object.values(data.excluded).reduce((a, b) => a + b, 0)} ruled out</span>
            </div>
            <CostBars rows={[{ name: `${data.current.model} (now)`, v: data.current.monthly_cost, now: true },
              ...data.picks.map((p) => ({ name: p.name, v: p.monthly_cost, now: false }))]} max={max} />
          </section>

          <section className="picks">
            {data.picks.map((p) => (
              <article key={p.model} className={`card pickcard ${on[p.model] ? "" : "off"}`}>
                <div className="row" style={{ justifyContent: "space-between" }}>
                  <span className="chip solid">{ROLE[p.role] ?? p.role}</span>
                  <label className="row" style={{ gap: 6 }}><input type="checkbox" checked={!!on[p.model]} style={{ width: 18, height: 18 }}
                    onChange={(e) => setOn({ ...on, [p.model]: e.target.checked })} /><span className="label">Test it</span></label>
                </div>
                <div><div style={{ fontSize: 20, fontWeight: 500 }}>{p.name}</div><div className="sub">{p.model}</div></div>
                <p className="note" style={{ margin: 0 }}>{p.hypothesis}</p>
                <dl className="kv">
                  <dt>Host</dt><dd>{p.host}{p.precision ? ` · ${p.precision}` : ""}</dd>
                  <dt>Price</dt><dd className="mono">${p.input_per_mtok.toFixed(2)} in · ${p.output_per_mtok.toFixed(2)} out /M</dd>
                  <dt>Month</dt><dd className="mono">{usd(p.monthly_cost)}{p.monthly_savings != null && ` · saves ${usd(p.monthly_savings)}`}</dd>
                  {p.context && <><dt>Context</dt><dd className="mono">{p.context.toLocaleString()} tokens</dd></>}
                </dl>
                {p.risks.length > 0 && <div className="stack" style={{ gap: 4 }}><div className="label">Risks</div><ul className="plain">{p.risks.map((r) => <li key={r}>{r}</li>)}</ul></div>}
              </article>
            ))}
          </section>

          {(data.shortfall.length > 0 || data.warnings.length > 0) && (
            <ul className="plain">{[...data.shortfall, ...data.warnings].map((w) => <li key={w}>{w}</li>)}</ul>
          )}
          <div className="row">
            <button className="btn" disabled={busy || !Object.values(on).some(Boolean)} onClick={use}>Test these models</button>
            <button className="btn ghost" disabled={busy} onClick={() => load(true)}>Refresh the list</button>
          </div>
        </>
      )}
    </main>
  );
}

export function CostBars({ rows, max }: { rows: { name: string; v: number | null; now: boolean }[]; max: number }) {
  return (
    <div className="stack" style={{ gap: 10 }} role="list">
      {rows.map((r) => (
        <div key={r.name} role="listitem" style={{ display: "grid", gridTemplateColumns: "minmax(140px, 260px) 1fr 100px", gap: 16, alignItems: "center" }}>
          <span style={{ fontSize: 14, fontWeight: r.now ? 600 : 400, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{r.name}</span>
          <div className="bar" aria-hidden="true"><span style={{ width: `${((r.v ?? 0) / max) * 100}%`, background: r.now ? "#111" : "#6b6b68" }} /></div>
          <span className="mono" style={{ textAlign: "right" }}>{usd(r.v)}</span>
        </div>
      ))}
    </div>
  );
}
