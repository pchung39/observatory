import { useState } from "react";
import { api, type Call, type Fact, type Scan } from "../api";
import { Icon, LogoMark, Spinner, Sure } from "../ui";

type Props = { scan: Scan | null; onScan: (s: Scan) => void; onChoose: (c: Call) => void; onSaved: (workload: string) => void };

const HOW = [
  ["Find", "Reads your code without running it and maps every AI call."],
  ["Test", "Drafts tests from each call's real job. You approve them."],
  ["Pick", "Three open-weight models from the live market."],
  ["Run", "Every test on every model, timed and saved."],
  ["Decide", "What can switch: all of the job, part of it, or nothing yet."],
];

export default function Project({ scan, onScan, onChoose, onSaved }: Props) {
  const [source, setSource] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [sel, setSel] = useState(0);
  const [changing, setChanging] = useState(false);

  const open = async () => {
    setBusy(true); setError(null);
    try { onScan(await api<Scan>("/api/open", { source })); setSel(0); setChanging(false); }
    catch (e) { setError(String((e as Error).message)); }
    finally { setBusy(false); }
  };

  const box = (
    <form className="stack" style={{ gap: 10 }} onSubmit={(e) => { e.preventDefault(); open(); }}>
      <div className="omnibox">
        <label htmlFor="src" style={{ position: "absolute", left: -9999 }}>A local folder or a GitHub URL</label>
        <input id="src" value={source} onChange={(e) => setSource(e.target.value)} autoComplete="off" spellCheck={false} autoFocus
          placeholder="A folder or a GitHub URL" />
        <button className="btn" disabled={!source.trim() || busy}>{busy ? <><Spinner />Reading</> : <>Analyze<Icon name="arrow" /></>}</button>
      </div>
      <span className="small muted">Read on this machine. Nothing is sent anywhere until you approve it.</span>
      {error && <p className="error" role="alert">{error}</p>}
    </form>
  );

  if (!scan) {
    return (
      <div className="stack" style={{ gap: 72, paddingTop: 24 }}>
        <section className="stack" style={{ gap: 28 }}>
          <LogoMark size={36} />
          <h1 className="xl" style={{ maxWidth: 820 }}>Can an open-weight model do your frontier model's job?</h1>
          <p className="lede">Point Observatory at your app. It finds every AI call, tests cheaper open-weight models on the exact job each
            one does, and tells you what you can switch.</p>
          {box}
        </section>
        <ol className="how" aria-label="How it works">
          {HOW.map(([k, v], i) => (
            <li key={k}>
              <span className="mono faint">0{i + 1}</span><h3>{k}</h3><span className="small muted">{v}</span>
            </li>
          ))}
        </ol>
      </div>
    );
  }

  const call = scan.calls[sel];
  const name = scan.root.split("/").filter(Boolean).pop() ?? scan.root;
  const providers = new Set(scan.calls.map((c) => c.workload.call.provider.value));
  const saved = scan.project?.workloads?.map((w) => w.id) ?? [];

  return (
    <>
      <header className="head">
        <div className="stack">
          <span className="kicker">Project</span>
          <h1>{name}</h1>
          <div className="meta">
            <span><b>{scan.files_read}</b> files read</span>
            <span><b>{scan.calls.length}</b> AI call{scan.calls.length === 1 ? "" : "s"}</span>
            <span><b>{providers.size}</b> provider{providers.size === 1 ? "" : "s"}</span>
            <span><b>{scan.possible.length}</b> unclear</span>
          </div>
          <span className="mono faint">{scan.root}</span>
        </div>
        <button className="btn link" onClick={() => setChanging((c) => !c)}>{changing ? "Cancel" : "Change project"}</button>
      </header>
      {changing && <div style={{ paddingBottom: 40 }}>{box}</div>}

      <section className="sec">
        <div className="sl"><b>AI calls</b>Choose the one to test. Each is a separate job a cheaper model might take over.</div>
        {scan.calls.length === 0 ? (
          <p className="muted">No AI calls found. Observatory recognises the OpenAI, Anthropic, Mistral and OpenRouter SDKs, clients passed
            through wrappers, and plain HTTP calls to them, in Python and TypeScript.</p>
        ) : (
          <div className="list" role="radiogroup" aria-label="AI calls">
            {scan.calls.map((c, i) => {
              const w = c.workload.call;
              return (
                <button key={c.id} className={`item ${i === sel ? "on" : ""}`} role="radio" aria-checked={i === sel} onClick={() => setSel(i)}>
                  <span className="radio" />
                  <span className="stack" style={{ gap: 4 }}>
                    <span className="title">{c.id}</span>
                    <span className="mono muted">{w.path}:{w.line}</span>
                    <span className="row" style={{ gap: 14, marginTop: 4 }}>
                      {/json/i.test(w.response_format.value) && <span className="tag">JSON answer</span>}
                      {c.agent && <span className="tag warn">Agent loop</span>}
                      {saved.includes(c.id) && <span className="tag good">Tests saved</span>}
                    </span>
                  </span>
                  <span className="right">
                    <span className="small" style={{ fontWeight: 500 }}>{w.provider.value}</span>
                    <span className="mono muted">{w.model.status === "unknown" ? "set at runtime" : w.model.value}</span>
                  </span>
                </button>
              );
            })}
          </div>
        )}
      </section>

      {scan.possible.length > 0 && (
        <section className="sec">
          <div className="sl"><b>Unclear</b>Calls that may reach a model through code Observatory cannot follow.</div>
          <ul className="plain">{scan.possible.map((p) => <li key={`${p.path}:${p.line}`}><span className="mono">{p.path}:{p.line}</span> · {p.why}</li>)}</ul>
        </section>
      )}

      {call && <Harness call={call} />}

      {call && (
        <section className="sec">
          <div />
          <div className="row between">
            <span className="muted small">Next, a frontier model drafts tests for <b style={{ color: "var(--ink)" }}>{call.id}</b>. You see what is sent first.</span>
            <div className="row">
              {saved.includes(call.id) && <button className="btn ghost" onClick={() => onSaved(call.id)}>Use saved tests</button>}
              <button className="btn" onClick={() => onChoose(call)}>Draft tests<Icon name="arrow" /></button>
            </div>
          </div>
        </section>
      )}
    </>
  );
}

const clip = (s: string, n = 140) => (s.length > n ? `${s.slice(0, n)}…` : s);

function Harness({ call }: { call: Call }) {
  const w = call.workload, h = call.harness;
  const parse: Fact = h?.on_bad_output && h.on_bad_output.status !== "unknown" ? h.on_bad_output : w.call.validation;
  const flow: [string, Fact][] = [
    ["Input", h?.upstream ?? w.call.inputs], ["Prompt", w.call.prompt], ["Model", w.call.model],
    ["Parse and check", parse], ["Used by", w.call.downstream],
  ];
  const facts: [string, Fact | undefined][] = [
    ["Answer format", h?.schema ?? w.call.response_format], ["Retries", h?.retries ?? w.call.retries], ["Fallback", h?.fallback],
    ["Empty answers", h?.null_handling], ["Side effects", h?.side_effects ?? w.call.side_effects],
  ];
  const show = (f: Fact) => (f.status === "unknown" && f.note && /^(None|unknown)$/.test(f.value) ? f.note : clip(f.value));

  return (
    <section className="sec fade" key={call.id}>
      <div className="sl">
        <b>Harness</b>What surrounds the call, read from the code.
        <div className="stack small" style={{ gap: 6, marginTop: 16 }}>
          <span className="row" style={{ gap: 8 }}><Sure status="observed" />Seen in code</span>
          <span className="row" style={{ gap: 8 }}><Sure status="inferred" />Inferred</span>
          <span className="row" style={{ gap: 8 }}><Sure status="unknown" />Unknown</span>
        </div>
      </div>
      <div className="stack" style={{ gap: 28 }}>
        {call.agent && <p className="note warn">This is an agent loop: {call.agent}. Tests check whether a model takes the right step, not a whole run.</p>}
        <div className="flow" role="list" aria-label="How the call flows through the app">
          {flow.map(([k, f]) => (
            <div key={k} role="listitem" className={`step ${f.status}`}>
              <span className="k"><Sure status={f.status} />{k}</span>
              <span className="v">{show(f)}</span>
              {f.note && f.status === "inferred" && <span className="small muted">{clip(f.note, 110)}</span>}
              {f.cite[0] && <span className="mono faint" style={{ fontSize: 11.5 }}>{f.cite[0]}</span>}
            </div>
          ))}
        </div>
        <dl className="dl">
          {facts.filter(([, f]) => f).map(([k, f]) => (
            <div key={k} style={{ display: "contents" }}>
              <dt>{k}</dt>
              <dd className="row" style={{ gap: 10, flexWrap: "nowrap", alignItems: "baseline" }}>
                <Sure status={f!.status} /><span>{f!.value}{f!.cite[0] && <span className="mono faint"> · {f!.cite[0]}</span>}</span></dd>
            </div>
          ))}
        </dl>
        {h && h.unknowns.length > 0 && (
          <div className="stack" style={{ gap: 6 }}>
            <span className="small muted">What the code cannot tell us</span>
            <ul className="plain">{h.unknowns.map((u) => <li key={u}>{u}</li>)}</ul>
          </div>
        )}
        <div className="code" aria-label={`${call.snippet.path} around line ${call.snippet.focus}`}>
          {call.snippet.lines.map((l, i) => {
            const n = call.snippet.start + i;
            return <div key={n} className={n === call.snippet.focus ? "focus" : ""}><span className="n">{n}</span>{l}</div>;
          })}
        </div>
      </div>
    </section>
  );
}
