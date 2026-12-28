import { useState } from "react";
import { api, type Call, type Fact, type Scan } from "../api";
import { Sky } from "../Sky";
import { Bar, DemoNote, Icon, Logo, LogoMark, Spinner, Sure } from "../ui";

type Props = { demo: boolean; scan: Scan | null; onScan: (s: Scan) => void; onChoose: (c: Call) => void; onSaved: (workload: string) => void };

const HOW = [
  ["Find", "Every AI call in your code, read without running it."],
  ["Test", "Ten tests for the call you choose. You approve them."],
  ["Pick", "Up to eight cheaper open models, big and small."],
  ["Run", "A quick tryout, then the best three take every test."],
  ["Decide", "What you can switch, and what should stay."],
];

/** The model a call names, or that it is chosen in code while the app runs. */
const modelName = (f: Fact) => (/^[\w./:-]+$/.test(f.value) && !/^(unknown|None)$/.test(f.value) ? f.value : "model chosen at runtime");

export default function Project({ demo, scan, onScan, onChoose, onSaved }: Props) {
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
        <button className="btn accent lg" disabled={!source.trim() || busy}>{busy ? <><Spinner />Reading</> : <>Find AI calls<Icon name="arrow" /></>}</button>
      </div>
      {error && <p className="problem" role="alert">{error}</p>}
    </form>
  );

  if (!scan) {
    return (
      <div className="landing night">
        <Sky />
        <header className="land-top"><span className="logo"><LogoMark size={22} /><span>Observatory</span></span>{demo && <DemoNote />}</header>
        <section className="land-hero">
          <h1 className="hero">Can an open model do your frontier model's job?</h1>
          <p className="lede">Observatory finds the AI calls in your app, tests cheaper open models on the exact job each one does,
            and shows you what you can switch.</p>
          {box}
          <p className="land-fine">Runs on your machine. You see everything before it is sent.</p>
        </section>
        <ol className="land-steps" aria-label="How it works">
          {HOW.map(([k, v]) => <li key={k}><h2>{k}</h2><p>{v}</p></li>)}
        </ol>
      </div>
    );
  }

  const call = scan.calls[sel];
  const name = scan.root.split("/").filter(Boolean).pop() ?? scan.root;
  const tools = scan.calls.filter((c) => c.unsupported).length;
  const ready = scan.calls.length - tools;
  const saved = scan.project?.workloads?.map((w) => w.id) ?? [];

  return (
    <>
      <Bar crumb={<><span>Project</span><Icon name="chev" size={12} />{call ? <b>{call.id}</b> : <b>{name}</b>}</>}>
        {call && !call.unsupported && saved.includes(call.id) && <button className="btn ghost" onClick={() => onSaved(call.id)}>Use saved tests</button>}
        {call && <button className="btn accent" disabled={!!call.unsupported} title={call.unsupported ? "Not supported yet" : undefined} onClick={() => onChoose(call)}><Icon name="spark" />Write tests</button>}
      </Bar>
      <div className="content">
        <section className="intro">
          <div className="stack"><h1>{scan.calls.length === 0 ? "No AI calls found" : `${scan.calls.length} AI call${scan.calls.length === 1 ? "" : "s"} in ${name}`}</h1>
            {scan.calls.length > 0 && <p className="lede">{ready} can be tested now.{tools > 0 && ` ${tools} can't be yet, because ${tools === 1 ? "its" : "their"} tools couldn't be read.`}
              {scan.possible.length > 0 && ` ${scan.possible.length} more ${scan.possible.length === 1 ? "is" : "are"} listed below with the reason ${scan.possible.length === 1 ? "it" : "they"} can't be tested.`}</p>}
            <span className="mono faint">{scan.root} · {scan.files_read} files read, none run</span></div>
          <button className="btn ghost" onClick={() => setChanging((c) => !c)}>{changing ? "Cancel" : "Change project"}</button>
        </section>
        {changing && box}

        {scan.calls.length === 0 ? (
          <section className="panel"><div className="pb stack">
            <p className="muted">Observatory recognises the OpenAI, Anthropic, Mistral and OpenRouter SDKs, and clients passed through wrappers, in Python
              and TypeScript. Plain HTTP calls in Python are listed but cannot be tested yet.</p></div></section>
        ) : (
          <div className="grid2">
            <section className="panel sticky">
              <div className="ph"><h2>Choose a call to test</h2></div>
              <div className="list" role="radiogroup" aria-label="AI calls">
                {scan.calls.map((c, i) => {
                  const w = c.workload.call;
                  return (
                    <button key={c.id} className={`li ${i === sel ? "on" : ""}`} role="radio" aria-checked={i === sel} onClick={() => setSel(i)}>
                      <span className="row between" style={{ flexWrap: "nowrap" }}><span className="t">{c.id}</span>
                        {c.unsupported ? <span className="small muted" style={{ whiteSpace: "nowrap" }}>Can't be tested</span> : saved.includes(c.id) ? <span className="small has-tests"><Icon name="check" size={13} />Tests saved</span> : c.request.tools ? <span className="small muted" style={{ whiteSpace: "nowrap" }}>Uses tools</span> : null}</span>
                      <span className="li-model"><Logo name={modelName(w.model) === w.model.value ? w.model.value : w.provider.value} size={16} /><span>{modelName(w.model)}</span></span>
                      <span className="mono faint">{c.snippet.path}:{c.snippet.focus}</span>
                    </button>
                  );
                })}
              </div>
              {scan.possible.length > 0 && (
                <div className="pf" style={{ display: "block" }}>
                  <h2>Can't be tested yet</h2>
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
  const w = call.workload, h = call.harness, tools = call.request.tools ?? [];
  const parse: Fact = h?.on_bad_output && h.on_bad_output.status !== "unknown" ? h.on_bad_output : w.call.validation;
  const flow: [string, Fact][] = [
    ["Input", h?.upstream ?? w.call.inputs], ["Prompt", w.call.prompt], ["Model", w.call.model],
    ["Answer check", parse], ["Used by", w.call.downstream],
  ];
  const facts: [string, Fact | undefined][] = [
    ["Answer format", h?.schema ?? w.call.response_format], ["Retries", h?.retries ?? w.call.retries], ["Fallback", h?.fallback],
    ["Empty answers", h?.null_handling], ["Side effects", h?.side_effects ?? w.call.side_effects],
  ];
  const show = (k: string, f: Fact) => k === "Model" && modelName(f) === f.value && f.status === "unknown" ? `${f.value}, unless changed at runtime` : (f.status === "unknown" && f.note && /^(None|unknown)$/.test(f.value) ? f.note : clip(f.value));

  return (
    <section className="panel fade" key={call.id}>
      <div className="ph">
        <div className="stack"><h2>How {call.id} works</h2><p>From input to use, read from your code.</p></div>
        <div className="seg" role="group" aria-label="View">
          <button aria-pressed={tab === "flow"} onClick={() => setTab("flow")}>Flow</button>
          <button aria-pressed={tab === "code"} onClick={() => setTab("code")}>Code</button>
        </div>
      </div>
      {tab === "flow" ? (
        <div className="pb stack" style={{ gap: 20 }}>
          {call.unsupported && <div className="callout warn"><Icon name="warn" />
            <span><b>Not supported yet.</b> Observatory can't test this call fairly: {call.unsupported}.</span></div>}
          {tools.length > 0 && <div className="callout info"><Icon name="info" />
            <span><b>Tests check the first step.</b> This call can use {tools.length === 1 ? "a tool" : `${tools.length} tools`}: {tools.map((t, i) => <span key={t.function.name}>{i > 0 && ", "}<span className="mono">{t.function.name}</span></span>)}. Observatory checks what the model asks for in its first reply. It never runs your tools.</span></div>}
          <div className="flow" role="list" aria-label="How the call flows through the app">
            {flow.map(([k, f]) => (
              <div key={k} role="listitem" className={`node ${f.status}`}>
                <span className="pin"><Sure status={f.status} /></span>
                <span className="k">{k}</span>
                <div className="body">
                  <span className="v">{show(k, f)}</span>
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
              <div><b>What the code doesn't show</b><ul className="plain" style={{ marginTop: 4 }}>{h.unknowns.map((u) => <li key={u}>{u}</li>)}</ul></div></div>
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
