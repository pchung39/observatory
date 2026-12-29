import { type ReactNode, useEffect, useRef, useState } from "react";
import { api, FINALISTS, q, type Candidates, type Kind, type Pick, type Priority, share, usd } from "../api";
import { arrows, Band, Desk, Foot, Note, Switch } from "../Desk";
import { Engraving, Tally } from "../Engraving";
import Method from "../Method";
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
  { way: "yours", title: "Did well on your tests", text: "They kept up with your model the last time they took these tests." },
  { way: "priority", ...PRIORITIES.find((x) => x.id === priority)! },
  { way: "size", title: "A mix of sizes", text: "Small to very large, so you learn how small you can go. For each size, we favor recent models that many hosts run. 8B means 8 billion parameters, the usual measure of size." },
];

const WORDS = ["None", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight"];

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

  const load = (refresh = false, priority = want) => {
    const n = ++asked.current;
    setBusy(true); setError(null); setWant(priority);
    api<Candidates>(`/api/models?${q({ path: root, workload, refresh, ...(priority ? { priority } : {}) })}`)
      .then((d) => { if (n === asked.current) { setData(d); setOn(Object.fromEntries(d.picks.map((p) => [p.model, true]))); } })
      .catch((e) => { if (n === asked.current) setError(e.message); }).finally(() => { if (n === asked.current) setBusy(false); });
  };
  useEffect(() => load(false, null), [root, workload]); // eslint-disable-line react-hooks/exhaustive-deps

  const use = async () => {
    if (!data) return;
    setBusy(true);
    try { await api("/api/models/use", { path: root, deployments: data.picks.filter((p) => on[p.model]).map((p) => p.deployment), workload, priority: data.priority }); onUsed(); }
    catch (e) { setError((e as Error).message); setBusy(false); }
  };

  const chosen = data?.picks.filter((p) => on[p.model]).length ?? 0;
  const now = data?.current.monthly_cost ?? null;
  const tryout = !!data && data.tryout.length > 0 && chosen > FINALISTS;
  const c = data?.considered, value = want ?? data?.priority;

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
          <p className="lead">{!chosen ? "Small and large ones, all cheaper than your model today."
            : tryout ? <>{WORDS[chosen] ?? chosen} take a quick tryout on your {data.tryout.length} most telling tests. <b>Then you choose who goes on to the rest.</b></>
              : chosen === 1 ? "It takes every test, next to your model." : `All ${WORDS[chosen].toLowerCase()} take every test, next to your model.`}</p>
          {ways(data.priority).map(({ way, title, text }) => {
            const picks = data.picks.filter((p) => p.way === way)
              .sort((a, b) => way === "priority" && data.priority === "quality" ? (b.score ?? 0) - (a.score ?? 0) : way === "size" ? (a.size_b ?? Infinity) - (b.size_b ?? Infinity) : 0);
            return picks.length > 0 && (
              <section key={way} className="way">
                <h2>{title}</h2><p>{text}</p>
                <ul>{picks.map((p) => <ModelRow key={p.model} p={p} fast={data.priority !== "cost"} now={now} on={!!on[p.model]} onToggle={(v) => setOn({ ...on, [p.model]: v })} />)}</ul>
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

/** One model: whether it takes part, who runs it, why it's here and what it costs. The rest is one click away. */
function ModelRow({ p, fast, now, on, onToggle }: { p: Pick; fast: boolean; now: number | null; on: boolean; onToggle: (v: boolean) => void }) {
  const [more, setMore] = useState(false);
  const change = now && p.monthly_cost != null ? p.monthly_cost / now - 1 : null;
  const notes = plain(p);
  const also = [ // what else is true of it, leaving out the fact that decided
    fast && p.way !== "priority" && p.fact,
    p.way !== "size" && p.size_b && `${p.size_b < 10 ? +p.size_b.toFixed(1) : Math.round(p.size_b)}B`,
    `${p.hosts} host${p.hosts === 1 ? "" : "s"}`,
    !p.why.startsWith("Score") && (p.score != null ? `score ${p.score}` : "no public score"),
    notes.some((n) => n.label === "License has conditions") && "license has conditions",
  ].filter(Boolean).join(" · ");
  return (
    <li className={on ? "" : "off"}>
      <div className="model">
        <Switch on={on} onChange={onToggle} label={`Include ${p.name}`} />
        <Logo name={maker(p.model)} size={32} />
        <p><b>{p.name}</b><small>{maker(p.model)}, on {p.host}</small></p>
        <p className="why"><b>{p.why}</b><small>{also}</small></p>
        <p className="cost"><b>{p.monthly_cost != null ? usd(p.monthly_cost) : `$${p.output_per_mtok.toFixed(2)}`}</b>
          <small>{p.monthly_cost == null ? "per M tokens out" : change != null ? <>a month, <em className={change <= 0 ? "good" : "bad"}>{share(change)} {change <= 0 ? "less" : "more"}</em></> : "a month"}</small></p>
        <button className="turn" onClick={() => setMore((m) => !m)} aria-expanded={more} aria-label={`Details of ${p.name}`}><Icon name="chev" size={15} /></button>
      </div>
      {more && (
        <dl className="spec">
          {notes.map((n) => <div key={n.label} className={n.tone}><dt>{n.label}</dt><dd>{n.tip}</dd></div>)}
          <div><dt>Model id</dt><dd><code>{p.model}</code></dd></div>
          <div><dt>Per M tokens</dt><dd>${p.input_per_mtok.toFixed(2)} in, ${p.output_per_mtok.toFixed(2)} out</dd></div>
          {p.context ? <div><dt>Context</dt><dd>{p.context.toLocaleString()} tokens</dd></div> : null}
          {p.precision && <div><dt>Precision</dt><dd>{p.precision}</dd></div>}
        </dl>
      )}
    </li>
  );
}
