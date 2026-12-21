import { useEffect, useState } from "react";
import { api, q, type Candidates, usd } from "../api";
import { Icon, Spinner } from "../ui";

const ROLE: Record<string, [string, string]> = {
  strongest: ["Strongest", "Most likely to match your current model"],
  best_value: ["Best value", "The most quality per dollar"],
  cheapest: ["Cheapest", "How cheap it can go"],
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
      <header className="head">
        <div className="stack">
          <span className="kicker">Models for <b>{workload}</b></span>
          <h1>Three open-weight models worth testing.</h1>
          {data && <div className="meta"><span><b>{data.eligible}</b> models fit this job</span><span><b>{ruledOut}</b> ruled out</span>
            <span>current: <b>{data.current.model}</b>{data.current.monthly_cost != null && <> at <b>{usd(data.current.monthly_cost)}</b>/month</>}</span></div>}
        </div>
        {data && <button className="btn link" disabled={busy} onClick={() => load(true)}>Refresh the list</button>}
      </header>
      {error && <p className="error" role="alert" style={{ paddingBottom: 24 }}>{error}</p>}
      {busy && !data && <p className="row muted"><Spinner />Reading OpenRouter's live model list</p>}

      {data && (
        <>
          <section className="cols" style={{ borderTop: "1px solid var(--rule)", paddingTop: 32, paddingBottom: 32 }}>
            {data.picks.map((p) => {
              const [role, tag] = ROLE[p.role] ?? [p.role, ""];
              return (
                <article key={p.model} className={`col ${on[p.model] ? "" : "off"}`}>
                  <div className="row between" style={{ alignItems: "baseline" }}>
                    <span className="small"><b style={{ fontWeight: 600 }}>{role}</b> <span className="muted">· {tag}</span></span>
                  </div>
                  <div><h2 style={{ fontSize: 22 }}>{p.name}</h2><span className="mono faint">{p.model}</span></div>
                  <div>
                    <span className="num" style={{ fontSize: 40, letterSpacing: "-0.04em" }}>{usd(p.monthly_cost)}</span><span className="muted small"> / month</span>
                    {p.monthly_savings != null && p.monthly_savings > 0 && <div className="tag good plain small" style={{ marginTop: 2 }}>{usd(p.monthly_savings)} less than now</div>}
                  </div>
                  <p className="small" style={{ color: "var(--ink-2)" }}>{p.hypothesis}</p>
                  <dl className="dl small">
                    <dt>Host</dt><dd>{p.host}{p.precision ? `, ${p.precision}` : ""}</dd>
                    <dt>Price per M</dt><dd className="mono">${p.input_per_mtok.toFixed(2)} in · ${p.output_per_mtok.toFixed(2)} out</dd>
                    {p.context ? <><dt>Context</dt><dd className="mono">{p.context.toLocaleString()}</dd></> : null}
                  </dl>
                  {p.risks.length > 0 && <div className="stack" style={{ gap: 4 }}><span className="small muted">Watch for</span><ul className="plain small">{p.risks.map((r) => <li key={r}>{r}</li>)}</ul></div>}
                  <label className="row small" style={{ gap: 8, cursor: "pointer", marginTop: "auto" }}>
                    <input type="checkbox" checked={!!on[p.model]} style={{ width: 16, height: 16 }} onChange={(e) => setOn({ ...on, [p.model]: e.target.checked })} />Include in the run</label>
                </article>
              );
            })}
          </section>

          <section className="sec">
            <div className="sl"><b>Cost per month</b>At your traffic, by list price.</div>
            <CostBars rows={[{ name: `${data.current.model}`, v: data.current.monthly_cost, now: true },
              ...data.picks.map((p) => ({ name: p.name, v: p.monthly_cost, now: false }))]} max={max} />
          </section>

          {(data.shortfall.length > 0 || data.warnings.length > 0) && (
            <section className="sec"><div className="sl"><b>Notes</b></div>
              <div className="stack" style={{ gap: 8 }}>{[...data.shortfall, ...data.warnings].map((w) => <p key={w} className="note">{w}</p>)}</div></section>
          )}

          <section className="sec">
            <div />
            <div className="row between">
              <span className="small muted">{chosen} model{chosen === 1 ? "" : "s"} will run beside your current one.</span>
              <button className="btn" disabled={busy || chosen === 0} onClick={use}>Continue<Icon name="arrow" /></button>
            </div>
          </section>
        </>
      )}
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
          <div className="bar" aria-hidden="true"><span style={{ width: `${Math.max(0.6, ((r.v ?? 0) / max) * 100)}%`, background: r.now ? "var(--ink)" : "var(--faint)" }} /></div>
          <span className="num small" style={{ textAlign: "right" }}>{usd(r.v)}</span>
        </div>
      ))}
    </div>
  );
}
