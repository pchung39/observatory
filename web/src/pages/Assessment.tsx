import { useEffect, useState } from "react";
import { api, q, type Assessment as A, type Cell, secs, usd } from "../api";
import { Legend, Mark, Spinner } from "../ui";
import { CostBars } from "./Models";

const VERDICT = { replace: ["Can replace", "ink"], partial: ["Can take part", "accent"], not_yet: ["Not yet", "bad"] } as const;

export default function Assessment({ root, runId }: { root: string; runId: string }) {
  const [a, setA] = useState<A | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState<string | null>(null);

  useEffect(() => {
    api<A>(`/api/assessment/${runId}?${q({ path: root })}`).then(setA).catch((e) => setError(e.message));
  }, [root, runId]);
  if (error) return <p className="error" role="alert">{error}</p>;
  if (!a) return <p className="row muted"><Spinner />Grading</p>;

  const cur = a.models.find((m) => m.current)!;
  const best = a.models.find((m) => m.id === a.best);
  const cands = a.models.filter((m) => !m.current);
  const test = a.tests.find((t) => t.id === open);
  const tags = [...new Set(cands.flatMap((m) => m.parts?.map((p) => p.tag) ?? []))];
  const max = Math.max(...a.models.map((m) => m.monthly_cost ?? 0)) || 1;
  const saved = best && cur.monthly_cost != null && best.monthly_cost != null ? cur.monthly_cost - best.monthly_cost : null;

  return (
    <>
      <header className="head">
        <div className="stack" style={{ maxWidth: 820 }}>
          <span className="kicker">Results for <b>{a.workload}</b> · {a.tests.length} tests{a.offline && " · offline sample"}</span>
          {best?.verdict && <span><span className={`pill ${VERDICT[best.verdict][1]}`}>{VERDICT[best.verdict][0]}</span></span>}
          <h1>{a.headline}</h1>
          {best?.why && <p className="lede">{best.why}</p>}
        </div>
      </header>

      {best && (
        <div className="figures">
          <div className="figure"><span className="v">{best.passed}<span className="faint">/{best.total}</span></span><span className="k">{best.name} passed</span></div>
          <div className="figure"><span className="v">{cur.passed}<span className="faint">/{cur.total}</span></span><span className="k">{cur.name} passed</span></div>
          {saved != null && <div className="figure"><span className="v">{usd(saved)}</span><span className="k">saved per month{best.saving != null && `, ${Math.round(best.saving * 100)}% less`}</span></div>}
          <div className="figure"><span className="v">{secs(best.median_ms)}</span><span className="k">median answer, vs {secs(cur.median_ms)}</span></div>
        </div>
      )}
      {a.caveat && <p className="note" style={{ padding: "18px 0 8px" }}>{a.caveat}</p>}

      <section className="sec">
        <div className="sl"><b>Scoreboard</b>Click any mark to compare every model's answer with the expected one.<div style={{ marginTop: 16 }}><Legend vertical /></div></div>
        <div className="stack" style={{ gap: 0 }}>
          <div className="scroll">
            <table className="t" style={{ minWidth: 760 }}>
              <thead><tr><th>Model</th><th>Passed</th><th>Tests</th><th className="r">Per call</th><th className="r">Per month</th><th className="r">Speed</th><th>Verdict</th></tr></thead>
              <tbody>
                {a.models.map((m) => (
                  <tr key={m.id} className={m.id === a.best ? "sel" : ""}>
                    <th scope="row" style={{ fontWeight: 400 }}><div style={{ fontWeight: 600 }}>{m.name}</div><div className="small muted">{m.current ? "your model now" : m.id}</div></th>
                    <td className="num">{m.passed}<span className="faint">/{m.total}</span></td>
                    <td><div className="dots">{a.tests.map((t) => {
                      const c = a.grid[m.id]?.[t.id];
                      return <button key={t.id} className={`dot ${open === t.id ? "on" : ""}`} onClick={() => setOpen(open === t.id ? null : t.id)}
                        aria-label={`${t.id} on ${m.name}: ${c?.detail ?? "no result"}`} title={`${t.id}: ${c?.detail ?? ""}`}><Mark kind={c?.kind ?? "missing"} /></button>;
                    })}</div></td>
                    <td className="r num small">{usd(m.cost_per_call, 5)}</td>
                    <td className="r num small">{usd(m.monthly_cost)}</td>
                    <td className="r num small">{secs(m.median_ms)}</td>
                    <td>{m.verdict ? <span className={`pill ${VERDICT[m.verdict][1]}`}>{VERDICT[m.verdict][0]}</span> : <span className="small muted">Baseline</span>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {test && (
            <div className="compare fade" key={test.id} style={{ borderTop: "1px solid var(--rule)" }}>
              <div className="stack" style={{ gap: 8 }}>
                <span className="row" style={{ gap: 10 }}><b className="mono" style={{ fontSize: 13 }}>{test.id}</b>
                  {test.critical && <span className="tag bad">critical</span>}{test.tags.map((t) => <span key={t} className="tag plain">{t}</span>)}</span>
                <span className="small muted">Input</span><pre className="answer">{Object.entries(test.input).map(([k, v]) => `${k}: ${v}`).join("\n\n")}</pre>
                <span className="small muted">Expected</span><pre className="answer" style={{ background: "#eef6ef" }}>{test.expect.map(describe).join("\n")}</pre>
              </div>
              {a.models.map((m) => <Answer key={m.id} name={m.name} cell={a.grid[m.id]?.[test.id]} />)}
            </div>
          )}
        </div>
      </section>

      {tags.length > 1 && (
        <section className="sec">
          <div className="sl"><b>Parts of the job</b>A part can move when a model passes every test there that your current model passes, with no critical miss.</div>
          <div className="scroll">
            <table className="t">
              <thead><tr><th>Part</th><th>{cur.name}</th>{cands.map((m) => <th key={m.id}>{m.name}</th>)}</tr></thead>
              <tbody>{tags.map((tag) => {
                const base = cands[0]?.parts?.find((p) => p.tag === tag);
                return (
                  <tr key={tag}>
                    <th scope="row" style={{ fontWeight: 500 }}>{tag} <span className="faint small">· {base?.tests}</span></th>
                    <td className="num small">{base?.current_passed}/{base?.tests}</td>
                    {cands.map((m) => {
                      const p = m.parts?.find((x) => x.tag === tag);
                      return <td key={m.id}><span className={`tag ${p?.can_move ? "good" : "plain"}`} style={{ color: p?.can_move ? undefined : "var(--faint)" }}>
                        {p?.can_move ? "Can move" : "Keep"}</span> <span className="num small muted">{p?.passed}/{p?.tests}</span></td>;
                    })}
                  </tr>
                );
              })}</tbody>
            </table>
          </div>
        </section>
      )}

      <section className="sec">
        <div className="sl"><b>Cost per month</b>At your traffic.</div>
        <CostBars rows={a.models.map((m) => ({ name: m.name, v: m.monthly_cost, now: m.current }))} max={max} />
      </section>

      <section className="sec">
        <div className="sl"><b>Why</b>The rule behind each verdict.</div>
        <div className="stack" style={{ gap: 14 }}>
          {cands.map((m) => (
            <div key={m.id} className="stack" style={{ gap: 4 }}>
              <span className="row" style={{ gap: 10 }}><b style={{ fontWeight: 600 }}>{m.name}</b>{m.verdict && <span className={`pill ${VERDICT[m.verdict][1]}`}>{VERDICT[m.verdict][0]}</span>}</span>
              <span className="small" style={{ color: "var(--ink-2)" }}>{m.why}</span>
            </div>))}
          <span className="mono faint" style={{ marginTop: 8 }}>Raw requests and responses: {a.raw}</span>
        </div>
      </section>
    </>
  );
}

function Answer({ name, cell }: { name: string; cell?: Cell }) {
  const ok = cell?.kind === "pass";
  return (
    <div className="stack" style={{ gap: 8 }}>
      <span className="row" style={{ gap: 8 }}><Mark kind={cell?.kind ?? "missing"} /><b style={{ fontWeight: 600, fontSize: 14 }}>{name}</b></span>
      {!ok && <span className="small" style={{ color: "var(--bad)" }}>{cell?.detail}</span>}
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
