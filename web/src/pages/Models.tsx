import { type ReactNode, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, FINALISTS, q, type Candidates, type Kind, type OpenModel, type Pick, type Priority, share, usd } from "../api";
import { arrows, Band, Desk, Foot, Note, Switch } from "../Desk";
import { Engraving, Tally } from "../Engraving";
import Method from "../Method";
import ModelPicker, { useSlash } from "../ModelPicker";
import { Icon, Logo, maker, Spinner } from "../ui";

type Note = { tone: "good" | "warn" | "info"; label: string; tip: string };

/** The catalog's notes, said for someone who does not run models for a living. */
function plain(p: Pick): Note[] {
  const notes: Note[] = [];
  let restricted = false;
  for (const r of p.risks) {
    if (r.startsWith("one host only")) notes.push({ tone: "warn", label: "Only one provider", tip: "if it has an outage, there is no backup" });
    else if (r.startsWith("served at")) notes.push({ tone: "info", label: "Lightly compressed", tip: "a smaller copy to cut cost, usually close in quality" });
    else if (r.startsWith("license ") && !r.includes("not yet reviewed")) {
      restricted = true;
      notes.push({ tone: "warn", label: "License has conditions", tip: r.split(": ").slice(1).join(": ") || "check the terms before shipping" });
    } else if (r === "weights are gated") notes.push({ tone: "info", label: "Download needs sign-up", tip: "only matters if you host it yourself" });
    else if (r === "no independent quality score") notes.push({ tone: "info", label: "No public benchmark yet", tip: "your tests will be the evidence" });
  }
  const lic = p.risks.map((r) => r.match(/^license rule for (\S+)/)?.[1]).find(Boolean);
  if (lic && !restricted && /^(mit|apache-2\.0|bsd)/i.test(lic)) notes.unshift({ tone: "good", label: `Open license (${lic.replace(/^mit$/i, "MIT").replace(/^apache/i, "Apache").replace(/^bsd/i, "BSD")})`, tip: "few strings attached" });
  if (p.context && p.context >= 100_000) notes.unshift({ tone: "good", label: "Handles long inputs", tip: `about ${Math.round((p.context * 0.75) / 1000).toLocaleString()}k words at once` });
  return notes;
}

const AA = <a href="https://artificialanalysis.ai" target="_blank" rel="noreferrer">Artificial Analysis</a>;

/** What can matter most, and how the first group of models is then chosen. */
const PRIORITIES: { id: Priority; icon: string; label: string; use: string; title: string; text: ReactNode }[] = [
  { id: "cost", icon: "coin", label: "Lower cost", use: "For calls you make a lot",
    title: "Lowest cost", text: "The cheapest recent models of each size, so they aren't all tiny." },
  { id: "first_word", icon: "bolt", label: "Faster first word", use: "For chat and live screens",
    title: "Fastest first word", text: "The shortest wait for the first word (TTFT) among recent models of each size, each on its fastest host. Speeds are OpenRouter's, from when this list was loaded. Your tests measure the real ones." },
  { id: "full_answer", icon: "clock", label: "Faster full answer", use: "For agents and JSON",
    title: "Fastest full answer", text: "The first wait plus the writing time for your usual answer, among recent models of each size, each on its fastest host. Speeds are OpenRouter's, from when this list was loaded. Your tests measure the real ones." },
  { id: "quality", icon: "target", label: "Better answers", use: "For hard or risky calls",
    title: "Top public scores", text: <>The highest scores on the Intelligence Index, a general test of skills like reasoning and coding. Benchmarking by {AA}, an independent company.</> },
];

/** The ways to get a place, in the order they are given out. */
const ways = (priority: Priority): { way: Pick["way"]; title: string; text: ReactNode }[] => [
  { way: "added", title: "Added by you", text: "They take the same tests as the rest, and the same rules decide." },
  { way: "yours", title: "Did well on your tests", text: "They kept up with your model the last time they took these tests." },
  { way: "priority", ...PRIORITIES.find((x) => x.id === priority)! },
  { way: "size", title: "A mix of sizes", text: "Small to very large, so you learn how small you can go. For each size, we favor recent models that many hosts run. 8B means 8 billion parameters, the usual measure of size." },
];

/** One row: a model, and every size of it that isn't a row of its own, smallest first. */
type Row = { p: Pick; sizes: Pick[] };
function rowsOf(picks: Pick[]): Row[] {
  const ours = new Set(picks.filter((p) => p.way !== "added").map((p) => p.model)), seen = new Set<string>(), rows: Row[] = [];
  for (const p of [...picks.filter((p) => p.way !== "added"), ...picks.filter((p) => p.way === "added")]) {
    if (seen.has(p.model)) continue; // a size the user turned on, already under its model
    const sizes = [p, ...(p.sizes ?? []).filter((x) => !ours.has(x.model) && !seen.has(x.model))].sort((a, b) => (a.size_b ?? 0) - (b.size_b ?? 0));
    sizes.forEach((x) => seen.add(x.model));
    rows.push({ p, sizes });
  }
  return rows;
}

const WORDS = ["None", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten"];
const word = (n: number) => WORDS[n] ?? String(n);

/** The models added to a call, kept in this browser. Without storage they last until the page is closed. */
const kept = (root: string, workload: string) => {
  const key = `observatory.added:${root}:${workload}`;
  return {
    get: (): string[] => { try { const v = JSON.parse(localStorage.getItem(key) ?? "[]"); return Array.isArray(v) ? v : []; } catch { return []; } },
    set: (models: string[]) => { try { if (models.length) localStorage.setItem(key, JSON.stringify(models)); else localStorage.removeItem(key); } catch { /* private window */ } },
  };
};

export default function Models({ kind, root, workload, onUsed, onOpen }: { kind: Kind; root: string; workload: string; onUsed: () => void; onOpen: (run: string) => void }) {
  const [method, setMethod] = useState(false);
  const [data, setData] = useState<Candidates | null>(null);
  const [on, setOn] = useState<Record<string, boolean>>({});
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(true);

  const [earlier, setEarlier] = useState<{ run_id: string | null; waiting: boolean } | null>(null);
  useEffect(() => { api<{ run_id: string | null; waiting: boolean }>(`/api/run?${q({ path: root, workload })}`).then(setEarlier).catch(() => undefined); }, [root, workload]);

  const asked = useRef(0); // only the latest answer counts, however fast someone clicks
  const [want, setWant] = useState<Priority | null>(null); // null: the one saved with the call

  const [typed, setTyped] = useState<number | null>(null); // calls a day, from the first key until the new prices are in

  const added = useRef<string[]>([]);

  const load = (refresh = false, priority = want, keep = false) => {
    const n = ++asked.current;
    setBusy(true); setError(null); setWant(priority);
    api<Candidates>(`/api/models?${q({ path: root, workload, refresh, ...(priority ? { priority } : {}) })}${added.current.map((m) => `&also=${encodeURIComponent(m)}`).join("")}`)
      .then((d) => { if (n === asked.current) { setData(d); setTyped(null); setOn((was) => Object.fromEntries([...added.current.map((m) => [m, true]), ...d.picks.map((p) => [p.model, keep ? was[p.model] ?? true : true])])); } })
      .catch((e) => { if (n === asked.current) setError(e.message); }).finally(() => { if (n === asked.current) setBusy(false); });
  };
  useEffect(() => { added.current = kept(root, workload).get(); setAdding(false); load(false, null); }, [root, workload]); // eslint-disable-line react-hooks/exhaustive-deps

  const [adding, setAdding] = useState(false);
  const [all, setAll] = useState<OpenModel[] | null>(null);
  const value = want ?? data?.priority;
  useEffect(() => { // prices depend on the host, and that on what matters most
    if (!adding || !value) return;
    let here = true;
    api<OpenModel[]>(`/api/models/all?${q({ path: root, workload, priority: value })}`).then((m) => here && setAll(m))
      .catch((e) => { if (here) { setError(e.message); setAdding(false); } });
    return () => { here = false; };
  }, [adding, root, workload, value, data?.calls_per_day]);
  const ready = !!data;
  useSlash(useCallback(() => { if (ready) setAdding(true); }, [ready]));
  const keepAdded = (models: string[]) => { added.current = models; kept(root, workload).set(models); };
  /** Turn sizes of one model on or off. The ones we didn't pick are kept as added, so they are still there next time. */
  const turn = (row: Row, models: string[], v: boolean) => {
    setOn((was) => ({ ...was, ...Object.fromEntries(models.map((m) => [m, v])) }));
    const extra = models.filter((m) => m !== row.p.model);
    if (extra.length) keepAdded(v ? [...new Set([...added.current, ...extra])] : added.current.filter((m) => !extra.includes(m)));
  };
  const change = (models: string[]) => { keepAdded(models); load(false, want, true); };
  const add = (models: string[]) => { setOn((was) => ({ ...was, ...Object.fromEntries(models.map((m) => [m, true])) })); change([...new Set([...added.current, ...models])]); };

  const rows = useMemo(() => rowsOf(data?.picks ?? []), [data]);
  const taking = rows.flatMap((r) => r.sizes).filter((p) => on[p.model]);

  const use = async () => {
    if (!data) return;
    setBusy(true);
    try { await api("/api/models/use", { path: root, deployments: taking.map((p) => p.deployment), workload, priority: data.priority }); onUsed(); }
    catch (e) { setError((e as Error).message); setBusy(false); }
  };

  const chosen = taking.length;
  const now = data?.current.monthly_cost ?? null;
  const times = typed && data?.calls_per_day ? typed / data.calls_per_day : 1; // so prices follow while typing
  const perDay = async (n: number) => {
    try { await api("/api/models/traffic", { path: root, workload, calls_per_day: n }); load(false, want, true); }
    catch (e) { setTyped(null); setError((e as Error).message); }
  };
  const tryout = !!data && data.tryout.length > 0 && chosen > FINALISTS;
  const c = data?.considered;

  return (
    <Desk phone="side"
      side={<>
        <h2 id="prio">What matters most?</h2>
        <ul role="radiogroup" aria-labelledby="prio" onKeyDown={arrows}>
          {PRIORITIES.map((x) => (
            <li key={x.id}><button role="radio" aria-checked={x.id === value} tabIndex={x.id === value ? 0 : -1} onClick={() => x.id !== value && load(false, x.id)}
              disabled={!!data?.speeds && (x.id === "first_word" || x.id === "full_answer")}>
              <span className="art"><Icon name={x.icon} size={18} /></span><b>{x.label}</b><small className="say">{x.use}</small></button></li>
          ))}
        </ul>
        <p className="side-say">Right answers still come first.{data?.speeds && ` ${data.speeds}`}</p>
        {c && (
          <div className="narrow">
            <h2 className="again">How the list was narrowed</h2>
            <dl>
              <div><dt>Open models checked</dt><dd>{c.models}</dd></div>
              <div><dt>Fit this job</dt><dd>{c.fit}</dd></div>
              <div className="on"><dt>{tryout ? "Try out" : "To test"}</dt><dd>{chosen}</dd></div>
              {tryout && <div><dt>In the final</dt><dd>{FINALISTS}</dd></div>}
            </dl>
            <button className="link" onClick={() => setMethod(true)}>How picking and grading work<Icon name="arrow" size={14} /></button>
          </div>
        )}
      </>}
      foot={
        <Foot say={data ? `${chosen} open model${chosen === 1 ? "" : "s"} and yours` : "Open models"} more={chosen ? "Prices and speeds decide who gets to try. Your tests decide the rest." : data ? "Turn on at least one to go on." : undefined}>
          {data && <button className="btn" disabled={busy} onClick={() => load(true)}>Refresh the list</button>}
          <button className="btn go" disabled={busy || chosen === 0} onClick={use}>Test {chosen === 1 ? "1 model" : `${chosen} models`}<Icon name="arrow" size={17} /></button>
        </Foot>}>
      <Method open={method} onClose={() => setMethod(false)} considered={c} />
      <Band kicker={`Open models for ${workload}`} title={!data ? "Checking today's models" : `${chosen === 1 ? "1 model" : `${chosen} models`} to try`} sub={c && `${c.fit} of ${c.models} fit this job`}
        tally={!!c} art={c ? <Tally parts={[[c.models - c.fit, "out"], [Math.max(0, c.fit - chosen), "in"], [chosen, "now"]]} /> : <Engraving kind={kind} id={workload} wide />} />
      {error && <Note title="That didn't work." tone="bad">{error}</Note>}
      {earlier?.run_id && (
        <div className="note act"><p><b>{earlier.waiting ? "Your last tryout is done." : "A run for this call is still going."}</b> {earlier.waiting && "Choose who goes on to the final, or pick models here to start again."}</p>
          <button className="btn sm" onClick={() => onOpen(earlier.run_id!)}>{earlier.waiting ? "Choose the finalists" : "Open it"}<Icon name="arrow" size={14} /></button></div>
      )}
      {data?.history && <Note title="Your last results aren't used here,">because {data.history}.</Note>}
      {busy && !data && <p className="lead looking"><Spinner />Looking up prices, speeds and hosts</p>}
      {data && (
        <div className={busy ? "busy" : ""} aria-busy={busy}>
          <PriceLine key={`${root}:${workload}`} perDay={data.calls_per_day} onType={setTyped} onSave={perDay} />
          <div className="lead with"><p>{!chosen ? "Small and large ones, all cheaper than your model today."
            : tryout ? <>{word(chosen)} take a quick tryout on your {data.tryout.length} most telling tests. <b>Then you choose who goes on to the rest.</b></>
              : chosen === 1 ? "It takes every test, next to your model." : `All ${word(chosen).toLowerCase()} take every test, next to your model.`}</p>
            {!adding && <button className="btn sm" onClick={() => setAdding(true)}><Icon name="plus" size={14} />Add a model<kbd>/</kbd></button>}</div>
          {adding && <section className="find" aria-label="Add a model">
            {all ? <AddModel all={all} has={[...new Set([...rows.map((r) => r.p.model), ...taking.map((p) => p.model)])]} onAdd={add} onClose={() => setAdding(false)} /> : <p className="wait"><Spinner />Getting every open model</p>}</section>}
          {data.left_out.map((x) => <Note key={x.model} title={`${x.name} can't take these tests:`}>{x.why}. <button className="link" onClick={() => change(added.current.filter((m) => m !== x.model))}>Remove it</button></Note>)}
          {ways(data.priority).map(({ way, title, text }) => {
            const here = rows.filter((r) => r.p.way === way)
              .sort(({ p: a }, { p: b }) => way === "priority" && data.priority === "quality" ? (b.score ?? 0) - (a.score ?? 0) : way === "size" ? (a.size_b ?? Infinity) - (b.size_b ?? Infinity) : 0);
            return here.length > 0 && (
              <section key={way} className="way">
                <h2>{title}</h2><p>{text}</p>
                <ul>{here.map((r) => <ModelRow key={r.p.model} row={r} fast={data.priority !== "cost"} now={now} times={times} on={on} onTurn={(models, v) => turn(r, models, v)}
                  onRemove={way === "added" ? () => change(added.current.filter((m) => !r.sizes.some((x) => x.model === m))) : undefined} />)}</ul>
              </section>
            );
          })}
          {data.priority !== "quality" && data.picks.some((p) => p.score != null) && <p className="fine">Scores are from the Intelligence Index, a general test of skills like reasoning and coding. Benchmarking by {AA}.</p>}
          {data.shortfall.length > 0 && <p className="fine">{data.shortfall.join(" ")}</p>}
          {c && c.out.length + c.tested.length > 0 && (
            <details className="more"><summary><Icon name="chev" size={12} />Why the others are out</summary>
              <dl>
                {c.tested.map((t) => <div key={t.name}><dt>Your own tests</dt><dd>{t.name} {t.why}</dd></div>)}
                {c.out.map((g) => <div key={g.rule}><dt>{g.label[0].toUpperCase() + g.label.slice(1)}<code>{g.count}</code></dt><dd>{g.examples.join(", ")}{g.count > g.examples.length && ` and ${g.count - g.examples.length} more`}</dd></div>)}
                {c.runners_up.length > 0 && <div><dt>Also fit, not picked</dt><dd>{c.runners_up.join(", ")}</dd></div>}
              </dl>
            </details>
          )}
        </div>
      )}
    </Desk>
  );
}

/** Every open model, to add any of them by name. */
function AddModel({ all, has, onAdd, onClose }: { all: OpenModel[]; has: string[]; onAdd: (models: string[]) => void; onClose: () => void }) {
  const list = useMemo(() => all.map((m) => ({ model: m.model, name: m.name, provider: maker(m.model), input_per_mtok: m.input_per_mtok ?? 0, output_per_mtok: m.output_per_mtok ?? 0, context: null, can_draft: false, ends: null }))
    .sort((a, b) => a.provider.localeCompare(b.provider) || a.name.localeCompare(b.name, undefined, { numeric: true })), [all]);
  const by = useMemo(() => new Map(all.map((m) => [m.model, m])), [all]);
  const monthly = all.some((m) => m.monthly_cost != null);
  return <ModelPicker models={list} value="" focus onChange={(m) => onAdd([m])} onClose={onClose}
    cost={{ head: monthly ? "A month" : "Per M tokens out", foot: "Add as many as you like. They can cost more than your model today.", of: (m) => { const x = by.get(m.model)!; return x.monthly_cost != null ? usd(x.monthly_cost) : `$${m.output_per_mtok.toFixed(2)}`; } }}
    add={{ has: new Set(has), onSizes: onAdd, not: new Map(all.flatMap((m) => m.why ? [[m.model, m.why] as [string, string]] : [])), sizes: new Map(all.map((m) => [m.model, m.sizes])) }} />;
}

/** What every price on the page means, said once and kept in view, so the prices themselves can stay short. */
function PriceLine({ perDay, onType, onSave }: { perDay: number | null; onType: (n: number | null) => void; onSave: (n: number) => void }) {
  const [text, setText] = useState<string | null>(null); // null until it is being changed
  const n = Number(text), fine = Number.isInteger(n) && n >= 1;
  const change = useRef<HTMLButtonElement>(null), was = useRef(false);
  useEffect(() => { if (was.current && text === null) change.current?.focus(); was.current = text !== null; }, [text]);
  const stop = () => { setText(null); onType(null); };
  const save = () => { if (!fine) return; if (n === perDay) return stop(); setText(null); onSave(n); };
  if (text === null) return (
    <p className="per">{perDay ? <><b>Prices are per month</b> at {perDay.toLocaleString("en-US")} {perDay === 1 ? "call" : "calls"} a day</> : <b>Prices are per million tokens the model writes</b>}
      <button ref={change} onClick={() => setText(String(perDay ?? ""))}>{perDay ? "Change" : "Show a month instead"}</button></p>
  );
  return (
    <form className="per" onSubmit={(e) => { e.preventDefault(); save(); }} onKeyDown={(e) => e.key === "Escape" && stop()}>
      <b>Prices are per month</b> at <input className="field" type="number" min={1} step={1} autoFocus onFocus={(e) => e.target.select()} aria-label="Calls a day" value={text}
        onChange={(e) => { const x = Number(e.target.value); setText(e.target.value); onType(Number.isInteger(x) && x >= 1 ? x : null); }} /> calls a day
      <button disabled={!fine}>Save</button><button type="button" onClick={stop}>Cancel</button>
    </form>
  );
}

const price = (p: Pick, times: number) => p.monthly_cost != null ? usd(p.monthly_cost * times) : `$${p.output_per_mtok.toFixed(2)}`;

/** One model: whether it takes part, in which sizes, who runs it, why it's here and what it costs. The rest is one click away.
    It describes the size we picked, or the smallest one that's on when that one is off. */
function ModelRow({ row, fast, now, times, on: state, onTurn, onRemove }: { row: Row; fast: boolean; now: number | null; times: number; on: Record<string, boolean>; onTurn: (models: string[], v: boolean) => void; onRemove?: () => void }) {
  const taking = row.sizes.filter((x) => state[x.model]), on = taking.length > 0;
  const p = state[row.p.model] ? row.p : taking[0] ?? row.p, rest = row.sizes.filter((x) => !state[x.model]);
  const total = (x: Pick) => x.size.split(",")[0], brief = (x: Pick) => row.sizes.filter((y) => total(y) === total(x)).length > 1 ? x.size : total(x);
  const [more, setMore] = useState(false);
  const change = now && p.monthly_cost != null ? p.monthly_cost / now - 1 : null;
  const notes = plain(p);
  const also = [ // what else is true of it, leaving out the fact that decided
    fast && p.way !== "priority" && p.fact,
    p.way !== "size" && (p.way !== "added" || p.why.startsWith("Last time")) && p.size_b && `${p.size_b < 10 ? +p.size_b.toFixed(1) : Math.round(p.size_b)}B`,
    `${p.hosts} host${p.hosts === 1 ? "" : "s"}`,
    !p.why.startsWith("Score") && (p.score != null ? `score ${p.score}` : "no public score"),
    notes.some((n) => n.label === "License has conditions") && "license has conditions",
  ].filter(Boolean).join(" · ");
  return (
    <li className={on ? "" : "off"}>
      <div className="model">
        <Switch on={on} onChange={(v) => onTurn(v ? [row.p.model] : row.sizes.map((x) => x.model), v)} label={`Include ${p.name}`} />
        <Logo name={maker(p.model)} size={32} />
        <p><b>{p.name}</b><small>{maker(p.model)}, on {p.host}</small></p>
        <p className="why"><b>{p.why}</b><small>{also}</small></p>
        <p className="cost"><b>{price(p, times)}</b>
          {change != null && <small><em className={change <= 0 ? "good" : "bad"}>{share(change)} {change <= 0 ? "less" : "more"}</em></small>}</p>
        <button className="turn" onClick={() => setMore((m) => !m)} aria-expanded={more} aria-label={`Details of ${p.name}`}><Icon name="chev" size={15} /></button>
      </div>
      {row.sizes.length > 1 && (
        <div className="sizes" role="group" aria-label={`Sizes of ${row.p.name} to test`}>
          {row.sizes.map((x) => (
            <button key={x.model} aria-pressed={!!state[x.model]} onClick={() => onTurn([x.model], !state[x.model])}>
              <Icon name={state[x.model] ? "check" : "plus"} size={13} /><b>{brief(x)}</b><span>{price(x, times)}</span>
              {x.model === row.p.model && x.way !== "added" && <em>our pick</em>}{x.why.startsWith("Last time") && <em>fell short last time</em>}</button>
          ))}
          {row.sizes.length > 2 && rest.length > 1 && <button className="link" onClick={() => onTurn(rest.map((x) => x.model), true)}>Test every size</button>}
        </div>
      )}
      {more && (
        <dl className="spec">
          {notes.map((n) => <div key={n.label} className={n.tone}><dt>{n.label}</dt><dd>{n.tip}</dd></div>)}
          <div><dt>Model id</dt><dd><code>{p.model}</code></dd></div>
          <div><dt>Per M tokens</dt><dd>${p.input_per_mtok.toFixed(2)} in, ${p.output_per_mtok.toFixed(2)} out</dd></div>
          {p.context ? <div><dt>Context</dt><dd>{p.context.toLocaleString()} tokens</dd></div> : null}
          {p.precision && <div><dt>Precision</dt><dd>{p.precision}</dd></div>}
          {onRemove && <div><dt>Added by you</dt><dd><button className="link" onClick={onRemove}>Remove it from the list</button></dd></div>}
        </dl>
      )}
    </li>
  );
}
