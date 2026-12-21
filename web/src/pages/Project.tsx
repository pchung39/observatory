import { useState } from "react";
import { api, type Call, type Fact, type Scan } from "../api";
import { Icon, OrbitArt, Provider, Spinner } from "../ui";

type Props = { scan: Scan | null; onScan: (s: Scan) => void; onChoose: (c: Call) => void; onSaved: (workload: string) => void };

const HOW = [
  ["Find", "Reads your code, never runs it, and maps every AI call and its harness."],
  ["Test", "Drafts tests from the call's real job. You edit and approve them."],
  ["Pick", "Three open-weight models from the live market: strongest, best value, cheapest."],
  ["Run", "Every test on every model, timed and saved. Nothing hidden."],
  ["Decide", "Which models can take over, all of the job or just a part."],
];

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
  const saved = scan?.project?.workloads?.map((w) => w.id) ?? [];
  const isGit = /github\.com/.test(source);
  const providers = new Set(scan?.calls.map((c) => c.workload.call.provider.value));

  return (
    <main className="stack" style={{ gap: 40 }}>
      <section className="hero">
        <div className="stack" style={{ gap: 22 }}>
          <span className="eyebrow"><span className="pip" />Open-weight readiness check</span>
          <h1>Can an open-weight model do your frontier model's job?</h1>
          <p className="lede">Point Observatory at your app. It finds every AI call, tests cheaper open-weight models on the
            exact job each one does, and tells you what you can switch: all of it, part of it, or nothing yet.</p>
          <form className="search" onSubmit={(e) => { e.preventDefault(); open(); }}>
            <span style={{ color: "var(--muted)" }}><Icon name={isGit ? "github" : "folder"} size={20} /></span>
            <label htmlFor="src" className="label" style={{ position: "absolute", left: -9999 }}>A local folder or a GitHub URL</label>
            <input id="src" value={source} onChange={(e) => setSource(e.target.value)} autoComplete="off" spellCheck={false}
              placeholder="~/code/my-app  or  https://github.com/org/repo" />
            <button className="btn accent" disabled={!source.trim() || busy}>{busy ? <><Spinner />Reading</> : <>Analyze<Icon name="arrow" /></>}</button>
          </form>
          <p className="note" style={{ color: "var(--muted)", display: "flex", gap: 8, alignItems: "center" }}>
            <Icon name="lock" size={14} />Analysis runs on this machine. Nothing is sent anywhere until you approve it.</p>
          {error && <div className="error" role="alert">{error}</div>}
        </div>
        <OrbitArt />
      </section>

      {!scan && (
        <section className="steps5" aria-label="How it works">
          {HOW.map(([k, v], i) => <div key={k}><span className="k">0{i + 1} · {k}</span><span className="note">{v}</span></div>)}
        </section>
      )}

      {scan && (
        <section className="stack fade" style={{ gap: 20 }}>
          <div className="stats">
            <div className="stat"><span className="label">Files read</span><span className="v">{scan.files_read}</span></div>
            <div className="stat"><span className="label">AI calls</span><span className="v">{scan.calls.length}</span></div>
            <div className="stat"><span className="label">Providers</span><span className="v">{providers.size}</span></div>
            <div className="stat"><span className="label">Unclear calls</span><span className="v" style={{ color: scan.possible.length ? "var(--warn)" : undefined }}>{scan.possible.length}</span></div>
          </div>

          {scan.calls.length === 0 ? (
            <div className="card stack">
              <h2>No AI calls found</h2>
              <p className="note">Observatory recognises the OpenAI, Anthropic, Mistral and OpenRouter SDKs, clients passed through wrappers
                (tracing, instructor), and plain HTTP calls to them, in Python and TypeScript.</p>
            </div>
          ) : (
            <>
              <div className="section-head"><h2>Choose a call to test</h2><span className="note">{scan.root}</span></div>
              <div className="calls" role="radiogroup" aria-label="AI calls">
                {scan.calls.map((c, i) => <CallCard key={c.id} c={c} on={i === sel} onClick={() => setSel(i)} />)}
              </div>
            </>
          )}
          {scan.possible.length > 0 && (
            <details className="card flat">
              <summary style={{ cursor: "pointer" }}><span className="label">{scan.possible.length} call{scan.possible.length > 1 ? "s" : ""} it could not trace</span></summary>
              <ul className="plain" style={{ marginTop: 12 }}>{scan.possible.map((p) => <li key={`${p.path}:${p.line}`}><span className="mono">{p.path}:{p.line}</span> — {p.why}</li>)}</ul>
            </details>
          )}
        </section>
      )}

      {call && <Harness call={call} />}

      {call && (
        <div className="actionbar fade">
          <span style={{ fontFamily: "var(--display)", fontWeight: 600 }}>{call.id} <span style={{ color: "#9d9d9a", fontWeight: 500 }}>· {call.workload.call.path}:{call.workload.call.line}</span></span>
          <div className="row">
            {saved.includes(call.id) && <button className="btn ghost small" onClick={() => onSaved(call.id)}>Use saved tests</button>}
            {saved.length > 0 && !saved.includes(call.id) && saved.map((w) => <button key={w} className="btn ghost small" onClick={() => onSaved(w)}>Use saved: {w}</button>)}
            <button className="btn" onClick={() => onChoose(call)}><Icon name="sparkle" />Draft tests<Icon name="arrow" /></button>
          </div>
        </div>
      )}
    </main>
  );
}

const clip = (s: string, n = 90) => (s.length > n ? `${s.slice(0, n)}…` : s);

function CallCard({ c, on, onClick }: { c: Call; on: boolean; onClick: () => void }) {
  const w = c.workload.call;
  return (
    <button className={`callcard ${on ? "on" : ""}`} role="radio" aria-checked={on} onClick={onClick}>
      <div className="row between"><Provider name={w.provider.value} />{on && <span className="chip accent"><Icon name="check" size={12} />Selected</span>}</div>
      <div>
        <h3>{c.id}</h3>
        <div className="sub">{w.path}:{w.line}{w.function ? ` · ${w.function}()` : ""}</div>
      </div>
      <div className="note" style={{ fontSize: 13.5 }}>{clip(w.prompt.value, 110)}</div>
      <div className="row" style={{ gap: 6 }}>
        <span className="chip outline mono">{w.model.status === "unknown" ? "model set at runtime" : w.model.value}{w.model.status === "inferred" && " (default)"}</span>
        {/json/i.test(w.response_format.value) && <span className="chip">JSON</span>}
        {c.agent && <span className="chip warn">Agent loop</span>}
        {w.retries.status === "observed" && !/none/i.test(w.retries.value) && <span className="chip">Retries</span>}
      </div>
    </button>
  );
}

function Harness({ call }: { call: Call }) {
  const w = call.workload, h = call.harness;
  const parse: Fact = h?.on_bad_output && h.on_bad_output.status !== "unknown" ? h.on_bad_output : w.call.validation;
  const nodes: [string, string, Fact][] = [
    ["input", "Input", h?.upstream ?? w.call.inputs],
    ["prompt", "Prompt", w.call.prompt],
    ["model", "Model", w.call.model],
    ["parse", "Parse & check", parse],
    ["out", "Used by", w.call.downstream],
  ];
  const extra: [string, Fact | undefined][] = [
    ["Answer format", h?.schema ?? w.call.response_format], ["Retries", h?.retries ?? w.call.retries], ["Fallback", h?.fallback],
    ["Empty answers", h?.null_handling], ["Side effects", h?.side_effects ?? w.call.side_effects],
  ];
  return (
    <section className="card stack fade" style={{ gap: 24 }} key={call.id}>
      <div className="section-head">
        <div className="stack" style={{ gap: 4 }}>
          <span className="label">The harness</span>
          <h2>How <span className="mono" style={{ fontSize: 19 }}>{call.id}</span> sits in your app</h2>
        </div>
        <div className="row" style={{ gap: 6 }}>
          <span className="chip outline" style={{ borderColor: "var(--ink)" }}>Seen in code</span><span className="chip dashed">Inferred</span><span className="chip">Unknown</span>
        </div>
      </div>
      {call.agent && (
        <div className="banner warn"><Icon name="warn" size={18} />
          <div><b>This is an agent loop.</b> Observatory found that {call.agent}. Tests will check whether a model takes the right step, such as
            calling the right tool, but they cannot replay your tools across turns yet.</div>
        </div>
      )}
      <div className="pipe" role="list" aria-label="How the call flows through the app">
        {nodes.map(([icon, name, f]) => (
          <div key={name} role="listitem" className={`node ${f.status}`} title={f.note ?? undefined}>
            <div className="label"><Icon name={icon} size={14} />{name === "Model" ? `Model · ${w.call.api}` : name}</div>
            <div className="v">{f.status === "unknown" && f.note && /^(None|unknown)$/.test(f.value) ? f.note : clip(f.value, 150)}</div>
            {f.note && f.status !== "unknown" && <div className="v" style={{ color: "var(--muted)", fontSize: 12 }}>{clip(f.note, 120)}</div>}
            {f.cite[0] && <div className="sub" style={{ marginTop: "auto" }}>{f.cite[0]}</div>}
          </div>
        ))}
      </div>
      <div className="facts">
        {extra.filter(([, f]) => f).map(([k, f]) => (
          <div key={k} className="fact">
            <div className="row between"><span className="label">{k}</span>
              <span className={`chip ${f!.status === "observed" ? "outline" : f!.status === "inferred" ? "dashed" : ""}`}>{f!.status}</span></div>
            <span>{f!.value}</span>{f!.cite[0] && <span className="sub">{f!.cite.join(", ")}</span>}
          </div>
        ))}
      </div>
      {h && h.unknowns.length > 0 && (
        <div className="banner info"><Icon name="sparkle" size={18} />
          <div><b>What the code cannot tell us</b><ul className="plain" style={{ color: "inherit", marginTop: 4 }}>{h.unknowns.map((u) => <li key={u}>{u}</li>)}</ul></div>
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
