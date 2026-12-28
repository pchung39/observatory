import { useEffect, useState } from "react";
import { api, q, type Candidates, type Pick, share, usd } from "../api";
import Method from "../Method";
import { Bar, Icon, Logo, maker, Spinner } from "../ui";

const ROLE: Record<string, { label: string; icon: string; means: string }> = {
  strongest: { label: "Strongest", icon: "target", means: "Closest to your current model" },
  best_value: { label: "Best value", icon: "scale", means: "Best balance of quality and price" },
  cheapest: { label: "Cheapest", icon: "coin", means: "The lowest price that still fits" },
};

type Note = { tone: "good" | "warn" | "info"; label: string; tip: string };

/** The catalog's notes, said for someone who does not run models for a living. */
function plain(p: Pick): Note[] {
  const notes: Note[] = [];
  let restricted = false;
  for (const r of p.risks) {
    if (r.startsWith("one host only")) notes.push({ tone: "warn", label: "Only one provider", tip: "if it has an outage, there is no backup" });
    else if (r.startsWith("served at")) notes.push({ tone: "info", label: "Lightly compressed", tip: "a smaller copy to cut cost, usually close in quality" });
    else if (r.startsWith("license ") && !r.includes("not yet reviewed")) {
      restricted = true;
      notes.push({ tone: "warn", label: "License has conditions", tip: r.split(": ").slice(1).join(": ") || "check the terms before shipping" });
    } else if (r === "weights are gated") notes.push({ tone: "info", label: "Download needs sign-up", tip: "only matters if you host it yourself" });
    else if (r === "no independent quality score") notes.push({ tone: "info", label: "No public benchmark yet", tip: "your tests will be the evidence" });
  }
  const lic = p.risks.map((r) => r.match(/^license rule for (\S+)/)?.[1]).find(Boolean);
  if (lic && !restricted && /^(mit|apache-2\.0|bsd)/i.test(lic)) notes.unshift({ tone: "good", label: `Open license (${lic.replace(/^mit$/i, "MIT").replace(/^apache/i, "Apache").replace(/^bsd/i, "BSD")})`, tip: "few strings attached" });
  if (p.context && p.context >= 100_000) notes.unshift({ tone: "good", label: "Handles long inputs", tip: `about ${Math.round((p.context * 0.75) / 1000).toLocaleString()}k words at once` });
  return notes;
}


export default function Models({ root, workload, onUsed }: { root: string; workload: string; onUsed: () => void }) {
  const [method, setMethod] = useState(false);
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

  const chosen = data?.picks.filter((p) => on[p.model]).length ?? 0;
  const now = data?.current.monthly_cost ?? null;

  return (
    <>
      <Bar crumb={<><span>Models</span><Icon name="chev" size={12} /><b>{workload}</b></>}>
        {data && <button className="btn quiet" disabled={busy} onClick={() => load(true)}><Icon name="refresh" size={14} />Refresh</button>}
        <button className="btn accent" disabled={busy || chosen === 0} onClick={use}>Test {chosen} model{chosen === 1 ? "" : "s"}<Icon name="arrow" /></button>
      </Bar>
      <div className="content">
        <section className="intro"><div className="stack">
          <h1>Open models to try</h1>
          <p className="lede">On paper, each of these can do the job for less. The run shows whether it really can.</p>
        </div></section>
        {error && <p className="problem" role="alert">{error}</p>}
        {busy && !data && <p className="row muted"><Spinner />Checking today's open models</p>}

        {data && (
          <>
            {data.history && <p className="small muted row" style={{ gap: 8, flexWrap: "nowrap" }}><Icon name="info" size={14} />Your last results for this call aren't used here, because {data.history}.</p>}
            {data.considered && <Considered c={data.considered} onMethod={() => setMethod(true)} />}
            <Method open={method} onClose={() => setMethod(false)} considered={data.considered} />
            <div className="grid3">
              {data.picks.map((p) => <ModelCard key={p.model} p={p} now={now} on={!!on[p.model]} onToggle={(v) => setOn({ ...on, [p.model]: v })} />)}
            </div>
            {data.shortfall.length > 0 && <p className="small muted row" style={{ gap: 8, flexWrap: "nowrap" }}><Icon name="info" size={14} />{data.shortfall.join(" ")}</p>}
          </>
        )}
      </div>
    </>
  );
}

function Considered({ c, onMethod }: { c: NonNullable<Candidates["considered"]>; onMethod: () => void }) {
  const [open, setOpen] = useState(false);
  const out = c.models - c.fit;
  return (
    <section className="panel funnel">
      <div className="fun-row">
        <div className="fun-steps">
          <span className="fun-step"><b className="num">{c.models}</b><span>open models checked</span></span>
          <Icon name="chev" size={14} />
          <span className="fun-step"><b className="num">{c.fit}</b><span>fit this job</span></span>
          <Icon name="chev" size={14} />
          <span className="fun-step on"><b className="num">{c.picked}</b><span>picked to test</span></span>
        </div>
        <span className="row" style={{ gap: 4 }}>
          <button className="btn quiet" onClick={() => setOpen((o) => !o)} aria-expanded={open}>{open ? "Hide" : "Which ones"}</button>
          <button className="btn ghost" onClick={onMethod}><Icon name="info" size={14} />How this works</button>
        </span>
      </div>
      <div className="fun-bar" aria-hidden="true">
        <span className="out" style={{ flex: out }} /><span className="fit" style={{ flex: c.fit - c.picked }} /><span className="pick" style={{ flex: Math.max(c.picked, 1) }} />
      </div>
      {c.out.length > 0 && (
        <div className="fun-out small">
          <span className="muted">Ruled out:</span>
          {c.out.map((g) => <span key={g.rule} className="badge outline" title={g.examples.join(", ")}><b className="num">{g.count}</b>{g.label}</span>)}
        </div>
      )}
      {open && (
        <div className="fun-more fade small">
          {c.out.map((g) => <div key={g.rule}><span className="muted">{g.label[0].toUpperCase() + g.label.slice(1)}:</span> {g.examples.join(", ")}{g.count > g.examples.length ? ` and ${g.count - g.examples.length} more` : ""}</div>)}
          {c.runners_up.length > 0 && <div><span className="muted">Also fit, not picked:</span> {c.runners_up.join(", ")}</div>}
        </div>
      )}
    </section>
  );
}

function ModelCard({ p, now, on, onToggle }: { p: Pick; now: number | null; on: boolean; onToggle: (v: boolean) => void }) {
  const [more, setMore] = useState(false);
  const role = ROLE[p.role] ?? { label: p.role, icon: "spark", means: "" };
  const change = now && p.monthly_cost != null ? p.monthly_cost / now - 1 : null;
  const notes = plain(p);
  return (
    <section className={`panel mcard ${on ? "" : "off"}`}>
      <div className="mc-top">
        <b className="mc-role"><Icon name={role.icon} size={15} />{role.label}</b>
        <span className="small muted">{role.means}</span>
      </div>
      <div className="mc-body">
        <div>
          <h2 className="mc-name">{p.name}</h2>
          <span className="mc-who small muted"><span className="row" style={{ gap: 6 }}><Logo name={maker(p.model)} size={16} />by {maker(p.model)}</span>
            <span className="row" style={{ gap: 6 }}><Logo name={p.host} size={16} />hosted by {p.host}</span></span>
        </div>
        <div className="mc-price">
          <span className="row" style={{ alignItems: "baseline", gap: 6 }}><span className="num big">{usd(p.monthly_cost)}</span><span className="muted">a month</span></span>
          {change != null && (
            <>
              <div className="vs" aria-hidden="true"><span style={{ width: `${Math.min(100, Math.max(1.5, 100 + change * 100))}%` }} /></div>
              <span className="small"><b className={change <= 0 ? "is-good" : "is-bad"}>{share(change)} {change <= 0 ? "less" : "more"}</b> <span className="muted">than you pay now</span></span>
            </>
          )}
        </div>
        {notes.length > 0 && (
          <ul className="notes" aria-label="Good to know">
            {notes.map((n) => (
              <li key={n.label} className={n.tone}>
                <Icon name={n.tone === "good" ? "check" : n.tone === "warn" ? "warn" : "info"} size={14} />
                <span><b>{n.label}</b><span className="muted"> · {n.tip}</span></span>
              </li>
            ))}
          </ul>
        )}
        {more && (
          <dl className="dl fade">
            <dt>Model id</dt><dd className="mono">{p.model}</dd>
            <dt>Per M tokens</dt><dd className="mono">${p.input_per_mtok.toFixed(2)} in · ${p.output_per_mtok.toFixed(2)} out</dd>
            {p.context ? <><dt>Context</dt><dd className="mono">{p.context.toLocaleString()} tokens</dd></> : null}
            {p.precision && <><dt>Precision</dt><dd className="mono">{p.precision}</dd></>}
            <dt>Why picked</dt><dd>{p.hypothesis}</dd>
            {p.risks.length > 0 && <><dt>Raw notes</dt><dd>{p.risks.join("; ")}</dd></>}
          </dl>
        )}
      </div>
      <div className="pf">
        <label className="switch on-accent">
          <input type="checkbox" checked={on} onChange={(e) => onToggle(e.target.checked)} />
          <span className="track" aria-hidden="true" /><span>Include in the test</span>
        </label>
        <button className="btn quiet" onClick={() => setMore((m) => !m)} aria-expanded={more}>{more ? "Less" : "Details"}</button>
      </div>
    </section>
  );
}

