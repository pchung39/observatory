// The model the app uses now. Observatory has usually read it from the code, so the job here is to confirm it:
// what was found on the left, the request every test becomes on the right, and what it costs a month below.

import { Fragment, useEffect, useRef, useState, type ReactNode } from "react";
import type { Call, Draft, Frontier, Keys, Lab } from "../api";
import { Band, Note } from "../Desk";
import ModelPicker, { means, money } from "../ModelPicker";
import { Icon, Logo, Spinner } from "../ui";

export type Way = "direct" | "openrouter";
const OPENROUTER = { name: "OpenRouter", url: "https://openrouter.ai/api/v1/chat/completions", key: "OPENROUTER_API_KEY" };
const LIMIT = 4096, USUAL = 256; // the server's own limit on an answer, and its guess at a usual one, when the app sets none
const VOLUMES = [100, 1000, 10000, 100000];

/** What one call would cost, by the same rule the server uses before anything has run: four characters to a token. */
function guessed(draft: Draft, m: Frontier) {
  const filled = draft.cases.map((c) => draft.inputs.reduce((n, k) => n + (c.input[k] ?? "").length - k.length - 2, draft.user.length));
  const chars = draft.system.length + (filled.length ? filled.reduce((a, b) => a + b, 0) / filled.length : draft.user.length) + (draft.request.tools?.length ? JSON.stringify(draft.request.tools).length : 0);
  const tokens = Math.max(1, Math.round(chars / 4)), out = Math.min(Math.floor((draft.request.max_tokens ?? LIMIT) / 2), USUAL);
  return { tokens, out, usd: (tokens * m.input_per_mtok + out * m.output_per_mtok) / 1e6 };
}
const month = (usd: number) => (usd === 0 ? "$0" : usd < 0.01 ? "Under 1¢" : `$${usd.toLocaleString("en-US", usd < 100 ? { minimumFractionDigits: 2, maximumFractionDigits: 2 } : { maximumFractionDigits: 0 })}`);
const size = (n: number) => (n >= 1e6 ? `${+(n / 1e6).toFixed(1)}M` : `${Math.round(n / 1000)}K`);

/** A setting as it is sent. A long one, such as an answer format, is folded to its first part until asked for. */
function Setting({ v }: { v: unknown }) {
  const [open, setOpen] = useState(false), text = JSON.stringify(v);
  if (typeof v !== "object" || v === null || text.length <= 60) return <span className={typeof v === "string" ? "str" : ""}>{text}</span>;
  const [k, first] = Object.entries(v)[0], short = Array.isArray(v) ? `[${v.length} items]` : `{"${k}":${typeof first === "object" ? "…" : JSON.stringify(first)}, …}`;
  return <button aria-expanded={open} title={open ? "Fold it" : "Show all of it"} onClick={() => setOpen(!open)}>{open ? JSON.stringify(v, null, 2).replace(/\n/g, "\n  ") : short}</button>;
}

export default function CurrentModel({ call, draft, models, failed, onRetry, picked, onPick, hints, lab, keys, way, usual, onWay, native, onNative, perDay, onPerDay, onPrompt, art, error }: {
  call: Call; draft: Draft; models: Frontier[]; failed: boolean; onRetry: () => void; picked?: Frontier; onPick: (model: string) => void; hints: string[];
  lab: Lab | null; keys: Keys | null; way: Way; usual: Way; onWay: (w: Way) => void; native: string; onNative: (s: string) => void;
  perDay: number; onPerDay: (n: number) => void; onPrompt: () => void; art: ReactNode; error: string | null;
}) {
  const [changing, setChanging] = useState(false);
  const change = useRef<HTMLButtonElement>(null), wasOpen = useRef(false);
  useEffect(() => { if (wasOpen.current && !changing) change.current?.focus(); wasOpen.current = changing; }, [changing]);
  useEffect(() => { // "/" opens the search, as it does in most developer tools
    const key = (e: KeyboardEvent) => {
      if (e.key !== "/" || e.metaKey || e.ctrlKey || e.altKey || (e.target as HTMLElement).closest("input, textarea, select")) return;
      e.preventDefault(); setChanging(true);
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, []);

  const named = call.workload.call.model, step = !!draft.request.tools?.length;
  const found = !!picked && hints.some((h) => means(h, picked.model)), plainName = /^[\w./:-]+$/.test(named.value);
  const cite = named.cite[0], why = named.note ? named.note[0].toUpperCase() + named.note.slice(1) : null;
  const direct = way === "direct" && !!lab, anthropic = direct && lab.id === "anthropic";
  const env = direct ? lab.key_env : OPENROUTER.key, unset = !!keys && !keys[env];
  const other: Way | null = !lab ? null : direct ? "openrouter" : "direct", otherKey = direct ? OPENROUTER.key : lab?.key_env;
  const url = direct ? lab.base_url.replace(/\/$/, "") + (anthropic ? "/v1/messages" : "/chat/completions") : OPENROUTER.url;
  // Anthropic words these two differently, so they are left out rather than shown wrongly.
  const settings = Object.entries(draft.request.settings).filter(([k]) => !anthropic || (k !== "tool_choice" && k !== "parallel_tool_calls"));
  const cost = picked ? guessed(draft, picked) : null;

  return (
    <>
      <Band kicker="The one to beat" title={picked?.name ?? "Choose your current model"} sub={`Your code names ${named.value}`} art={art} />
      {error && <Note title="That didn't work." tone="bad">{error}</Note>}
      <header className="ask">
        <h2>{picked && !changing ? "Is this the model your app uses today?" : "Which model does your app use today?"}</h2>
        <p className="say">{picked && !changing ? "It takes every test too, so you see how the open models compare."
          : picked ? "Search by name or lab. Enter picks, Esc goes back." : `${plainName ? `${named.value} isn't in this list.` : "Your code chooses it as it runs, so Observatory can't tell."} Pick the one you use.`}</p>
      </header>
      {!picked || changing ? (
        <div className="find">{models.length ? <ModelPicker models={models} value={picked?.model ?? ""} hints={hints} start={picked?.provider ?? call.workload.call.provider.value} focus={changing}
            onChange={(m) => { onPick(m); setChanging(false); }} onClose={picked ? () => setChanging(false) : undefined} />
          : <p className="wait">{failed ? <>The list of models didn't load. <button className="link" onClick={onRetry}><Icon name="refresh" size={14} />Try again</button></> : <><Spinner />Getting the list of models</>}</p>}</div>
      ) : (
        <>
          <div className="pair even">
            <section className="slip now"><h3>{found ? "Found in your code" : "You picked"}</h3>
              <p className="who"><Logo name={picked.provider} size={46} /><span><b>{picked.name}</b><small>{picked.provider}</small></span></p>
              <dl>
                <dt>Input</dt><dd>{money(picked.input_per_mtok)} <small>per million tokens</small></dd>
                <dt>Output</dt><dd>{money(picked.output_per_mtok)} <small>per million tokens</small></dd>
                {!!picked.context && <><dt>Context</dt><dd>{size(picked.context)} <small>tokens</small></dd></>}
                {found ? cite && <><dt>Seen at</dt><dd><code>{cite}</code></dd></> : <><dt>Your code</dt><dd><code>{named.value}</code></dd></>}
              </dl>
              {found && why && <p className="but"><Icon name="info" size={15} /><span>{why}.{why.includes("nvironment variable") && " If yours is set to something else, change it here."}</span></p>}
              <button ref={change} className="btn sm" onClick={() => setChanging(true)}>Change model<kbd>/</kbd></button>
            </section>
            <span className="to" aria-hidden="true"><Icon name="arrow" size={18} /></span>
            <section className="slip wire">
              <header><h3>Each test is sent as</h3>
                {lab && <div className="seg" role="group" aria-label="Where to send it">
                  {([["direct", lab.name], ["openrouter", OPENROUTER.name]] as const).map(([w, name]) => <button key={w} aria-pressed={way === w} onClick={() => onWay(w)}>{name}</button>)}
                </div>}</header>
              <pre>
                <b>POST</b> {url.split(/(?<=\/)/).map((x, i) => <Fragment key={i}>{x}<wbr /></Fragment>)}{"\n"}
                {anthropic ? "x-api-key: " : "Authorization: Bearer "}<span className="env">${env}</span> <span className={unset ? "red" : "ok"}>{keys && (unset ? "not set" : "✓ set")}</span>{"\n\n"}
                {"{\n"}
                {'  "model": '}{direct ? <span className="str">"<input value={native} style={{ width: `${Math.max(4, native.length)}ch` }} aria-label={`Model name at ${lab.name}`} spellCheck={false} onChange={(e) => onNative(e.target.value)} />"</span> : <span className="str">"{picked.model}"</span>},{"\n"}
                {settings.map(([k, v]) => <span key={k}>{`  "${k}": `}<Setting v={v} />{",\n"}</span>)}
                {`  "max_tokens": ${draft.request.max_tokens ?? LIMIT},\n`}
                {step && <>{'  "tools": ['}<i>{draft.request.tools!.length} from your code</i>{"],\n"}</>}
                {'  "messages": ['}<button onClick={onPrompt}>your app's prompt</button>{"]\n}"}
              </pre>
              {unset ? (
                <div className="need"><p><b>{env} isn't set.</b> {other && keys?.[otherKey!] ? `You have a key for ${direct ? OPENROUTER.name : lab!.name}, so you can send it there.` : "Set it in the terminal that starts Observatory, then restart. These tests aren't saved yet, so a restart clears them."}</p>
                  {other && keys?.[otherKey!] ? <button className="btn sm" onClick={() => onWay(other)}>Use {direct ? OPENROUTER.name : lab!.name}</button> : <code>export {env}=…</code>}</div>
              ) : <p className="hint">{!lab ? `${picked.provider} has no API Observatory can call, so this goes through OpenRouter.`
                  : !found ? (direct ? `Straight to ${lab.name}.` : "One key for every model. Speed can differ from your app.")
                  : way === usual ? `This looks like how your app calls it, so its speed should match too.` : direct ? `Your code seems to use OpenRouter. Speed can differ from your app.` : `Your code seems to call ${lab.name} itself. Speed can differ from your app.`}</p>}
            </section>
          </div>
          <section className="volume">
            <div><h2><label htmlFor="per-day">{step ? "How many first steps a day?" : "How many calls a day?"}</label></h2>
              <div className="dial"><input id="per-day" className="field" type="number" min={1} value={perDay || ""} onChange={(e) => onPerDay(Math.max(0, Math.round(Number(e.target.value))))} />
                {VOLUMES.map((n) => <button key={n} aria-pressed={perDay === n} onClick={() => onPerDay(n)}>{n >= 1000 ? `${n / 1000}K` : n}</button>)}</div>
              <p className="hint">A rough number is fine. You can change it later.</p></div>
            <p className="bill" aria-live="polite"><b>{perDay > 0 ? month(cost!.usd * perDay * 30) : "…"}</b> <span>a month, roughly</span>
              <small>{(perDay * 30).toLocaleString("en-US")} calls, about {cost!.tokens.toLocaleString("en-US")} tokens in and {cost!.out} out. A guess until the run measures it.</small></p>
          </section>
        </>
      )}
    </>
  );
}
