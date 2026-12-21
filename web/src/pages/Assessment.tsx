import { useEffect, useState } from "react";
import { api, q, type Assessment as A, type Cell, secs, usd } from "../api";
import { CostBars } from "./Models";

const VERDICT = { replace: ["Can replace", "solid"], partial: ["Can take part", ""], not_yet: ["Not yet", "bad"] } as const;

export default function Assessment({ root, runId }: { root: string; runId: string }) {
  const [a, setA] = useState<A | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState<string | null>(null);

  useEffect(() => {
    api<A>(`/api/assessment/${runId}?${q({ path: root })}`).then(setA).catch((e) => setError(e.message));
  }, [root, runId]);
  if (error) return <div className="error" role="alert">{error}</div>;
  if (!a) return <p className="note">Grading…</p>;

  const cur = a.models.find((m) => m.current)!;
  const best = a.models.find((m) => m.id === a.best);
  const cands = a.models.filter((m) => !m.current);
  const test = a.tests.find((t) => t.id === open);
  const tags = [...new Set(cands.flatMap((m) => m.parts?.map((p) => p.tag) ?? []))];
  const max = Math.max(...a.models.map((m) => m.monthly_cost ?? 0)) || 1;

  return (
    <main className="stack" style={{ gap: 40 }}>
      <section className="row" style={{ alignItems: "flex-end", gap: 40 }}>
        <div className="stack" style={{ flex: "999 1 560px", minWidth: 0 }}>
          <div className="label">05 · Assessment · {a.workload} · {a.tests.length} tests{a.offline && " · offline sample"}</div>
          <h1>{a.headline}</h1>
          {best?.why && <p className="lede">{best.why}</p>}
          {a.caveat && <p className="note" style={{ margin: 0 }}>{a.caveat}</p>}
        </div>
        {best && cur.monthly_cost != null && best.monthly_cost != null && (
          <div className="card dark" style={{ flex: "1 1 300px", fontFamily: "var(--mono)" }}>
            <div className="label" style={{ paddingBottom: 16 }}>Per month</div>
            <div className="cost"><span>{cur.name}</span><span>{usd(cur.monthly_cost)}</span></div>
            <div className="cost"><span>{best.name}</span><span>{usd(best.monthly_cost)}</span></div>
            <div className="cost" style={{ fontSize: 20 }}><span style={{ color: "#a8a8a8" }}>Saved</span><span>{usd(cur.monthly_cost - best.monthly_cost)}</span></div>
          </div>
        )}
      </section>

      <section className="stack">
        <div className="row" style={{ justifyContent: "space-between" }}>
          <h2>Results</h2>
          <div className="row label" style={{ gap: 18 }}>
            <span className="row" style={{ gap: 6 }}><Mark kind="pass" />Right</span>
            <span className="row" style={{ gap: 6 }}><Mark kind="fail" />Wrong</span>
            <span className="row" style={{ gap: 6 }}><Mark kind="format" />Format only</span>
            <span className="row" style={{ gap: 6 }}><Mark kind="error" />No answer</span>
          </div>
        </div>
        <div className="card scroll" style={{ padding: "4px 28px" }}>
          <table className="t" style={{ minWidth: 960 }}>
            <thead><tr><th>Model</th><th>Passed</th><th>Tests (click one)</th><th style={{ textAlign: "right" }}>Per call</th>
              <th style={{ textAlign: "right" }}>Per month</th><th style={{ textAlign: "right" }}>Speed</th><th>Verdict</th></tr></thead>
            <tbody>
              {a.models.map((m) => (
                <tr key={m.id} className={m.id === a.best ? "sel" : ""}>
                  <th scope="row" style={{ fontWeight: m.id === a.best ? 600 : 500 }}>{m.name}<div className="sub">{m.current ? "YOUR MODEL NOW" : m.id}</div></th>
                  <td className="mono" style={{ fontSize: 18 }}>{m.passed}/{m.total}</td>
                  <td><div className="dots">{a.tests.map((t) => {
                    const c = a.grid[m.id]?.[t.id];
                    return <button key={t.id} className={`dot ${open === t.id ? "on" : ""}`} onClick={() => setOpen(open === t.id ? null : t.id)}
                      aria-label={`${t.id} on ${m.name}: ${c?.detail ?? "no result"}`} title={`${t.id}: ${c?.detail ?? ""}`}><Mark kind={c?.kind ?? "missing"} /></button>;
                  })}</div></td>
                  <td className="mono" style={{ textAlign: "right" }}>{usd(m.cost_per_call, 5)}</td>
                  <td className="mono" style={{ textAlign: "right" }}>{usd(m.monthly_cost)}</td>
                  <td className="mono" style={{ textAlign: "right" }}>{secs(m.median_ms)}</td>
                  <td>{m.verdict ? <span className={`chip ${VERDICT[m.verdict][1]}`}>{VERDICT[m.verdict][0]}</span> : <span className="chip unknown">Baseline</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {test && (
            <div className="drawer" style={{ margin: "8px 0 20px" }}>
              <div className="stack" style={{ gap: 8 }}>
                <div className="label">{test.id}{test.critical && " · critical"}{test.tags.length > 0 && ` · ${test.tags.join(", ")}`}</div>
                <div className="label">Input</div><pre className="answer">{Object.entries(test.input).map(([k, v]) => `${k}: ${v}`).join("\n\n")}</pre>
                <div className="label">Expected</div><pre className="answer">{test.expect.map(describe).join("\n")}</pre>
              </div>
              {a.models.map((m) => <Answer key={m.id} name={m.name} cell={a.grid[m.id]?.[test.id]} />)}
            </div>
          )}
        </div>
      </section>

      {tags.length > 1 && (
        <section className="stack">
          <h2>Which parts of the job can move</h2>
          <p className="note" style={{ margin: 0 }}>A part can move when the model passes every test there that your current model passes, with no critical miss.</p>
          <div className="card scroll" style={{ padding: "4px 28px" }}>
            <table className="t">
              <thead><tr><th>Part of the job</th><th>{cur.name}</th>{cands.map((m) => <th key={m.id}>{m.name}</th>)}</tr></thead>
              <tbody>{tags.map((tag) => {
                const base = cands[0]?.parts?.find((p) => p.tag === tag);
                return (
                  <tr key={tag}>
                    <th scope="row" style={{ fontWeight: 500 }}>{tag}<div className="sub">{base?.tests} tests</div></th>
                    <td className="mono">{base?.current_passed}/{base?.tests}</td>
                    {cands.map((m) => {
                      const p = m.parts?.find((x) => x.tag === tag);
                      return <td key={m.id}><span className={`chip ${p?.can_move ? "solid" : "unknown"}`}>{p?.can_move ? "Can move" : "Keep"}</span>
                        <span className="mono" style={{ marginLeft: 8 }}>{p?.passed}/{p?.tests}</span></td>;
                    })}
                  </tr>
                );
              })}</tbody>
            </table>
          </div>
        </section>
      )}

      <section className="row" style={{ alignItems: "stretch", gap: 16 }}>
        <div className="card stack" style={{ flex: "1 1 420px" }}>
          <h2>Cost per month</h2>
          <CostBars rows={a.models.map((m) => ({ name: m.name, v: m.monthly_cost, now: m.current }))} max={max} />
        </div>
        <div className="card stack" style={{ flex: "1 1 420px" }}>
          <h2>Why each model</h2>
          <ul className="plain">{cands.map((m) => <li key={m.id}><b>{m.name}:</b> {m.why}</li>)}</ul>
          <div className="sub">Raw requests and responses: {a.raw}</div>
        </div>
      </section>
    </main>
  );
}

function Answer({ name, cell }: { name: string; cell?: Cell }) {
  const ok = cell?.kind === "pass";
  return (
    <div className="stack" style={{ gap: 8 }}>
      <div className="row" style={{ gap: 8 }}><Mark kind={cell?.kind ?? "missing"} /><span className="label" style={{ color: "var(--ink)" }}>{name}</span></div>
      {!ok && <div style={{ fontSize: 13, color: "var(--bad)" }}>{cell?.detail}</div>}
      <pre className="answer">{cell?.answer ?? "(no answer)"}</pre>
    </div>
  );
}

function describe(e: Record<string, unknown>): string {
  const t = String(e.type);
  if (t === "field_equals") return `${e.field} = ${JSON.stringify(e.value)}`;
  if (t === "field_in") return `${e.field} is one of ${JSON.stringify(e.values)}`;
  if (t === "json_object") return "a JSON object";
  if (t === "json_schema") return "matches the answer schema";
  if (t === "contains") return `contains "${e.text}"`;
  return Object.entries(e).map(([k, v]) => `${k}: ${JSON.stringify(v)}`).join(", ");
}

function Mark({ kind }: { kind: string }) {
  if (kind === "pass") return <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true"><circle cx="6" cy="6" r="5.2" fill="#111" /></svg>;
  if (kind === "format") return <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true"><circle cx="6" cy="6" r="4.6" fill="none" stroke="#9a5b00" strokeWidth="1.6" /></svg>;
  if (kind === "error" || kind === "missing") return <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true"><path d="M1 6h10" stroke="#8a8a86" strokeWidth="2" /></svg>;
  return <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true"><path d="M2 2l8 8M10 2l-8 8" stroke="#b3261e" strokeWidth="1.9" /></svg>;
}
