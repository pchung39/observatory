// The model the app uses now. Observatory has usually read it from the code, so the job here is to confirm it:
// what was found on the left, the request every test becomes on the right, and what it costs a month below.

import { Fragment, useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { day, past, type Call, type Draft, type Frontier, type Keys, type Lab } from "../api";
import { Band, Note } from "../Desk";
import ModelPicker, { means, money, useSlash } from "../ModelPicker";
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

/** One part of the request: what it is in plain words, beside the exact line it stands for. */
function Line({ name, control, say, more, tone, children }: { name: string; control?: ReactNode; say: ReactNode; more?: ReactNode; tone?: "warn"; children: ReactNode }) {
  return <section className={`ln ${tone ?? ""}`}><div><h4>{name}</h4>{control}<p>{say}</p>{more}</div><pre>{children}</pre></section>;
}

export default function CurrentModel({ call, draft, models, failed, onRetry, picked, onPick, hints, lab, keys, way, usual, onWay, native, onNative, perDay, onPerDay, onPrompt, art, error }: {
  call: Call; draft: Draft; models: Frontier[]; failed: boolean; onRetry: () => void; picked?: Frontier; onPick: (model: string) => void; hints: string[];
  lab: Lab | null; keys: Keys | null; way: Way; usual: Way; onWay: (w: Way) => void; native: string; onNative: (s: string) => void;
  perDay: number; onPerDay: (n: number) => void; onPrompt: () => void; art: ReactNode; error: string | null;
}) {
  const [changing, setChanging] = useState(false);
  const change = useRef<HTMLButtonElement>(null), wasOpen = useRef(false);
  useEffect(() => { if (wasOpen.current && !changing) change.current?.focus(); wasOpen.current = changing; }, [changing]);
  useSlash(useCallback(() => setChanging(true), []));

  const named = call.workload.call.model, step = !!draft.request.tools?.length;
  const found = !!picked && hints.some((h) => means(h, picked.model)), plainName = /^[\w./:-]+$/.test(named.value);
  const cite = named.cite[0], why = named.note ? named.note[0].toUpperCase() + named.note.slice(1) : null;
  const unless = named.note?.match(/ unless (\S+) is set$/)?.[1]; // the setting that can name another model, which reading the code can't show
  const direct = way === "direct" && !!lab, anthropic = direct && lab.id === "anthropic";
  const env = direct ? lab.key_env : OPENROUTER.key, unset = !!keys && !keys[env];
  const other: Way | null = !lab ? null : direct ? "openrouter" : "direct";
  const swap = lab && keys?.[direct ? OPENROUTER.key : lab.key_env] ? (direct ? OPENROUTER.name : lab.name) : null; // the way that has a key when this one doesn't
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
          <article className="letter">
            <header>
              <Logo name={picked.provider} size={52} />
              <div><h3>{picked.name}</h3><p>{found ? <>Found in your code{cite && <> at <code>{cite}</code></>}</> : <>You picked this. Your code names <code>{named.value}</code></>}</p></div>
              <dl>
                <div title="Price of a million tokens sent to it"><dt>In / 1M</dt><dd>{money(picked.input_per_mtok)}</dd></div>
                <div title="Price of a million tokens it writes"><dt>Out / 1M</dt><dd>{money(picked.output_per_mtok)}</dd></div>
                {!!picked.context && <div><dt>Context</dt><dd>{size(picked.context)}</dd></div>}
              </dl>
              <button ref={change} className="btn sm" onClick={() => setChanging(true)}>Change model<kbd>/</kbd></button>
            </header>
            {picked.ends && <p className="but"><Icon name="clock" size={15} /><span>OpenRouter {past(picked.ends) ? "was due to stop" : "stops"} offering this model on {day(picked.ends, "long")}. {lab ? `${lab.name}'s` : "The lab's"} own API may have stopped already.</span></p>}
            {found && why && <p className="but"><Icon name="info" size={15} /><span>{unless ? <>Your code uses {picked.name} unless <code>{unless}</code> is set. If you set it to another model, choose that one here.</> : `${why}.`}</span></p>}
            <Line name="Sent to" say={!lab ? `${picked.provider} has no API Observatory can call.`
                : !found ? (direct ? "Straight to the lab." : "One key for every model. Speed can differ from your app.")
                : way === usual ? "How your app seems to call it, so its speed should match."
                : `Your app seems to call ${direct ? OPENROUTER.name : `${lab.name} itself`}. Speed can differ.`}
              control={lab ? <div className="seg" role="group" aria-label="Where to send it">
                {([["direct", lab.name], ["openrouter", OPENROUTER.name]] as const).map(([w, name]) => <button key={w} aria-pressed={way === w} onClick={() => onWay(w)}>{name}</button>)}
              </div> : <b>{OPENROUTER.name}</b>}>
              <b>POST</b> {url.split(/(?<=\/)/).map((x, i) => <Fragment key={i}>{x}<wbr /></Fragment>)}</Line>
            <Line name="Your key" tone={unset ? "warn" : undefined} control={keys && (unset ? <b className="red">Not set</b> : <b className="ok"><Icon name="check" size={14} />Set</b>)}
              say={!unset ? "Read from your terminal. Never shown or saved." : swap ? `You have a key for ${swap}, so you can send it there.`
                : "Set it in the terminal that starts Observatory, then restart. These tests aren't saved yet, so a restart clears them."}
              more={unset && (swap ? <button className="btn sm" onClick={() => onWay(other!)}>Use {swap}</button> : <code>export {env}=…</code>)}>
              {anthropic ? "x-api-key: " : "Authorization: Bearer "}<span className="env">${env}</span></Line>
            <Line name="Model" say={direct ? `The name ${lab.name} knows it by. Click it to edit.` : "The name OpenRouter knows it by."}>
              {'{\n  "model": '}{direct ? <span className="str">"<input value={native} style={{ width: `${Math.max(4, native.length)}ch` }} aria-label={`Model name at ${lab.name}`} spellCheck={false} onChange={(e) => onNative(e.target.value)} />"</span> : <span className="str">"{picked.model}"</span>},</Line>
            <Line name="Settings" say={`${settings.length || draft.request.max_tokens ? "Copied from your code." : "Your code sets none."}${draft.request.max_tokens ? "" : ` It has no limit on length, so ${LIMIT.toLocaleString("en-US")} is used.`}`}>
              {settings.map(([k, v]) => <Fragment key={k}>{`  "${k}": `}<Setting v={v} />{",\n"}</Fragment>)}{`  "max_tokens": ${draft.request.max_tokens ?? LIMIT},`}</Line>
            {step && <Line name="Tools" say="From your code. Observatory never runs them.">{'  "tools": ['}<i>{draft.request.tools!.map((t) => t.function.name).join(", ")}</i>],</Line>}
            <Line name="Prompt" say={draft.request.copied ? "Copied from your code, filled in with each test." : "Filled in with each test."}>
              {'  "messages": ['}<button onClick={onPrompt}>your app's prompt</button>{"]\n}"}</Line>
          </article>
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
