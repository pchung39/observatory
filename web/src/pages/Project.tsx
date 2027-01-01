import { useState } from "react";
import { type Call, type Fact, type Scan } from "../api";
import { arrows, Band, Desk, Foot, Note } from "../Desk";
import { Engraving } from "../Engraving";
import { Excerpt } from "../Excerpt";
import { Icon } from "../ui";

type Props = { scan: Scan; chosen: string | null; onChoose: (c: Call) => void; onSaved: (workload: string) => void };

const RETURNS = { data: "Returns data", text: "Writes text", tools: "Uses tools" };
const LINES = 9; // how much code shows before "Show more code"

/** The model a call names, or that it is chosen in code while the app runs. */
const modelName = (f: Fact) => (/^[\w./:-]+$/.test(f.value) && !/^(unknown|None)$/.test(f.value) ? f.value : "chosen while it runs");
const sentence = (s: string) => (/^[a-z]+[ :;,]/.test(s) ? s[0].toUpperCase() + s.slice(1) : s);
/** A fact as the scan says it, without the places it cites: those are shown apart. */
const said = (f: Fact) => sentence(f.cite.reduce((v, c) => v.replace(` (${c})`, ""), f.status === "unknown" && f.note && /^(None|unknown)$/.test(f.value) ? f.note : f.value));
const Cite = ({ at }: { at?: string | null }) => (at ? <code title={at}>{at.split("/").pop()}</code> : null);

/** Every AI call in the project, and what your app does around the one you pick. */
export default function Project({ scan, chosen, onChoose, onSaved }: Props) {
  const [sel, setSel] = useState(() => Math.max(0, scan.calls.findIndex((c) => c.id === chosen)));
  const [open, setOpen] = useState(false); // on a phone the list and the call take turns

  const call = scan.calls[sel];
  const saved = new Set(scan.project?.workloads?.map((w) => w.id));
  const pick = (i: number) => { setSel(i); setOpen(true); window.scrollTo(0, 0); };

  return (
    <Desk phone={call ? "turns" : "side"} open={open} at={sel} back="All calls" onBack={() => setOpen(false)}
      side={<>
        <h2>AI calls<span>{scan.calls.length}</span></h2>
        <div className="side-scroll">
          <ul role="radiogroup" aria-label="Choose a call to test" onKeyDown={arrows}>
            {scan.calls.map((c, i) => (
              <li key={c.id}><button role="radio" aria-checked={i === sel} tabIndex={i === sel ? 0 : -1} onClick={() => pick(i)}>
                <span className="art" title={RETURNS[c.kind]}><Engraving kind={c.kind} id={c.id} /></span>
                <b title={c.id}>{c.id}</b>
                {c.unsupported ? <i>Can't be tested</i> : saved.has(c.id) ? <i className="ok">Tests saved</i> : c.kind === "tools" ? <i>Tools</i> : null}
                <small>{modelName(c.workload.call.model)}</small>
              </button></li>))}
          </ul>
          {scan.possible.length > 0 && <details className="side-not" open={!call}>
            <summary><Icon name="chev" size={12} />{scan.possible.length}{call && " more"} can't be tested yet</summary>
            <ul>{scan.possible.map((p) => <li key={`${p.path}:${p.line}`}><code>{p.path}:{p.line}</code>{sentence(p.why).replace(/`/g, "")}</li>)}</ul>
          </details>}
        </div>
      </>}
      foot={
        <Foot say={call ? `${call.id}${call.unsupported ? " can't be tested yet" : saved.has(call.id) ? " has saved tests" : " has no tests yet"}` : "Nothing to test"}
          more={`${scan.files_read} ${scan.files_read === 1 ? "file" : "files"} read. Nothing was run or sent.`}>
          {call && (saved.has(call.id) && !call.unsupported
            ? <><button className="btn" onClick={() => onChoose(call)}>Write new tests</button><button className="btn go" onClick={() => onSaved(call.id)}>Use saved tests<Icon name="arrow" size={17} /></button></>
            : <button className="btn go" disabled={!!call.unsupported} onClick={() => onChoose(call)}>Write tests<Icon name="arrow" size={17} /></button>)}
        </Foot>}>
      {call ? <Detail key={call.id} call={call} /> : <div className="empty">
        <h1>No AI calls to test here</h1>
        <p>Observatory finds calls made with the OpenAI, Anthropic, Mistral and OpenRouter SDKs, in Python and TypeScript, also through your own wrappers. Plain HTTP calls in Python are listed, but can't be tested yet.</p></div>}
    </Desk>
  );
}

function Detail({ call }: { call: Call }) {
  const [all, setAll] = useState(false);
  const w = call.workload.call, h = call.harness, tools = call.request.tools?.length ?? 0, { path, start, focus, lines } = call.snippet;
  const from = Math.max(start, Math.min(focus - 2, start + lines.length - LINES));
  const more = ([["Answer format", h?.schema ?? w.response_format], ["Retries", h?.retries ?? w.retries], ["Fallback", h?.fallback], ["Empty answers", h?.null_handling],
    ["Side effects", h?.side_effects ?? w.side_effects], ["Model setting", w.model.note ? { ...w.model, value: w.model.note } : undefined]] as [string, Fact | undefined][])
    .filter((x): x is [string, Fact] => !!x[1]);

  return (
    <>
      <Band kicker={RETURNS[call.kind]} title={call.id} sub={`${path}:${focus}`} art={<Engraving kind={call.kind} id={call.id} wide />} />
      {call.unsupported && <Note title="This call can't be tested fairly yet.">{sentence(call.unsupported)}.</Note>}
      {call.workload.passes_on && <Note title="Several jobs may share this call."><code>{call.workload.entry}</code> only passes prompts along. {call.workload.maybe_used > 1 ? `${call.workload.maybe_used} places in your code may use it, but` : "Your code hands it around, so"} Observatory can't tell which jobs they are. Test one job at a time, with that job's own prompt.</Note>}
      {tools > 0 && <Note title="Tests check the first step.">This call can use {tools === 1 ? "a tool" : `${tools} tools`}. Observatory checks {tools === 1 ? "whether the model asks for it first. It never runs it" : "which one the model asks for first. It never runs them"}.</Note>}
      <Excerpt path={path} lines={lines} start={start} focus={focus} from={all ? start : from} count={all ? lines.length : LINES} />
      {lines.length > LINES && <button className={`lines ${all ? "less" : ""}`} aria-expanded={all} onClick={() => setAll(!all)}><Icon name="chev" size={12} />{all ? "Show less" : "Show more code"}</button>}
      <section className="flow">
        <h2>How your app uses it</h2>
        <ol>{call.steps.map((s) => (
          <li key={s.label} className={s.state} title={s.full ? sentence(s.full) : undefined}><b>{s.label}</b><p>{s.lead}<span>{s.rest}</span></p><Cite at={s.cite} /></li>))}</ol>
      </section>
      <details className="more">
        <summary><Icon name="chev" size={12} />More from the code</summary>
        <dl>
          {more.map(([k, f]) => <div key={k}><dt>{k}<Cite at={f.cite[0]} /></dt><dd>{said(f)}{f.status === "inferred" && <em> (likely)</em>}</dd></div>)}
          {h && h.unknowns.length > 0 && <div className="gaps"><dt>What the code doesn't show</dt>{h.unknowns.map((u) => <dd key={u}>{sentence(u)}.</dd>)}</div>}
        </dl>
      </details>
    </>
  );
}
