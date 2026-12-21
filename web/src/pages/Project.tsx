import { useState } from "react";
import { api, type Call, type Fact, type Scan } from "../api";

type Props = { scan: Scan | null; onScan: (s: Scan) => void; onChoose: (c: Call) => void; onSaved: (workload: string) => void };

export default function Project({ scan, onScan, onChoose, onSaved }: Props) {
  const [source, setSource] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [sel, setSel] = useState(0);

  const open = async () => {
    setBusy(true); setError(null);
    try { onScan(await api<Scan>("/api/open", { source })); setSel(0); }
    catch (e) { setError(String((e as Error).message)); }
    finally { setBusy(false); }
  };
  const call = scan?.calls[sel];
  const saved = scan?.project?.workloads?.[0]?.id;

  return (
    <main className="stack" style={{ gap: 32 }}>
      <section className="stack">
        <div className="label">01 · Project</div>
        <h1>Can an open-weight model do your frontier model's job?</h1>
        <p className="lede">Point Observatory at your app. It reads the code (it never runs it), finds every AI call and the harness
          around it, then tests cheaper open-weight models on the job that call does.</p>
        <form className="row" onSubmit={(e) => { e.preventDefault(); open(); }}>
          <label htmlFor="src" className="label" style={{ width: "100%" }}>A local folder or a GitHub URL</label>
          <input id="src" className="field grow" style={{ minWidth: 280 }} value={source} onChange={(e) => setSource(e.target.value)}
            placeholder="~/code/my-app   or   https://github.com/org/repo" />
          <button className="btn" disabled={!source.trim() || busy}>{busy ? "Reading…" : "Analyze"}</button>
        </form>
        {error && <div className="error" role="alert">{error}</div>}
      </section>

      {scan && (
        <section className="card stack" style={{ gap: 20 }}>
          <div className="label">Read {scan.files_read} files · found {scan.calls.length} AI call{scan.calls.length === 1 ? "" : "s"}
            {scan.possible.length > 0 && ` · ${scan.possible.length} possible`}</div>
          {scan.calls.length === 0 ? (
            <p className="note">No model calls were found. Observatory recognises the OpenAI, Anthropic and OpenRouter SDKs and
              plain HTTP calls to them, in Python and TypeScript.{scan.possible.length > 0 && " The possible calls below may reach a model through code it cannot read."}</p>
          ) : (
            <div className="scroll">
              <table className="t">
                <thead><tr><th style={{ width: 28 }}></th><th>Call</th><th>Model</th><th>Prompt</th><th>Answer is</th><th>Then the app</th></tr></thead>
                <tbody>
                  {scan.calls.map((c, i) => (
                    <tr key={c.workload.entry} className={`pick ${i === sel ? "sel" : ""}`} onClick={() => setSel(i)}>
                      <td><Radio on={i === sel} label={c.workload.entry} onClick={() => setSel(i)} /></td>
                      <th scope="row" style={{ fontWeight: 500 }}>{c.workload.entry}<div className="sub">{c.workload.call.path}:{c.workload.call.line}</div></th>
                      <td>{c.workload.call.model.value}<div className="sub">{c.workload.call.provider.value}</div></td>
                      <td>{clip(c.workload.call.prompt.value)}</td>
                      <td>{c.workload.call.response_format.value}</td>
                      <td>{clip(c.workload.call.downstream.value)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {scan.possible.length > 0 && (
            <details><summary className="label" style={{ cursor: "pointer" }}>Possible calls ({scan.possible.length})</summary>
              <ul className="plain">{scan.possible.map((p) => <li key={`${p.path}:${p.line}`}><span className="mono">{p.path}:{p.line}</span> — {p.why}</li>)}</ul>
            </details>
          )}
        </section>
      )}

      {call && <Harness call={call} />}

      {call && (
        <section className="row">
          <button className="btn" onClick={() => onChoose(call)}>Draft tests for {call.workload.entry}</button>
          {saved && <button className="btn ghost" onClick={() => onSaved(saved)}>Use the saved tests for {saved}</button>}
        </section>
      )}
    </main>
  );
}

function Radio({ on, label, onClick }: { on: boolean; label: string; onClick: () => void }) {
  return (
    <button aria-label={`Choose ${label}`} aria-pressed={on} onClick={(e) => { e.stopPropagation(); onClick(); }}
      style={{ border: 0, background: "none", padding: 4, cursor: "pointer" }}>
      <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true">
        <circle cx="6" cy="6" r="5" fill={on ? "#111" : "none"} stroke="#111" strokeWidth="1.5" />
      </svg>
    </button>
  );
}

const clip = (s: string, n = 90) => (s.length > n ? `${s.slice(0, n)}…` : s);

function Harness({ call }: { call: Call }) {
  const w = call.workload, h = call.harness;
  const parse: Fact = h?.on_bad_output && h.on_bad_output.status !== "unknown" ? h.on_bad_output : w.call.validation;
  const nodes: [string, Fact][] = [
    ["Input", h?.upstream ?? w.call.inputs],
    ["Prompt", w.call.prompt],
    [`Model · ${w.call.api}`, w.call.model],
    ["Parse & check", parse],
    ["Used by", w.call.downstream],
  ];
  const extra: [string, Fact | undefined][] = [
    ["Answer schema", h?.schema], ["Retries", h?.retries ?? w.call.retries], ["Fallback", h?.fallback],
    ["Empty answers", h?.null_handling], ["Side effects", h?.side_effects ?? w.call.side_effects],
  ];
  return (
    <section className="card stack" style={{ gap: 24 }}>
      <div className="row" style={{ justifyContent: "space-between" }}>
        <h2>The harness around {w.entry}</h2>
        <div className="row" style={{ gap: 8 }}>
          <span className="chip">Seen in code</span><span className="chip dashed">Inferred</span><span className="chip unknown">Unknown</span>
        </div>
      </div>
      <div className="pipe" role="list" aria-label="How the call flows through the app">
        {nodes.map(([name, f]) => (
          <div key={name} role="listitem" className={`node ${f.status}`} title={f.note ?? undefined}>
            <div className="label" style={{ fontSize: 11 }}>{name}</div>
            <div className="v">{clip(f.value, 140)}</div>
            {f.cite[0] && <div className="sub">{f.cite[0]}</div>}
          </div>
        ))}
      </div>
      <dl className="kv">
        {extra.filter(([, f]) => f).map(([k, f]) => (
          <div key={k} style={{ display: "contents" }}>
            <dt>{k}</dt>
            <dd><span className={`chip ${f!.status === "inferred" ? "dashed" : f!.status === "unknown" ? "unknown" : ""}`} style={{ marginRight: 8 }}>{f!.status}</span>
              {f!.value}{f!.cite[0] && <span className="sub"> · {f!.cite.join(", ")}</span>}</dd>
          </div>
        ))}
      </dl>
      {h && h.unknowns.length > 0 && (
        <div className="stack" style={{ gap: 6 }}>
          <div className="label">What the code cannot tell us</div>
          <ul className="plain">{h.unknowns.map((u) => <li key={u}>{u}</li>)}</ul>
        </div>
      )}
      <div className="code" aria-label={`${call.snippet.path} around line ${call.snippet.focus}`}>
        {call.snippet.lines.map((l, i) => {
          const n = call.snippet.start + i;
          return <div key={n} className={n === call.snippet.focus ? "focus" : ""}><span className="n">{n}</span>{l}</div>;
        })}
      </div>
    </section>
  );
}
