import { Fragment, useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore, type ReactNode } from "react";
import { api, callText, q, type Call, type Draft, type DraftCase, type ExpectedCalls, type Frontier, type Keys, type Lab, type Preview, type SavedTests, type Scan, type Tool, type ToolInput } from "../api";
import { arrows, Band, Desk, Foot, Note, Switch } from "../Desk";
import { Engraving } from "../Engraving";
import { grouped } from "../groups";
import { means, plain } from "../ModelPicker";
import { Icon, Logo, Spinner } from "../ui";
import CurrentModel, { type Way } from "./CurrentModel";
import Writer, { NANO, saved } from "./Writer";

/** Whether the list and the chosen test take turns on the screen. */
const phone = window.matchMedia("(max-width: 820px)");
const onPhone = (f: () => void) => { phone.addEventListener("change", f); return () => phone.removeEventListener("change", f); };

/** What the middle shows: the prompt, the current model, or one test by its place in the draft. */
type At = "prompt" | "model" | number;
/** Tests that were left before they were saved, as they stood. */
export type Left = { draft: Draft; reopened: boolean; current: string; perDay: number; route: Way | null; native: string | null };
type Props = { root: string; call: Call; demo: boolean; /** Open on the current model. */ aim: boolean; left?: Left; onLeft: (x: Left | null) => void; onSaved: (project: Scan["project"]) => void; onKeep: () => void };

export default function Tests({ root, call, demo, aim, left, onLeft, onSaved, onKeep }: Props) {
  const id = call.id;
  const [preview, setPreview] = useState<Preview | null>(null);
  const [draft, setDraft] = useState<Draft | null>(left?.draft ?? null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [frontier, setFrontier] = useState<Frontier[]>([]);
  const [current, setCurrent] = useState(left?.current ?? "");
  const [perDay, setPerDay] = useState(left?.perDay ?? 1000);
  const [keys, setKeys] = useState<Keys | null>(null);
  const [route, setRoute] = useState<Way | null>(left?.route ?? null); // null until the user says otherwise;
  const [labs, setLabs] = useState<Lab[]>([]);
  const [nativeEdit, setNativeEdit] = useState<string | null>(left?.native ?? null);
  const [kept, setKept] = useState<SavedTests | null>(null); // the tests saved for this call, once looked up
  const [reopened, setReopened] = useState(left?.reopened ?? false); // the page shows those, not a new set
  const [touched, setTouched] = useState(!!left); // whether there is anything to save
  const [drafting, setDrafting] = useState(false);
  const [way, setWay] = useState<"ai" | "own">("ai");
  const [chosen, setChosen] = useState(saved.get); // who writes the tests, kept for next time
  const writers = useMemo(() => frontier.filter((m) => m.can_draft), [frontier]);
  // One picked earlier may have left the list since.
  const writer = writers.length && !writers.some((m) => m.model === chosen) ? NANO : chosen;
  const [blank, setBlank] = useState<Draft | null>(null);  // the untouched blank start, to know if anything was typed
  const [leaving, setLeaving] = useState(false);
  const [at, setAt] = useState<At>(aim ? "model" : 0);
  const [open, setOpen] = useState(aim); // on a phone the list and the chosen thing take turns
  const small = useSyncExternalStore(onPhone, () => phone.matches);
  const show = (x: At) => { setAt(x); setOpen(true); window.scrollTo(0, 0); };
  // A prompt that couldn't be read is the first thing to put right. Otherwise the tests are.
  const begin = (d: Draft) => { setDraft(d); setAt(d.request.copied ? 0 : "prompt"); setOpen(false); };
  const said = useMemo(() => call.workload.call.model.value.split(" or ").map((h) => h.trim()), [call]); // as the code spells them
  const hints = useMemo(() => said.map(plain), [said]);
  const [noList, setNoList] = useState(false);
  const list = useCallback(() => {
    setNoList(false);
    api<Frontier[]>("/api/frontier-models").then((all) => {
      setFrontier(all);
    }).catch(() => setNoList(true));
  }, []);
  useEffect(list, [list]);

  // Saved tests open as they were left. A new set starts from the model the code names.
  const reopen = useCallback((s: SavedTests) => {
    if (!s.draft) return;
    begin({ ...s.draft, cases: s.draft.cases.map((c) => ({ ...c, ok: true })) });
    setAt(s.prompt_changed ? "prompt" : 0);
    if (aim) { setAt("model"); setOpen(true); }
    setPerDay(s.calls_per_day ?? 1000); setRoute(!s.current || demo ? null : s.current.direct ? "direct" : "openrouter");
    setNativeEdit(s.current?.direct?.model ?? null); setCurrent(""); setReopened(true); setTouched(s.prompt_changed);
  }, [demo, aim]);
  const first = useRef(left);
  useEffect(() => {
    let on = true;
    api<SavedTests>(`/api/tests/saved?${q({ path: root, call: id })}`).then((s) => { if (on) { setKept(s); if (!first.current) reopen(s); } })
      .catch((e) => { if (on) { setKept({ draft: null, problem: null, prompt_changed: false, calls_per_day: null, current: null }); setError(e.message); } });
    return () => { on = false; };
  }, [root, id, reopen]);
  const wasModel = kept?.draft ? kept.current : null;
  useEffect(() => {
    if (!kept || current) return;
    const found = wasModel ? frontier.find((m) => m.model === wasModel.model) ?? frontier.find((m) => means(plain(wasModel.model), m.model)) ?? frontier.find((m) => m.name === wasModel.name)
      : hints.map((h) => frontier.find((m) => means(h, m.model))).find(Boolean);
    if (found) setCurrent(found.model);
  }, [kept, wasModel, frontier, hints, current]);
  useEffect(() => { if (draft && touched) onLeft({ draft, reopened, current, perDay, route, native: nativeEdit }); }, [draft, touched, current, perDay, route, nativeEdit]); // eslint-disable-line react-hooks/exhaustive-deps
  const edit = (d: Draft) => { setDraft(d); setTouched(true); };
  /** A change to what is sent or asked: it has to be saved. */
  const also = <T,>(set: (v: T) => void) => (v: T) => { set(v); setTouched(true); };

  useEffect(() => {
    api<Keys>("/api/keys").then(setKeys).catch(() => undefined);
    api<Lab[]>("/api/labs").then(setLabs).catch(() => undefined);
  }, []);
  useEffect(() => {
    let on = true;
    api<Preview>("/api/tests/preview", { path: root, call: id, drafter: writer }).then((p) => { if (on) setPreview(p); }).catch((e) => { if (on) setError(e.message); });
    return () => { on = false; };
  }, [root, id, call, writer]);

  // Going on to the next test keeps its row in view on the left.
  useEffect(() => { document.querySelector('.side-scroll [aria-current="true"]')?.scrollIntoView({ block: "nearest" }); }, [at]);

  const run = async () => {
    setBusy(true); setError(null);
    try { begin(await api<Draft>("/api/tests/draft", { path: root, call: id, drafter: writer })); setTouched(true); }
    catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  };

  const start = async () => {
    setBusy(true); setError(null);
    try { const d = await api<Draft>("/api/tests/blank", { path: root, call: id }); setBlank(d); begin(d); setTouched(true); }
    catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  };

  const restart = () => { setDraft(null); setBlank(null); setLeaving(false); setError(null); setOpen(false); setReopened(false); setTouched(false); onLeft(null); };

  const more = async (count: number) => {
    if (!draft) return;
    setDrafting(true); setError(null);
    try {
      const got = await api<Draft>("/api/tests/draft", { path: root, call: id, drafter: writer, count, avoid: draft.cases.map((c) => c.id) });
      const taken = new Set(draft.cases.map((c) => c.id));
      const fresh = got.cases.map((c) => { let n = c.id, i = 2; while (taken.has(n)) n = `${c.id}-${i++}`; taken.add(n); return { ...c, id: n }; });
      edit({ ...draft, cases: [...draft.cases, ...fresh] });
    } catch (e) { setError((e as Error).message); }
    finally { setDrafting(false); }
  };

  const picked = frontier.find((m) => m.model === current);
  const lab = picked ? labs.find((l) => picked.model.startsWith(l.id + "/")) ?? null : null;
  const keyEnv = lab?.key_env ?? "OPENROUTER_API_KEY";
  const guess = (() => {
    if (!picked || !lab) return "";
    const name = (said.find((x) => means(plain(x), picked.model)) ?? picked.model).split("/").pop()!.split(":")[0];
    return lab.id === "anthropic" ? name.replace(/(\d)\.(\d)/g, "$1-$2") : name;
  })();
  const native = (nativeEdit ?? guess).trim();
  // A name like "openai/gpt-4.1" is how OpenRouter spells it, so that is where the app sends it.
  const usual: Way = !lab || said.some((x) => x.includes("/") && !!picked && means(plain(x), picked.model)) ? "openrouter" : "direct";
  const direct = lab !== null && (route ?? usual) === "direct";

  const save = async () => {
    const cur = picked;
    if (!draft || !cur) return;
    setBusy(true); setError(null);
    try {
      const sources = [`${call.snippet.path}:${call.snippet.focus}`];
      const project = await api<Scan["project"]>("/api/tests/save", { path: root, workload: id, draft: { ...draft, cases: ready, sources }, calls_per_day: perDay,
        current: { model: cur.model, name: cur.name, input_per_mtok: cur.input_per_mtok, output_per_mtok: cur.output_per_mtok,
          direct: direct && lab ? { provider: lab.id, model: native } : null } });
      onLeft(null); onSaved(project);
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  };

  // Every test sends the same inputs, so one named in the message after a test was written is filled in empty.
  const names = draft ? [...new Set([...draft.inputs, ...(draft.request.copied ? [] : placeholders(draft.user))])] : [];
  const ready = draft ? draft.cases.map(({ ok: _, ...c }) => ({ ...c, input: Object.fromEntries(names.map((n) => [n, c.input[n] ?? ""])) })) : [];
  const undone = ready.map((c, i) => [c, unfinished(c, draft?.request.tools), i] as const).filter(([, why]) => why);
  const noKey = !!keys && !keys.OPENROUTER_API_KEY;
  const env = direct ? keyEnv : "OPENROUTER_API_KEY";
  /** What still stands in the way, and where to put it right. */
  const blocked: [string, At] | null = !draft ? null : !current ? ["Choose your current model", "model"]
    : direct && !native ? ["Enter the model name your app sends", "model"]
    : keys && !keys[env] ? [`${env} isn't set`, "model"]
    : !draft.user.trim() ? ["Write your app's message", "prompt"]
    : draft.cases.length === 0 ? ["Add a test", 0]
    : undone.length ? [undone.length === 1 ? `${undone[0][0].id} has ${undone[0][1]}` : `${undone.length} tests aren't finished`, undone[0][2]] : null;
  // When only the key is in the way and the other route has one, that is offered right here. It is the user's to choose:
  // it changes where the prompt goes.
  const other: Way = direct ? "openrouter" : "direct", otherName = direct ? "OpenRouter" : lab?.name;
  const swap = keys && !keys[env] && blocked?.[0].startsWith(env) && lab && keys[direct ? "OPENROUTER_API_KEY" : lab.key_env] ? otherName : undefined;
  const art = <Engraving kind={call.kind} id={id} wide />;
  const again = !!kept?.draft; // there are saved tests, even when a new set is on the page

  if (!draft && !kept) return <Desk phone="only" side={null} foot={<Foot say="Opening your tests">{null}</Foot>}><Band kicker={`Tests for ${id}`} title="Tests" art={art} /></Desk>;

  if (!draft) {
    const ai = way === "ai", shown = preview?.settings.model === writer; // what is sent is on the page before it can go
    const name = writers.find((m) => m.model === writer)?.name ?? (writer === NANO ? "Mistral 5 Nano" : writer);
    return (
      <Desk open={open} at={way} back="Both ways" onBack={() => setOpen(false)}
        side={<>
          <h2>Write your tests</h2>
          <ul role="radiogroup" aria-label="How to write your tests" onKeyDown={arrows}>
            {([["ai", "spark", "Draft with AI", "Recommended", `${name} writes 10 to check`], ["own", "pen", "Write your own", "", "Nothing is sent"]] as const).map(([w, icon, name, tag, text]) => (
              <li key={w}><button role="radio" aria-checked={way === w} tabIndex={way === w ? 0 : -1} disabled={busy} onClick={() => { setWay(w); setOpen(true); }}>
                <span className="art"><Icon name={icon} size={18} /></span><b>{name}</b>{tag && <i>{tag}</i>}<small className="say">{text}</small></button></li>
            ))}
          </ul>
        </>}
        foot={ai
          ? <Foot say={demo ? "Demo mode: nothing is sent" : "Nothing has been sent yet"} more={demo ? "The tests are made up." : "It leaves this machine only when you press the button."}>
              {again && <button className="btn" onClick={() => reopen(kept!)} disabled={busy}>Back to saved tests</button>}
              <button className="btn go" onClick={run} disabled={busy || noKey || !shown}>{busy ? <><Spinner />Drafting, this can take a few minutes</> : <>Send and draft tests<Icon name="arrow" size={17} /></>}</button></Foot>
          : <Foot say="Nothing is sent" more="Everything stays on this machine at this step.">
              {again && <button className="btn" onClick={() => reopen(kept!)} disabled={busy}>Back to saved tests</button>}
              <button className="btn go" onClick={start} disabled={busy}>{busy ? <><Spinner />Opening</> : <>Start with a blank test<Icon name="arrow" size={17} /></>}</button></Foot>}>
        <Band kicker={`Tests for ${id}`} title={ai ? "Draft with AI" : "Write your own"} art={art} />
        {error && <Note title="That didn't work." tone="bad">{error}</Note>}
        {kept?.problem && <Note title="Your saved tests can't be opened here." tone="warn">{kept.problem}. Runs still use them. Saving new tests here replaces them.</Note>}
        {ai && noKey && <Note title="Drafting needs a key." tone="warn">Run <code>export OPENROUTER_API_KEY=…</code> in the terminal that starts Observatory, then restart it.</Note>}
        {ai ? (
          <Writer models={writers} failed={noList} onRetry={list} name={name} value={writer} current={picked} preview={preview} demo={demo} busy={busy}
            onPick={(m) => { saved.set(m); setChosen(m); setError(null); }} />
        ) : <p className="lead">Start with a blank test and fill in examples you already know the answer to. About 10 is a good start.</p>}
        {ai ? preview && (
          <>
            <section className="facts"><h2>What will be sent</h2><dl>
              <div><dt>Code</dt><dd>{preview.files.map((f) => <code key={f}>{f}</code>)}</dd></div>
              <div><dt>Size</dt><dd>About {Math.ceil(preview.characters / 4).toLocaleString()} tokens</dd></div>
              <div><dt>Sent to</dt><dd>{demo ? <>Nowhere <span>in demo mode the tests are made up</span></> : <>OpenRouter <span>only to hosts it lists as not collecting your data</span></>}</dd></div>
            </dl></section>
            <details className="more"><summary><Icon name="chev" size={12} />Read exactly what is sent</summary>
              <div className="sent">{[["settings", JSON.stringify(preview.settings, null, 2)], ...preview.messages.map((m) => [m.role, m.content])].map(([k, v]) => <div key={k}><h3>{k}</h3><pre>{v}</pre></div>)}</div></details>
          </>
        ) : (
          <section className="facts"><h2>What you fill in</h2><dl>
            <div><dt>Input</dt><dd>A real example of what your app sends</dd></div>
            <div><dt>Right answer</dt><dd>{call.request.tools ? "The tool it must call, one it must not, or an answer without a tool" : "Text the answer must contain, or the JSON fields it must have"}</dd></div>
            <div><dt>Critical</dt><dd>On for mistakes you can't afford <span>a miss rules a model out, unless yours misses it too</span></dd></div>
          </dl></section>
        )}
      </Desk>
    );
  }

  const cases = draft.cases, critical = cases.filter((c) => c.critical).length, groups = grouped(cases), order = groups.flatMap((g) => g.tests.map((x) => x.i));
  const cur = typeof at === "number" ? cases[at] : undefined;
  const update = (i: number, c: DraftCase | null) => {
    // a change to a saved test is read once more before it counts
    edit({ ...draft, cases: c ? cases.map((x, j) => (j === i ? (reopened && !own ? { ...c, ok: false } : c) : x)) : cases.filter((_, j) => j !== i) });
    if (!c) { const next = order[order.indexOf(i) + 1] ?? order[order.indexOf(i) - 1] ?? 0; setAt(next > i ? next - 1 : next); setOpen(false); }
  };
  const add = () => {
    let n = cases.length + 1;
    while (cases.some((x) => x.id === `test-${n}`)) n++;
    const c: DraftCase = { ok: true, id: `test-${n}`, tags: [], why: "", critical: false,
      input: Object.fromEntries(draft.inputs.map((k) => [k, ""])), expect: draft.json_output || draft.request.tools ? {} : { contains: "" },
      ...(draft.request.tools ? { calls: { must: null, never: [], none: false } } : {}) };
    edit({ ...draft, cases: [...cases, c] }); show(cases.length);
  };
  // A drafted test is a suggestion until the user has read it. One they wrote themselves needs no second look.
  const checked = (c: DraftCase) => c.ok && !unfinished(c, draft.request.tools);
  const own = draft.origin === "own", done = own ? cases.length : cases.filter(checked).length, here = typeof at === "number" ? order.indexOf(at) : -1;
  const next = [...order.slice(here + 1), ...order.slice(0, here + 1)].find((i) => i !== at && !checked(cases[i]));
  const reading = !!cur && (open || !small); // on a phone the list hides the test
  const agree = () => { if (typeof at === "number") edit({ ...draft, cases: cases.map((c, i) => (i === at ? { ...c, ok: true } : c)) }); if (next !== undefined) show(next); };
  const row = (x: At) => ({ "aria-current": at === x || undefined, onClick: () => show(x) });
  const guessed = !draft.request.copied && !own && !reopened;
  const moved = reopened && !!kept?.prompt_changed;

  return (
    <Desk open={open} at={at} back="All tests" onBack={() => setOpen(false)}
      side={<>
        <h2>Every test sends</h2>
        <ul onKeyDown={arrows}>
          <li><button {...row("prompt")}><span className="art"><Icon name="rule" size={18} /></span><b>Your app's prompt</b>
            <small className={`say ${!moved && (draft.request.copied || (reopened && draft.user.trim())) ? "" : "red"}`}>{moved ? "Changed in your code" : draft.request.copied ? "Copied from your code" : reopened && draft.user.trim() ? "Saved with your tests" : guessed ? "A guess. Check it" : draft.user.trim() ? "Written by you" : "Paste it here"}</small></button></li>
          <li><button {...row("model")}><span className="art">{picked ? <Logo name={picked.provider} size={36} /> : <Icon name="target" size={18} />}</span><b>{picked?.name ?? "Your current model"}</b>
            <small className={`say ${picked ? "" : "red"}`}>{picked ? "Your model now, the one to beat" : "Choose it"}</small></button></li>
        </ul>
        <h2 className="again">Tests<span>{done < cases.length ? `${done} of ${cases.length} checked` : cases.length}</span></h2>
        <div className="side-scroll" onKeyDown={arrows}>
          {groups.map((g) => (
            <Fragment key={g.name}>
              {groups.length > 1 && <h3 title={g.about}>{g.name}<span>{g.tests.length}</span></h3>}
              <ul>{g.tests.map(({ t: c, i }) => {
                const todo = unfinished(c, draft.request.tools);
                return (
                  <li key={i}><button {...row(i)}><span className={`art no ${!own && checked(c) ? "yes" : ""}`}>{!own && checked(c) ? <Icon name="check" size={17} /> : order.indexOf(i) + 1}</span><b>{c.id}</b>{c.critical && <i className="red">Critical</i>}
                    <small className={todo ? "say red" : ""}>{todo ? `${todo[0].toUpperCase()}${todo.slice(1)} yet` : answerLine(c)}</small></button></li>
                );
              })}</ul>
            </Fragment>
          ))}
        </div>
        <div className="side-do">
          <button onClick={add}><Icon name="plus" size={14} />Write one</button>
          {draft.origin !== "own" && <button onClick={() => more(5)} disabled={drafting} title={`Written by ${writers.find((m) => m.model === writer)?.name ?? writer}`}>{drafting ? <><Spinner />Drafting 5</> : <><Icon name="spark" size={14} />Draft 5 more</>}</button>}
        </div>
      </>}
      foot={leaving
        ? again ? <Foot say="Start a new set of tests?" more={!reopened ? "This set is dropped. The saved tests stay until you save new ones." : touched ? "Your changes here are dropped. The saved tests stay until you save new ones." : "Your saved tests stay until you save new ones."}><button className="btn" onClick={() => setLeaving(false)}>Keep these</button><button className="btn red" onClick={restart}>Start over</button></Foot>
          : <Foot say="Discard these tests?" more="They aren't saved anywhere yet."><button className="btn" onClick={() => setLeaving(false)}>Keep them</button><button className="btn red" onClick={restart}>Discard them</button></Foot>
        : <Foot say={done < cases.length ? `${done} of ${cases.length} checked` : `${cases.length} test${cases.length === 1 ? "" : "s"}${blocked ? "" : " ready"}${critical ? `, ${critical} critical` : ""}`}
            more={blocked ? <><button className="todo" onClick={() => show(blocked[1])}>{blocked[0]}</button>{swap && <span>You have a key for {swap}. Speed there can differ from your app.</span>}</> : done < cases.length ? "A wrong test gives a wrong verdict, so read each one." : reopened ? (!touched ? "Saved. Every model gets all of them." : moved ? "Your prompt changed in your code. Save to test with the new one." : "Not saved yet. A run you already started keeps the tests it has.") : "Every model gets all of them. Fixed rules check the answers, never a model."}>
            <button className="link over" disabled={busy || drafting} onClick={() => (draft === blank ? restart() : setLeaving(true))}>Start over</button>
            {done < cases.length && <button className="btn" onClick={save} disabled={busy || !!blocked}>Approve all {cases.length}</button>}
            {reopened && !touched && !swap ? <button className="btn go" onClick={onKeep}>Go to models<Icon name="arrow" size={17} /></button>
              : done === cases.length && swap ? <button className="btn go" onClick={() => also(setRoute)(other)}>Use {swap} instead</button>
              : done === cases.length && blocked && at !== blocked[1] ? <button className="btn go" onClick={() => show(blocked[1])}>Fix what's missing<Icon name="arrow" size={17} /></button>
              : done === cases.length ? <button className="btn go" onClick={save} disabled={busy || !!blocked}>{reopened ? "Save changes" : `Approve ${cases.length === 1 ? "1 test" : `${cases.length} tests`}`}<Icon name="arrow" size={17} /></button>
              : reading && !checked(cur) ? <button className="btn go" onClick={agree} disabled={!!unfinished(cur, draft.request.tools)}>{next === undefined ? "Looks right" : "Looks right, next test"}<Icon name={next === undefined ? "check" : "arrow"} size={17} /></button>
              : <button className="btn go" onClick={() => show(cur && !checked(cur) ? at : next!)}>{done ? "Next test" : "Check the tests"}<Icon name="arrow" size={17} /></button>}</Foot>}>
      {at === "prompt" ? <PromptPane draft={draft} setDraft={edit} guess={guessed} moved={moved} art={art} error={error} />
        : at === "model" ? <CurrentModel call={call} draft={draft} models={frontier} failed={noList} onRetry={list} picked={picked} onPick={(m) => { also(setCurrent)(m); setNativeEdit(null); }} hints={hints} lab={lab} keys={keys}
              way={direct ? "direct" : "openrouter"} usual={usual} onWay={also(setRoute)} native={nativeEdit ?? guess} onNative={also(setNativeEdit)} perDay={perDay} onPerDay={also(setPerDay)}
              onPrompt={() => show("prompt")} art={art} error={error} />
        : cur && typeof at === "number" ? <TestPane key={`${at}:${cases.length}`} c={cur} inputs={draft.inputs} tools={draft.request.tools} json={draft.json_output}
              pos={`Test ${order.indexOf(at) + 1} of ${cases.length}`} group={groups.length > 1 ? groups.find((g) => g.tests.some((x) => x.i === at))?.name : undefined} art={art} error={error}
              drafted={!own} fresh={own || (!done && !reopened)} onChange={(c) => update(at, c)} />
          : <div className="empty"><h1>No tests yet</h1><p>Give each test an input and the right answer. Every model gets all of them.</p><button className="btn" onClick={add}><Icon name="plus" size={15} />Write one</button></div>}
    </Desk>
  );
}

// --- the request every test sends: read from the app's code, or marked as a reconstruction ------

const toolSetting = (k: string, v: unknown) => {
  if (k === "parallel_tool_calls") return v ? "several tools at once" : "one tool at a time";
  const name = (v as { function?: { name?: string } })?.function?.name;
  return name ? `must call ${name}` : v === "required" ? "must call a tool" : v === "none" ? "may not call tools" : "may call tools";
};

function PromptPane({ draft, setDraft, guess, moved, art, error }: { draft: Draft; setDraft: (d: Draft) => void; guess: boolean; moved: boolean; art: ReactNode; error: string | null }) {
  const r = draft.request, own = draft.origin === "own";
  const literal = (t: string) => t.replace(/\{\{/g, "{").replace(/\}\}/g, "}");
  const fill = (t: string) => t.split(/(\{\{|\}\}|\{\w+\})/g).map((p, i) => /^\{\w+\}$/.test(p) ? <mark key={i}>{p.slice(1, -1)}</mark> : literal(p));
  const settings = [...Object.entries(r.settings).map(([k, v]) => k === "response_format" ? `answer format: ${(v as { type?: string }).type ?? "set"}` : k === "tool_choice" || k === "parallel_tool_calls" ? toolSetting(k, v) : `${k} ${v}`),
    ...(r.max_tokens ? [`max ${r.max_tokens} tokens`] : [])];
  return (
    <>
      <Band kicker="Every model gets exactly this" title={!guess ? "Your app's prompt" : "Reconstructed prompt"} sub={r.copied ? r.files.join(", ") : undefined} art={art} />
      {error && <Note title="That didn't work." tone="bad">{error}</Note>}
      {moved && <Note title="Your prompt or its settings changed since you saved these tests." tone="warn">This is the new one. Check that your tests still fit it.</Note>}
      {guess && <Note title="This is a guess, not your app's prompt." tone="warn">Observatory couldn't read all of it from the code, so an AI model filled it in. Check it against your app, and correct it here.</Note>}
      {!r.copied && own && <Note title="Paste your prompt here." tone="warn">Observatory couldn't read all of it from your code.</Note>}
      {r.not_copied.length > 0 && <Note title="Not copied:" tone="warn">{r.not_copied.join("; ")}.</Note>}
      {(["system", "user"] as const).map((role) => (!r.copied || draft[role]) && (
        <section key={role} className="sec"><h2>{role === "system" ? "Instructions" : "Message"}</h2><div>
          {r.copied ? <pre className="said">{role === "system" && !r.fill_system ? draft.system : fill(draft[role])}</pre>
            : <textarea className="field code" rows={Math.min(18, Math.max(5, draft[role].split("\n").length + 1))} value={draft[role]} aria-label={role === "system" ? "Instructions" : "Message"}
                placeholder={role === "user" ? "The message your app sends. Put each input in {braces}, like {ticket}." : "Leave empty if your app sends none."}
                onChange={(e) => setDraft({ ...draft, [role]: e.target.value, ...(role === "user" ? { inputs: placeholders(e.target.value) } : {}) })} />}
          {r.copied && role === "user" && r.prefill && <p className="hint">The answer is started for the model with <code>{r.prefill}</code></p>}
        </div></section>
      ))}
      <section className="sec"><h2>Settings</h2><div><p>{settings.length ? settings.join(", ") : "None found, so each model uses its defaults"}</p></div></section>
      {!!r.tools?.length && <section className="sec"><h2>Tools</h2><div>
        <dl className="tools">{r.tools.map((t) => <div key={t.function.name}><dt><code>{t.function.name}</code></dt><dd>{t.function.description}</dd></div>)}</dl><p className="hint">Observatory never runs them.</p></div></section>}
      {draft.json_output && <section className="sec"><h2>Reading JSON</h2><div>
        <Switch on={r.parsing.code_fence} onChange={(v) => setDraft({ ...draft, request: { ...r, parsing: { ...r.parsing, code_fence: v } } })}>My app accepts JSON inside a <code>```</code> code block</Switch>
        <p className="hint">When this is off, such an answer counts as wrong format.</p></div></section>}
    </>
  );
}

// --- one test ------------------------------------------------------------------------------

/** The {names} in a message, which are the inputs each test fills in. Doubled braces are literal. */
const placeholders = (t: string) => [...new Set([...t.replace(/\{\{|\}\}/g, "").matchAll(/\{(\w+)\}/g)].map((m) => m[1]))];

/** What a test still needs before it can be approved, in the same words the server uses. */
function unfinished(c: DraftCase, tools?: Tool[] | null): string | null {
  const given = Object.values(c.input);
  if (given.length && !given.some((v) => v.trim())) return "no input";
  if (tools?.length && c.calls) {
    const { must, never, none } = c.calls;
    const named = [...(must?.name ? [must.name] : []), ...never];
    if (named.some((n) => !tools.some((t) => t.function.name === n))) return "a tool your app doesn't have";
    if (must?.name) {
      const takes = inputsOf(tools, must.name);
      const bad = Object.entries(must.arguments).find(([k, v]) => !(k in takes) || !fits(takes[k], v));
      return !bad ? null : bad[0] in takes ? `a wrong value for ${bad[0]}` : `a value for ${bad[0]}, which ${must.name} doesn't take`;
    }
    if (never.length) return null;
    if (!none) return "no right answer";
    if (!Object.keys(c.expect).length) return null;
  }
  const keys = Object.keys(c.expect);
  if (!keys.length || keys.some((k) => !k.trim()) || ("contains" in c.expect && !String(c.expect.contains ?? "").trim())) return "no right answer";
  return null;
}

function answerLine(c: DraftCase): string {
  if (c.calls?.must?.name) return callText(c.calls.must.name, c.calls.must.arguments) + (c.calls.never.length ? `, not ${c.calls.never.join(" or ")}` : "");
  if (c.calls?.never.length) return `doesn't call ${c.calls.never.join(" or ")}`;
  if (c.calls?.none && !Object.keys(c.expect).length) return "answers without a tool";
  if ("contains" in c.expect) return `${c.calls?.none ? "no tool, " : ""}contains “${String(c.expect.contains ?? "")}”`;
  const e = Object.entries(c.expect);
  return e.length ? e.map(([k, v]) => `${k} = ${typeof v === "string" ? v : JSON.stringify(v)}`).join(", ") : "no right answer yet";
}

/** Every exact value a right answer needs, to point it out in the input it should come from. */
const wanted = (c: DraftCase) => [...Object.values(c.expect), ...Object.values(c.calls?.must?.arguments ?? {})]
  .filter((v) => typeof v === "string" || typeof v === "number").map((v) => String(v).trim()).filter((v) => v.length > 1);

/** Text to read first and edit second: it grows with what is in it, and points out the `marks` found there. */
function Text({ value, onChange, label, placeholder, marks = [], line }: {
  value: string; onChange: (v: string) => void; label: string; placeholder?: string; marks?: string[]; line?: boolean;
}) {
  const find = marks.length ? new RegExp(`(?<![\\w-])(${marks.map((m) => m.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|")})(?![\\w-])`, "gi") : null;
  return (
    <span className="grow">
      <span aria-hidden="true">{find ? value.split(find).map((x, i) => (i % 2 ? <mark key={i}>{x}</mark> : x)) : value || placeholder}{"\u200b"}</span>
      <textarea rows={1} aria-label={label} placeholder={placeholder} value={value} onChange={(e) => onChange(line ? e.target.value.replace(/\n/g, " ") : e.target.value)} />
    </span>
  );
}

/** One decision: is this answer right for this input? What it is for comes first, what a miss costs comes last. */
function TestPane({ c, inputs, tools, json, pos, group, art, error, drafted, fresh, onChange }: {
  c: DraftCase; inputs: string[]; tools?: Tool[] | null; json: boolean; pos: string; group?: string; art: ReactNode; error: string | null;
  drafted: boolean; fresh: boolean; onChange: (c: DraftCase | null) => void;
}) {
  const keys = inputs.length ? inputs : Object.keys(c.input), marks = wanted(c), step = !!tools?.length;
  const stake = (critical: boolean, icon: string, name: string, text: string) => (
    <button role="radio" aria-checked={c.critical === critical} onClick={() => onChange({ ...c, critical })}><Icon name={icon} size={18} /><span><b>{name}</b><small>{text}</small></span><i /></button>);
  return (
    <>
      <Band kicker={group ?? "Test"} title={<input aria-label="Test name" value={c.id} spellCheck={false} onChange={(e) => onChange({ ...c, id: e.target.value.replace(/\s+/g, "-") })} />} sub={pos} art={art} />
      {error && <Note title="That didn't work." tone="bad">{error}</Note>}
      <header className="ask">
        <h2>{drafted ? `Is this the right ${step ? "first step" : "answer"}?` : `What is the right ${step ? "first step" : "answer"}?`}</h2>
        <Text line value={c.why ?? ""} label="Why this test matters" placeholder="Say why this test matters (optional)" onChange={(why) => onChange({ ...c, why })} />
        {fresh && <p><Icon name="pen" size={14} />{drafted ? "Read the input, then the answer. Click any text to change it." : "Fill in both sides with an example you already know the answer to."}</p>}
      </header>
      <div className={`pair ${step ? "even" : ""}`}>
        <section className="slip"><h3>Your app sends</h3>
          {keys.length === 0 && <p className="hint">Your message has no {"{inputs}"} yet, so every test would send the same thing.</p>}
          {keys.map((k) => (
            <div key={k} className={(c.input[k] ?? "").length > 400 ? "long" : ""}>{keys.length > 1 && <code>{k}</code>}
              <Text value={c.input[k] ?? ""} label={k} marks={marks} placeholder={`An example ${k.replace(/_/g, " ")}`} onChange={(v) => onChange({ ...c, input: { ...c.input, [k]: v } })} /></div>
          ))}
        </section>
        <span className="to" aria-hidden="true"><Icon name="arrow" size={18} /></span>
        <section className="slip key"><h3>{step ? "The model should" : "The model must answer"}</h3>
          {step ? <CallsEditor c={c} tools={tools!} json={json} onChange={onChange} />
            : <AnswerEditor expect={c.expect} onChange={(expect) => onChange({ ...c, expect })} />}
        </section>
      </div>
      <section className="stakes"><h2 id="stakes">If a model gets it wrong</h2>
        <div role="radiogroup" aria-labelledby="stakes">
          {stake(false, "rule", "It loses a point", "Counts like any other test")}
          {stake(true, "target", "It's ruled out", "Critical, unless your model gets it wrong too")}
        </div>
      </section>
      <footer className="tidy"><span>Tags</span><TagInput tags={c.tags} onChange={(tags) => onChange({ ...c, tags })} />
        <button className="link" onClick={() => onChange(null)} aria-label={`Delete ${c.id}`}><Icon name="trash" size={15} />Delete this test</button></footer>
    </>
  );
}

function TagInput({ tags, onChange }: { tags: string[]; onChange: (t: string[]) => void }) {
  const [v, setV] = useState("");
  const add = () => { const t = v.trim().replace(/,$/, ""); if (t && !tags.includes(t)) onChange([...tags, t]); setV(""); };
  return (
    <div className="tags">
      {tags.map((t) => <span key={t} className="tag">{t}<button aria-label={`Remove tag ${t}`} onClick={() => onChange(tags.filter((x) => x !== t))}><Icon name="x" size={11} /></button></span>)}
      <input aria-label="Add a tag" placeholder={tags.length ? "+ tag" : "+ add a tag"} value={v} onChange={(e) => setV(e.target.value)} onBlur={add}
        onKeyDown={(e) => { if (e.key === "Enter" || e.key === ",") { e.preventDefault(); add(); } else if (e.key === "Backspace" && !v && tags.length) onChange(tags.slice(0, -1)); }} />
    </div>
  );
}

const show = (v: unknown) => (typeof v === "string" ? v : JSON.stringify(v));
const read = (s: string): unknown => { try { const x = JSON.parse(s); return typeof x === "string" ? s : x; } catch { return s; } };

// --- the right answer for a call with tools: a tool it must call, ones it must not, or neither --

const inputsOf = (tools: Tool[], name: string) => tools.find((t) => t.function.name === name)?.function.parameters?.properties ?? {};
const kindOf = (x: ToolInput) => { const t = [x.type ?? "any"].flat().filter((k) => k !== "null"); return t.length === 1 ? t[0] : "any"; };
/** Whether a value typed here is one the tool takes. The server checks it in full. */
const fits = (x: ToolInput, v: unknown) => { const k = kindOf(x); return k === "number" ? typeof v === "number" : k === "integer" ? Number.isInteger(v) : k === "boolean" ? typeof v === "boolean" : true; };
const NO_CALLS: ExpectedCalls = { must: null, never: [], none: false };

function CallsEditor({ c, tools, json, onChange }: { c: DraftCase; tools: Tool[]; json: boolean; onChange: (c: DraftCase) => void }) {
  const calls = c.calls ?? NO_CALLS;
  const [mode, setMode] = useState<"must" | "never" | "none">(calls.none ? "none" : calls.never.length && !calls.must ? "never" : "must");
  const set = (next: Partial<ExpectedCalls>, expect = c.expect) => onChange({ ...c, expect, calls: { ...calls, ...next } });
  const pick = (m: typeof mode) => { if (m !== mode) { setMode(m); set({ must: null, never: m === "none" ? [] : calls.never, none: m === "none" }, {}); } };
  const name = calls.must?.name ?? "", args = calls.must?.arguments ?? {}, takes = Object.entries(inputsOf(tools, name));
  const others = tools.map((t) => t.function.name).filter((n) => mode === "never" || n !== name);
  return (
    <div>
      <div className="seg" role="group" aria-label="What the model should do">
        {([["must", "Call a tool"], ["never", "Avoid a tool"], ["none", "Just answer"]] as const).map(([m, label]) => <button key={m} aria-pressed={mode === m} onClick={() => pick(m)}>{label}</button>)}
      </div>
      {mode === "must" && (
        <>
          <select className="field code" aria-label="Tool it must call" value={name} onChange={(e) => set({ must: { name: e.target.value, arguments: {} }, never: calls.never.filter((n) => n !== e.target.value) })}>
            <option value="" disabled>Choose a tool</option>
            {name && !tools.some((t) => t.function.name === name) && <option value={name}>{name} (not one of your tools)</option>}
            {tools.map((t) => <option key={t.function.name} value={t.function.name}>{t.function.name}</option>)}
          </select>
          {takes.map(([k, x]) => (
            <ArgField key={`${name}.${k}`} name={k} input={x} value={args[k]}
              onChange={(v) => set({ must: { name, arguments: Object.fromEntries([...Object.entries(args).filter(([n]) => n !== k), ...(v === undefined ? [] : [[k, v]])]) } })} />
          ))}
          {Object.keys(args).filter((k) => !(k in inputsOf(tools, name))).map((k) => (
            <p key={k} className="hint"><code>{k}</code> isn't something this tool takes.
              <button className="link" onClick={() => set({ must: { name, arguments: Object.fromEntries(Object.entries(args).filter(([n]) => n !== k)) } })}>Remove</button></p>
          ))}
          {takes.length > 0 && <p className="hint">Fill in only the values that must be exact. Leave free text, like a reason, empty.</p>}
        </>
      )}
      {mode === "none" && (json ? <AnswerEditor expect={c.expect} onChange={(expect) => set({}, expect)} /> : (
        <input className="field" aria-label="Text the answer must contain" value={String(c.expect.contains ?? "")} placeholder="Text the answer must contain (optional)"
          onChange={(e) => set({}, e.target.value ? { contains: e.target.value } : {})} />
      ))}
      {mode !== "none" && others.length > 0 && (mode === "never" || name) && (
        <div className="tool-picks" role="group" aria-label="Tools it must not call">
          <span>{mode === "must" ? "And must not call" : "Any of these is a mistake"}</span>
          {others.map((n) => <button key={n} aria-pressed={calls.never.includes(n)} onClick={() => set({ never: calls.never.includes(n) ? calls.never.filter((x) => x !== n) : [...calls.never, n] })}>{calls.never.includes(n) && <Icon name="x" size={11} />}{n}</button>)}
        </div>
      )}
    </div>
  );
}

/** One value the tool takes. Empty means any value is fine. */
function ArgField({ name, input, value, onChange }: { name: string; input: ToolInput; value: unknown; onChange: (v: unknown) => void }) {
  const kind = kindOf(input);
  const [text, setText] = useState(value === undefined ? "" : show(value)); // what was typed, so "12." can become "12.5"
  const options = input.enum ?? (kind === "boolean" ? [true, false] : null);
  const type = (s: string) => {
    setText(s);
    const n = Number(s);
    onChange(!s.trim() ? undefined : kind === "string" ? s : kind === "number" || kind === "integer" ? (Number.isFinite(n) ? n : s) : read(s));
  };
  return (
    <label className="kv"><code title={input.description}>{name}</code>
      {options ? (
        <select className="field code" value={value === undefined ? "" : JSON.stringify(value)} onChange={(e) => onChange(e.target.value ? JSON.parse(e.target.value) : undefined)}>
          <option value="">Any value</option>{options.map((o) => <option key={JSON.stringify(o)} value={JSON.stringify(o)}>{show(o)}</option>)}
        </select>
      ) : <input className="field code" value={text} placeholder="Any value" inputMode={kind === "number" || kind === "integer" ? "decimal" : undefined} onChange={(e) => type(e.target.value)} />}
    </label>
  );
}

/** Keeps what was typed while it still means the same value, so "1.0" can become "1.05". */
function Value({ v, label, onChange }: { v: unknown; label: string; onChange: (v: unknown) => void }) {
  const [text, setText] = useState(show(v));
  const same = JSON.stringify(read(text)) === JSON.stringify(v);
  return <Text line value={same ? text : show(v)} label={label} placeholder="value" onChange={(s) => { setText(s); onChange(read(s)); }} />;
}

function AnswerEditor({ expect, onChange }: { expect: Record<string, unknown>; onChange: (e: Record<string, unknown>) => void }) {
  const mode = "contains" in expect ? "contains" : "fields";
  const rows = Object.entries(expect).length ? Object.entries(expect) : [["", ""] as [string, unknown]];
  const set = (i: number, k: string, v: unknown) => onChange(Object.fromEntries(rows.map((r, j) => (j === i ? [k, v] : r))));
  return (
    <div className="ans">
      {mode === "contains" ? (
        <div className="want"><p>Text that contains</p>
          <Text line value={String(expect.contains ?? "")} label="Text the answer must contain" placeholder="The words that make it right" onChange={(v) => onChange({ contains: v })} /></div>
      ) : (
        <>
          {rows.map(([k, v], i) => (
            <div key={i} className="want">
              <p><input aria-label="Field" value={k} size={Math.max(6, k.length)} placeholder="field" spellCheck={false} onChange={(e) => set(i, e.target.value, v)} />is
                {rows.length > 1 && <button className="link" aria-label={`Remove ${k || "this field"}`} onClick={() => onChange(Object.fromEntries(rows.filter((_, j) => j !== i)))}><Icon name="x" size={13} /></button>}</p>
              <Value v={v} label={`Value of ${k}`} onChange={(x) => set(i, k, x)} />
            </div>
          ))}
          <button className="link" onClick={() => onChange({ ...expect, "": "" })} disabled={rows.some(([k]) => !k)}><Icon name="plus" size={14} />Add a field</button>
        </>
      )}
      <div className="by" role="group" aria-label="How the answer is checked"><span>Check by</span>
        <button aria-pressed={mode === "fields"} onClick={() => mode !== "fields" && onChange({ "": expect.contains ?? "" })}>JSON fields</button>
        <button aria-pressed={mode === "contains"} onClick={() => mode !== "contains" && onChange({ contains: show(rows[0][1]) })}>Text it contains</button>
      </div>
    </div>
  );
}
