import { type ReactNode, useEffect, useRef, useState } from "react";
import { api, FINALISTS, q, type Candidates, type Pick, type Priority, share, usd } from "../api";
import Method from "../Method";
import { Bar, Icon, Logo, maker, Spinner } from "../ui";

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
const PRIORITIES: { id: Priority; label: string; use: string; title: string; text: ReactNode }[] = [
  { id: "cost", label: "Lower cost", use: "Good for calls you make a lot.",
    title: "Lowest cost", text: "The cheapest recent models of each size, so they aren't all tiny." },
  { id: "first_word", label: "Faster first word", use: "Time to first token (TTFT). Good for chat, or anything a person watches.",
    title: "Fastest first word", text: "The shortest wait among recent models of each size, each on its fastest host. Speeds are OpenRouter's, from when this list was loaded. Your tests measure the real ones." },
  { id: "full_answer", label: "Faster full answer", use: "Good for agents, JSON and anything that needs the whole answer.",
    title: "Fastest full answer", text: "The first wait plus the writing time for your usual answer, among recent models of each size, each on its fastest host. Speeds are OpenRouter's, from when this list was loaded. Your tests measure the real ones." },
  { id: "quality", label: "Better answers", use: "Good for hard or risky calls.",
    title: "Top public scores", text: <>The highest scores on the Intelligence Index, a general test of skills like reasoning and coding. Benchmarking by {AA}, an independent company.</> },
];

/** The ways to get a place, in the order they are given out. */
const ways = (priority: Priority): { way: Pick["way"]; title: string; text: ReactNode }[] => [
  { way: "yours", title: "Did well on your tests", text: "They kept up with your model the last time they took these tests." },
  { way: "priority", ...PRIORITIES.find((x) => x.id === priority)! },
  { way: "size", title: "A mix of sizes", text: "Small to very large, so you learn how small you can go. For each size, we favor recent models that many hosts run. 8B means 8 billion parameters, the usual measure of size." },
];

const WORDS = ["None", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight"];

export default function Models({ root, workload, onUsed, onOpen }: { root: string; workload: string; onUsed: () => void; onOpen: (run: string) => void }) {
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

  return (
    <>
      <Bar crumb={<><span>Models</span><Icon name="chev" size={12} /><b>{workload}</b></>}>
        {data && <button className="btn quiet" disabled={busy} onClick={() => load(true)}><Icon name="refresh" size={14} />Refresh</button>}
        <button className="btn accent" disabled={busy || chosen === 0} onClick={use}>Test {chosen} model{chosen === 1 ? "" : "s"}<Icon name="arrow" /></button>
      </Bar>
      <div className="content">
        <section className="intro"><div className="stack">
          <h1>Open models to try</h1>
          <p className="lede">{!data || !chosen ? "Small and large ones, all cheaper than your model today."
            : tryout ? `${WORDS[chosen] ?? chosen} take a quick tryout: your ${data.tryout.length} most telling tests. Then you choose who goes on to the rest.`
              : chosen === 1 ? "It takes every test, next to your model." : `All ${WORDS[chosen].toLowerCase()} take every test, next to your model.`}</p>
        </div></section>
        {error && <p className="problem" role="alert">{error}</p>}
        {earlier?.run_id && (
          <div className="callout info earlier"><Icon name="info" size={18} />
            <span><b>{earlier.waiting ? "Your last tryout is done." : "A run for this call is still going."}</b> {earlier.waiting ? "Choose who goes on to the final, or pick models here to start again." : ""}</span>
            <button className="btn ghost" onClick={() => onOpen(earlier.run_id!)}>{earlier.waiting ? "Choose the finalists" : "Open it"}<Icon name="arrow" size={14} /></button></div>
        )}
        {busy && !data && <p className="row muted"><Spinner />Checking today's open models</p>}

        {data && (
          <>
            {data.history && <p className="small muted row" style={{ gap: 8, flexWrap: "nowrap" }}><Icon name="info" size={14} />Your last results for this call aren't used here, because {data.history}.</p>}
            {data.considered && <Considered c={data.considered} chosen={chosen} tryout={tryout} onMethod={() => setMethod(true)} />}
            <Method open={method} onClose={() => setMethod(false)} considered={data.considered} />
            <Priorities value={want ?? data.priority} speeds={data.speeds} onChange={(p) => load(false, p)} />
            {data.picks.length > 0 && (
              <section className="panel" aria-label="How each model was chosen">
                {ways(data.priority).map(({ way, title, text }) => {
                  const picks = data.picks.filter((p) => p.way === way)
                    .sort((a, b) => way === "priority" && data.priority === "quality" ? (b.score ?? 0) - (a.score ?? 0) : way === "size" ? (a.size_b ?? Infinity) - (b.size_b ?? Infinity) : 0);
                  return picks.length > 0 && (
                    <div key={way} className="fd-way">
                      <div className="fd-head"><h2>{title}</h2><p>{text}</p></div>
                      {picks.map((p) => <ModelRow key={p.model} p={p} fast={data.priority !== "cost"} now={now} on={!!on[p.model]} onToggle={(v) => setOn({ ...on, [p.model]: v })} />)}
                    </div>
                  );
                })}
                {data.priority !== "quality" && data.picks.some((p) => p.score != null) && (
                  <p className="fd-foot">Scores are from the Intelligence Index, a general test of skills like reasoning and coding. Benchmarking by {AA}.</p>
                )}
              </section>
            )}
            {data.shortfall.length > 0 && <p className="small muted row" style={{ gap: 8, flexWrap: "nowrap" }}><Icon name="info" size={14} />{data.shortfall.join(" ")}</p>}
          </>
        )}
      </div>
    </>
  );
}

/** One question that decides who gets to try, and who wins a tie. */
function Priorities({ value, speeds, onChange }: { value: Priority; speeds: string | null; onChange: (p: Priority) => void }) {
  return (
    <section className="prio">
      <h2 id="prio">What matters most?</h2>
      <div className="prio-set" role="radiogroup" aria-labelledby="prio">
        {PRIORITIES.map((x) => (
          <button key={x.id} role="radio" aria-checked={x.id === value} onClick={() => onChange(x.id)}
            disabled={!!speeds && (x.id === "first_word" || x.id === "full_answer")}>{x.label}</button>
        ))}
      </div>
      <p>{PRIORITIES.find((x) => x.id === value)!.use} Right answers still come first.{speeds && <> {speeds}</>}</p>
    </section>
  );
}

function Considered({ c, chosen, tryout, onMethod }: { c: NonNullable<Candidates["considered"]>; chosen: number; tryout: boolean; onMethod: () => void }) {
  const [open, setOpen] = useState(false);
  const out = c.models - c.fit;
  return (
    <section className="panel funnel">
      <div className="fun-row">
        <div className="fun-steps">
          <span className="fun-step"><b className="num">{c.models}</b><span>open models checked</span></span>
          <Icon name="chev" size={14} />
          <span className="fun-step"><b className="num">{c.fit}</b><span>fit this job</span></span>
          <Icon name="chev" size={14} />
          <span className="fun-step on"><b className="num">{chosen}</b><span>{tryout ? "try out" : "to test"}</span></span>
          {tryout && <><Icon name="chev" size={14} /><span className="fun-step on"><b className="num">{FINALISTS}</b><span>in the final</span></span></>}
        </div>
        <span className="row" style={{ gap: 4 }}>
          <button className="btn quiet" onClick={() => setOpen((o) => !o)} aria-expanded={open}>{open ? "Hide" : "Which ones"}</button>
          <button className="btn ghost" onClick={onMethod}><Icon name="info" size={14} />How this works</button>
        </span>
      </div>
      <div className="fun-bar" aria-hidden="true">
        <span className="out" style={{ flex: out }} /><span className="fit" style={{ flex: Math.max(c.fit - chosen, 0) }} /><span className="pick" style={{ flex: Math.max(chosen, 1) }} />
      </div>
      {c.out.length + c.tested.length > 0 && (
        <div className="fun-out small">
          <span className="muted">Ruled out:</span>
          {c.tested.length > 0 && <span className="badge accent" title={c.tested.map((t) => t.name).join(", ")}><b className="num">{c.tested.length}</b>by your own tests</span>}
          {c.out.map((g) => <span key={g.rule} className="badge outline" title={g.examples.join(", ")}><b className="num">{g.count}</b>{g.label}</span>)}
        </div>
      )}
      {open && (
        <div className="fun-more fade small">
          {c.tested.map((t) => <div key={t.name}><span className="muted">Ruled out by your tests:</span> {t.name} {t.why}</div>)}
          {c.out.map((g) => <div key={g.rule}><span className="muted">{g.label[0].toUpperCase() + g.label.slice(1)}:</span> {g.examples.join(", ")}{g.count > g.examples.length ? ` and ${g.count - g.examples.length} more` : ""}</div>)}
          {c.runners_up.length > 0 && <div><span className="muted">Also fit, not picked:</span> {c.runners_up.join(", ")}</div>}
        </div>
      )}
    </section>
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
    <div className={`fd ${on ? "" : "off"}`}>
      <div className="fd-row">
        <label className="switch on-accent"><input type="checkbox" checked={on} onChange={(e) => onToggle(e.target.checked)} aria-label={`Include ${p.name}`} /><span className="track" aria-hidden="true" /></label>
        <span className="fd-name"><Logo name={maker(p.model)} size={28} /><span><b>{p.name}</b><span>by {maker(p.model)}, on {p.host}</span></span></span>
        <span className="fd-why"><b>{p.why}</b><span>{also}</span></span>
        <span className="fd-cost"><b className="num">{p.monthly_cost != null ? usd(p.monthly_cost) : `$${p.output_per_mtok.toFixed(2)}`}</b>
          <span>{p.monthly_cost == null ? "per M tokens out" : change != null ? <>a month, {share(change)} {change <= 0 ? "less" : "more"}</> : "a month"}</span></span>
        <button className="fd-more" onClick={() => setMore((m) => !m)} aria-expanded={more} aria-label={`Details of ${p.name}`}><Icon name="chev" size={16} /></button>
      </div>
      {more && (
        <div className="fd-body fade">
          {notes.length > 0 && (
            <ul className="notes" aria-label="Good to know">
              {notes.map((n) => (
                <li key={n.label} className={n.tone}>
                  <Icon name={n.tone === "good" ? "check" : n.tone === "warn" ? "warn" : "info"} size={14} />
                  <span><b>{n.label}</b><span className="muted"> · {n.tip}</span></span>
                </li>
              ))}
            </ul>
          )}
          <dl className="dl">
            <dt>Model id</dt><dd className="mono">{p.model}</dd>
            <dt>Per M tokens</dt><dd className="mono">${p.input_per_mtok.toFixed(2)} in · ${p.output_per_mtok.toFixed(2)} out</dd>
            {p.context ? <><dt>Context</dt><dd className="mono">{p.context.toLocaleString()} tokens</dd></> : null}
            {p.precision && <><dt>Precision</dt><dd className="mono">{p.precision}</dd></>}
          </dl>
        </div>
      )}
    </div>
  );
}
