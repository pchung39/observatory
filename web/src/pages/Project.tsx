import { useState } from "react";
import { api, type Call, type Fact, type Scan } from "../api";
import { Bar, Icon, LogoMark, Provider, Spinner, Sure } from "../ui";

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
      <div className="omni">
        <span className="muted"><Icon name="folder" size={18} /></span>
        <label htmlFor="src" style={{ position: "absolute", left: -9999 }}>A local folder or a GitHub URL</label>
        <input id="src" value={source} onChange={(e) => setSource(e.target.value)} autoComplete="off" spellCheck={false} autoFocus
          placeholder="~/code/my-app or https://github.com/org/repo" />
        <button className="btn lg" disabled={!source.trim() || busy}>{busy ? <><Spinner />Reading</> : <>Analyze<Icon name="arrow" /></>}</button>
      </div>
      {error && <p className="error" role="alert">{error}</p>}
    </form>
  );

  if (!scan) {
    return (
      <div className="landing">
        <div className="land-bg" aria-hidden="true" />
        <section className="land-hero">
          <span className="land-logo"><LogoMark size={46} alive /></span>
          <span className="eyebrow"><span className="pulse" />Open-weight model testing, on your machine</span>
          <h1 className="hero">Can an open model do your <span className="hl">frontier model's</span> job?</h1>
          <p className="lede">Point Observatory at your app. It finds every AI call, tests cheaper open models on the exact job each one does,
            and tells you plainly what you can switch.</p>
          <div style={{ width: "100%", maxWidth: 680 }}>{box}</div>
          <div className="trust">
            <span><Icon name="lock" size={14} />Runs locally</span>
            <span><Icon name="eye" size={14} />Shows you everything before it is sent</span>
            <span><Icon name="rule" size={14} />Graded by fixed rules, not by AI</span>
          </div>
        </section>
        <ol className="land-steps" aria-label="How it works">
          {HOW.map(([k, v], i) => (
            <li key={k}><span className="node-n">{i + 1}</span><h3>{k}</h3><span className="small muted">{v}</span></li>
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
      <Bar crumb={<><span>Project</span><Icon name="chev" size={12} /><b>{name}</b>{call && <><Icon name="chev" size={12} /><b>{call.id}</b></>}</>}>
        {call && !call.unsupported && saved.includes(call.id) && <button className="btn ghost" onClick={() => onSaved(call.id)}>Use saved tests</button>}
        {call && <button className="btn accent" disabled={!!call.unsupported} title={call.unsupported ? "Not supported yet" : undefined} onClick={() => onChoose(call)}><Icon name="spark" />Draft tests</button>}
      </Bar>
      <div className="content">
        <section className="intro">
          <div className="stack"><h1>{name}</h1><span className="mono muted">{scan.root}</span></div>
          <button className="btn ghost" onClick={() => setChanging((c) => !c)}>{changing ? "Cancel" : "Change project"}</button>
        </section>
        {changing && box}

        <section className="panel stats">
          <div className="stat"><span className="k">AI calls</span><span className="v">{scan.calls.length}</span><span className="d">jobs a model does</span></div>
          <div className="stat"><span className="k">Providers</span><span className="v">{providers.size}</span><span className="d">{[...providers].join(", ") || "none"}</span></div>
          <div className="stat"><span className="k">Files read</span><span className="v">{scan.files_read}</span><span className="d">never run</span></div>
          <div className="stat"><span className="k">Not testable</span><span className="v" style={{ color: scan.possible.length ? "var(--warn)" : undefined }}>{scan.possible.length}</span>
            <span className="d">{scan.possible.length ? "found, listed below" : "every call traced"}</span></div>
        </section>

        {scan.calls.length === 0 ? (
          <section className="panel"><div className="pb stack">
            <h2>No AI calls found</h2>
            <p className="muted">Observatory recognises the OpenAI, Anthropic, Mistral and OpenRouter SDKs, and clients passed through wrappers, in Python
              and TypeScript. Plain HTTP calls in Python are listed but cannot be tested yet.</p></div></section>
        ) : (
          <div className="grid2">
            <section className="panel sticky">
              <div className="ph"><div className="stack"><h2>AI calls</h2><p>Each is a job a cheaper model might take over.</p></div></div>
              <div className="list" role="radiogroup" aria-label="AI calls">
                {scan.calls.map((c, i) => {
                  const w = c.workload.call;
                  return (
                    <button key={c.id} className={`li ${i === sel ? "on" : ""}`} role="radio" aria-checked={i === sel} onClick={() => setSel(i)}>
                      <span className="row between"><Provider name={w.provider.value} /><span className="mono faint">{c.snippet.path}:{c.snippet.focus}</span></span>
                      <span className="t">{c.id}</span>
                      <span className="row" style={{ gap: 6 }}>
                        <span className="badge outline mono" style={{ fontSize: 11.5 }}>{w.model.status === "unknown" ? "model set at runtime" : w.model.value}</span>
                        {/json/i.test(w.response_format.value) && <span className="badge">JSON</span>}
                        {c.unsupported && <span className="badge warn">Uses tools · not supported yet</span>}
                        {saved.includes(c.id) && <span className="badge good">Tests saved</span>}
                      </span>
                    </button>
                  );
                })}
              </div>
              {scan.possible.length > 0 && (
                <div className="pf" style={{ display: "block" }}>
                  <span className="small muted">Found, but not testable</span>
                  <ul className="plain small" style={{ marginTop: 6 }}>{scan.possible.map((p) => <li key={`${p.path}:${p.line}`}><span className="mono">{p.path}:{p.line}</span> · {p.why}</li>)}</ul>
                </div>
              )}
            </section>
            {call && <Detail call={call} />}
          </div>
        )}
      </div>
    </>
  );
}

const clip = (s: string, n = 140) => (s.length > n ? `${s.slice(0, n)}…` : s);

function Detail({ call }: { call: Call }) {
  const [tab, setTab] = useState<"flow" | "code">("flow");
  const w = call.workload, h = call.harness;
  const parse: Fact = h?.on_bad_output && h.on_bad_output.status !== "unknown" ? h.on_bad_output : w.call.validation;
  const flow: [string, Fact][] = [
    ["Input", h?.upstream ?? w.call.inputs], ["Prompt", w.call.prompt], ["Model", w.call.model],
    ["Parse & check", parse], ["Used by", w.call.downstream],
  ];
  const facts: [string, Fact | undefined][] = [
    ["Answer format", h?.schema ?? w.call.response_format], ["Retries", h?.retries ?? w.call.retries], ["Fallback", h?.fallback],
    ["Empty answers", h?.null_handling], ["Side effects", h?.side_effects ?? w.call.side_effects],
  ];
  const show = (f: Fact) => (f.status === "unknown" && f.note && /^(None|unknown)$/.test(f.value) ? f.note : clip(f.value));

  return (
    <section className="panel fade" key={call.id}>
      <div className="ph">
        <div className="stack"><h2>Harness</h2><p>What surrounds <span className="mono">{call.id}</span>, read from the code.</p></div>
        <div className="seg" role="group" aria-label="View">
          <button aria-pressed={tab === "flow"} onClick={() => setTab("flow")}>Flow</button>
          <button aria-pressed={tab === "code"} onClick={() => setTab("code")}>Code</button>
        </div>
      </div>
      {tab === "flow" ? (
        <div className="pb stack" style={{ gap: 20 }}>
          {call.unsupported && <div className="callout warn"><Icon name="warn" />
            <span><b>Not supported yet.</b> Observatory can't test this call fairly: {call.unsupported}.</span></div>}
          <div className="flow" role="list" aria-label="How the call flows through the app">
            {flow.map(([k, f]) => (
              <div key={k} role="listitem" className={`node ${f.status}`}>
                <span className="pin"><Sure status={f.status} /></span>
                <span className="k">{k}</span>
                <div className="body">
                  <span className="v">{show(f)}</span>
                  {f.note && f.status === "inferred" && <span className="small muted">{clip(f.note, 160)}</span>}
                  {f.cite[0] && <span className="mono faint" style={{ fontSize: 11.5 }}>{f.cite.join(", ")}</span>}
                </div>
              </div>
            ))}
          </div>
          <div className="row small muted" style={{ gap: 16 }}>
            <span className="row" style={{ gap: 6 }}><Sure status="observed" />Seen in code</span>
            <span className="row" style={{ gap: 6 }}><Sure status="inferred" />Inferred</span>
            <span className="row" style={{ gap: 6 }}><Sure status="unknown" />Unknown</span>
          </div>
          <dl className="dl" style={{ borderTop: "1px solid var(--line-2)" }}>
            {facts.filter(([, f]) => f).map(([k, f]) => (
              <div key={k} style={{ display: "contents" }}>
                <dt>{k}</dt>
                <dd className="row" style={{ gap: 8, flexWrap: "nowrap", alignItems: "baseline" }}><Sure status={f!.status} />
                  <span>{f!.value}{f!.cite[0] && <span className="mono faint"> · {f!.cite[0]}</span>}</span></dd>
              </div>
            ))}
          </dl>
          {h && h.unknowns.length > 0 && (
            <div className="callout plain"><Icon name="info" />
              <div><b>What the code cannot tell us</b><ul className="plain" style={{ marginTop: 4 }}>{h.unknowns.map((u) => <li key={u}>{u}</li>)}</ul></div></div>
          )}
        </div>
      ) : (
        <div className="pb">
          <div className="code" aria-label={`${call.snippet.path} around line ${call.snippet.focus}`}>
            {call.snippet.lines.map((l, i) => {
              const n = call.snippet.start + i;
              return <div key={n} className={n === call.snippet.focus ? "focus" : ""}><span className="n">{n}</span>{l}</div>;
            })}
          </div>
        </div>
      )}
    </section>
  );
}
