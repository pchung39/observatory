import { useEffect, useState } from "react";
import { api, q, type Candidates, usd } from "../api";
import { Icon, Spinner } from "../ui";

const ROLE: Record<string, [string, string, string]> = {
  strongest: ["Strongest", "#0e0e0e", "Most likely to match your current model"],
  best_value: ["Best value", "#2448f0", "Quality per dollar"],
  cheapest: ["Cheapest", "#5b5b58", "The floor: how cheap can it go"],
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

  return (
    <main className="stack" style={{ gap: 32 }}>
      <section className="stack">
        <span className="eyebrow"><span className="pip" />Step 3 · Models for {workload}</span>
        <h1 className="md">Three open-weight models worth testing.</h1>
        <p className="lede">Picked from OpenRouter's live list. Each one fits your context window and output format, and has a known
          host, precision and price. Drop any you don't want.</p>
      </section>
      {error && <div className="error" role="alert">{error}</div>}
      {busy && !data && <div className="row note"><Spinner />Reading the live model list…</div>}

      {data && (
        <>
          <section className="picks fade">
            {data.picks.map((p) => {
              const [role, color, tag] = ROLE[p.role] ?? [p.role, "#0e0e0e", ""];
              return (
                <article key={p.model} className={`card pickcard ${on[p.model] ? "" : "off"}`}>
                  <div className="head" style={{ background: color }}>
                    <div><div style={{ fontFamily: "var(--display)", fontWeight: 700, fontSize: 15 }}>{role}</div><div style={{ fontSize: 12.5, opacity: 0.75 }}>{tag}</div></div>
                    <label className="row" style={{ gap: 6, cursor: "pointer" }}><input type="checkbox" checked={!!on[p.model]} style={{ width: 18, height: 18 }}
                      onChange={(e) => setOn({ ...on, [p.model]: e.target.checked })} /><span style={{ fontSize: 13, fontWeight: 600 }}>Test</span></label>
                  </div>
                  <div className="body">
                    <div><h2>{p.name}</h2><div className="sub">{p.model}</div></div>
                    <div className="row" style={{ alignItems: "baseline", gap: 8 }}>
                      <span className="num" style={{ fontSize: 34 }}>{usd(p.monthly_cost)}</span><span className="note">per month</span>
                      {p.monthly_savings != null && p.monthly_savings > 0 && <span className="chip good">saves {usd(p.monthly_savings)}</span>}
                    </div>
                    <p className="note">{p.hypothesis}</p>
                    <dl className="kv">
                      <dt>Host</dt><dd>{p.host}{p.precision ? ` · ${p.precision}` : ""}</dd>
                      <dt>Price</dt><dd className="mono">${p.input_per_mtok.toFixed(2)} in · ${p.output_per_mtok.toFixed(2)} out per M</dd>
                      {p.context && <><dt>Context</dt><dd className="mono">{p.context.toLocaleString()} tokens</dd></>}
                    </dl>
                    {p.risks.length > 0 && <div className="stack" style={{ gap: 4 }}><span className="label">Watch for</span><ul className="plain">{p.risks.map((r) => <li key={r}>{r}</li>)}</ul></div>}
                  </div>
                </article>
              );
            })}
          </section>

          <section className="card stack">
            <div className="section-head"><h2>Cost per month</h2>
              <span className="note">{data.eligible} models fit · {Object.values(data.excluded).reduce((a, b) => a + b, 0)} ruled out</span></div>
            <CostBars rows={[{ name: `${data.current.model} (now)`, v: data.current.monthly_cost, now: true },
              ...data.picks.map((p) => ({ name: p.name, v: p.monthly_cost, now: false }))]} max={max} />
          </section>

          {(data.shortfall.length > 0 || data.warnings.length > 0) && (
            <div className="banner info"><Icon name="sparkle" size={18} /><ul className="plain" style={{ color: "inherit" }}>{[...data.shortfall, ...data.warnings].map((w) => <li key={w}>{w}</li>)}</ul></div>
          )}
          <div className="actionbar">
            <span style={{ fontFamily: "var(--display)", fontWeight: 600 }}>{chosen} model{chosen === 1 ? "" : "s"} plus your current one</span>
            <div className="row">
              <button className="btn ghost small" disabled={busy} onClick={() => load(true)}>Refresh list</button>
              <button className="btn" disabled={busy || chosen === 0} onClick={use}>Test these<Icon name="arrow" /></button>
            </div>
          </div>
        </>
      )}
    </main>
  );
}

export function CostBars({ rows, max }: { rows: { name: string; v: number | null; now: boolean }[]; max: number }) {
  return (
    <div className="stack" style={{ gap: 12 }} role="list">
      {rows.map((r) => (
        <div key={r.name} role="listitem" style={{ display: "grid", gridTemplateColumns: "minmax(140px, 260px) 1fr 100px", gap: 16, alignItems: "center" }}>
          <span style={{ fontSize: 14, fontWeight: r.now ? 600 : 500, fontFamily: "var(--display)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{r.name}</span>
          <div className="bar" aria-hidden="true"><span style={{ width: `${Math.max(1, ((r.v ?? 0) / max) * 100)}%`, background: r.now ? "#0e0e0e" : "#2448f0" }} /></div>
          <span className="num" style={{ textAlign: "right" }}>{usd(r.v)}</span>
        </div>
      ))}
    </div>
  );
}
