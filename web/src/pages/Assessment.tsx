import { useEffect, useState } from "react";
import { api, q, type Assessment as A, type Cell, secs, usd } from "../api";
import { Icon, Mark, Ring, Spinner } from "../ui";
import { CostBars } from "./Models";

const VERDICT = { replace: ["Can replace", "ink"], partial: ["Can take part", "accent"], not_yet: ["Not yet", "bad"] } as const;

export default function Assessment({ root, runId }: { root: string; runId: string }) {
  const [a, setA] = useState<A | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState<string | null>(null);

  useEffect(() => {
    api<A>(`/api/assessment/${runId}?${q({ path: root })}`).then(setA).catch((e) => setError(e.message));
  }, [root, runId]);
  if (error) return <div className="error" role="alert">{error}</div>;
  if (!a) return <div className="row note"><Spinner />Grading…</div>;

  const cur = a.models.find((m) => m.current)!;
  const best = a.models.find((m) => m.id === a.best);
  const cands = a.models.filter((m) => !m.current);
  const test = a.tests.find((t) => t.id === open);
  const tags = [...new Set(cands.flatMap((m) => m.parts?.map((p) => p.tag) ?? []))];
  const max = Math.max(...a.models.map((m) => m.monthly_cost ?? 0)) || 1;
  const tone = best?.verdict === "replace" ? "var(--ink)" : best?.verdict === "partial" ? "var(--accent)" : "var(--bad)";

  return (
    <main className="stack" style={{ gap: 40 }}>
      <section className="row fade" style={{ alignItems: "stretch", gap: 20 }}>
        <div className="card stack" style={{ flex: "999 1 560px", minWidth: 0, gap: 18 }}>
          <span className="eyebrow"><span className="pip" style={{ background: tone }} />Assessment · {a.workload} · {a.tests.length} tests{a.offline && " · offline sample"}</span>
          <div className="row" style={{ gap: 28, alignItems: "center", flexWrap: "nowrap" }}>
            {best && <span style={{ color: tone, flex: "none" }}><Ring value={best.passed} total={best.total} size={132} label="passed" /></span>}
            <h1 className="md">{a.headline}</h1>
          </div>
          {best?.why && <p className="lede" style={{ fontSize: 16 }}>{best.why}</p>}
          {a.caveat && <div className="banner info"><Icon name="sparkle" size={18} /><div>{a.caveat}</div></div>}
        </div>
        {best && cur.monthly_cost != null && best.monthly_cost != null && (
          <div className="card dark stack" style={{ flex: "1 1 300px", gap: 0, justifyContent: "space-between" }}>
            <span className="label" style={{ paddingBottom: 14 }}>Per month</span>
            <div>
              <div className="cost"><span>{cur.name}</span><span className="num">{usd(cur.monthly_cost)}</span></div>
              <div className="cost"><span>{best.name}</span><span className="num">{usd(best.monthly_cost)}</span></div>
            </div>
            <div style={{ borderTop: "1px solid #2c2c2a", paddingTop: 16 }}>
              <span className="label">You would save</span>
              <div className="num" style={{ fontSize: 44, marginTop: 4 }}>{usd(cur.monthly_cost - best.monthly_cost)}</div>
              {best.saving != null && <span className="chip good" style={{ marginTop: 6 }}>{Math.round(best.saving * 100)}% cheaper</span>}
            </div>
          </div>
        )}
      </section>

      <section className="stack">
        <div className="section-head">
          <h2>Scoreboard <span className="note">· click a test to see every answer</span></h2>
          <div className="row note" style={{ gap: 16, fontSize: 13 }}>
            <span className="row" style={{ gap: 6 }}><Mark kind="pass" />Right</span>
            <span className="row" style={{ gap: 6 }}><Mark kind="fail" />Wrong</span>
            <span className="row" style={{ gap: 6 }}><Mark kind="format" />Format only</span>
            <span className="row" style={{ gap: 6 }}><Mark kind="error" />No answer</span>
          </div>
        </div>
        <div className="card scroll" style={{ padding: "6px 24px" }}>
          <table className="t" style={{ minWidth: 960 }}>
            <thead><tr><th>Model</th><th>Passed</th><th>Tests</th><th className="r">Per call</th><th className="r">Per month</th><th className="r">Speed</th><th>Verdict</th></tr></thead>
            <tbody>
              {a.models.map((m) => (
                <tr key={m.id} className={m.id === a.best ? "sel" : ""}>
                  <th scope="row"><div style={{ fontFamily: "var(--display)", fontWeight: 600 }}>{m.name}</div><div className="sub">{m.current ? "your model now" : m.id}</div></th>
                  <td><span className="num" style={{ fontSize: 20 }}>{m.passed}<span style={{ color: "var(--faint)" }}>/{m.total}</span></span></td>
                  <td><div className="dots">{a.tests.map((t) => {
                    const c = a.grid[m.id]?.[t.id];
                    return <button key={t.id} className={`dot ${open === t.id ? "on" : ""}`} onClick={() => setOpen(open === t.id ? null : t.id)}
                      aria-label={`${t.id} on ${m.name}: ${c?.detail ?? "no result"}`} title={`${t.id}: ${c?.detail ?? ""}`}><Mark kind={c?.kind ?? "missing"} /></button>;
                  })}</div></td>
                  <td className="r num">{usd(m.cost_per_call, 5)}</td>
                  <td className="r num">{usd(m.monthly_cost)}</td>
                  <td className="r num">{secs(m.median_ms)}</td>
                  <td>{m.verdict ? <span className={`chip ${VERDICT[m.verdict][1]}`}>{VERDICT[m.verdict][0]}</span> : <span className="chip outline">Baseline</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {test && (
            <div className="drawer fade" key={test.id}>
              <div className="stack" style={{ gap: 8 }}>
                <div className="row" style={{ gap: 6 }}><h3 className="mono" style={{ fontSize: 14 }}>{test.id}</h3>
                  {test.critical && <span className="chip bad">critical</span>}{test.tags.map((t) => <span key={t} className="chip">{t}</span>)}</div>
                <span className="label">Input</span><pre className="answer">{Object.entries(test.input).map(([k, v]) => `${k}: ${v}`).join("\n\n")}</pre>
                <span className="label">Expected</span><pre className="answer" style={{ background: "var(--good-soft)" }}>{test.expect.map(describe).join("\n")}</pre>
              </div>
              {a.models.map((m) => <Answer key={m.id} name={m.name} cell={a.grid[m.id]?.[test.id]} />)}
            </div>
          )}
        </div>
      </section>

      {tags.length > 1 && (
        <section className="stack">
          <div className="section-head"><h2>Which parts of the job can move</h2>
            <span className="note">A part can move when the model passes every test there your current model passes, with no critical miss.</span></div>
          <div className="card scroll" style={{ padding: "6px 24px" }}>
            <table className="t">
              <thead><tr><th>Part of the job</th><th>{cur.name}</th>{cands.map((m) => <th key={m.id}>{m.name}</th>)}</tr></thead>
              <tbody>{tags.map((tag) => {
                const base = cands[0]?.parts?.find((p) => p.tag === tag);
                return (
                  <tr key={tag}>
                    <th scope="row"><div style={{ fontFamily: "var(--display)", fontWeight: 600 }}>{tag}</div><div className="sub">{base?.tests} tests</div></th>
                    <td className="num">{base?.current_passed}/{base?.tests}</td>
                    {cands.map((m) => {
                      const p = m.parts?.find((x) => x.tag === tag);
                      return <td key={m.id}><div className="row" style={{ gap: 8 }}><span className={`chip ${p?.can_move ? "ink" : "outline"}`}>{p?.can_move ? <><Icon name="check" size={12} />Can move</> : "Keep"}</span>
                        <span className="num" style={{ color: "var(--muted)" }}>{p?.passed}/{p?.tests}</span></div></td>;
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
          <h2>Why each verdict</h2>
          <div className="stack" style={{ gap: 12 }}>{cands.map((m) => (
            <div key={m.id} className="row" style={{ alignItems: "flex-start", flexWrap: "nowrap" }}>
              {m.verdict && <span className={`chip ${VERDICT[m.verdict][1]}`} style={{ flex: "none" }}>{VERDICT[m.verdict][0]}</span>}
              <span className="note"><b>{m.name}.</b> {m.why}</span>
            </div>))}</div>
          <div className="sub" style={{ marginTop: "auto" }}>Raw requests and responses: {a.raw}</div>
        </div>
      </section>
    </main>
  );
}

function Answer({ name, cell }: { name: string; cell?: Cell }) {
  const ok = cell?.kind === "pass";
  return (
    <div className="stack" style={{ gap: 8 }}>
      <div className="row" style={{ gap: 8 }}><Mark kind={cell?.kind ?? "missing"} /><h3 style={{ fontSize: 14 }}>{name}</h3></div>
      {!ok && <div style={{ fontSize: 13, color: "var(--bad)", lineHeight: 1.45 }}>{cell?.detail}</div>}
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
