import { type ReactNode, useEffect, useState } from "react";
import { api, callText, type Cell, FINALISTS, q, type Estimate, type Kind, type RunStatus, secs, usd } from "../api";
import { Band, Desk, Foot, Note, Switch } from "../Desk";
import { Engraving, Tally } from "../Engraving";
import { Icon, Logo, Mark, OUTCOME, Spinner, StepNames, Steps } from "../ui";

type Plan = Estimate & { plan?: { deployments: { id: string }[]; case_ids: string[]; tryout: string[] } };

const clock = (ms: number) => { const s = Math.max(0, Math.round(ms / 1000)); return s < 60 ? `${s} s` : `${Math.floor(s / 60)} m ${String(s % 60).padStart(2, "0")} s`; };

/** `runId` is a run to show at once: one that is still going, or waiting for its finalists. */
export default function Run({ kind, root, workload, runId, onStarted, onSwap, onDone }: {
  kind: Kind; root: string; workload: string; runId: string | null; onStarted: (runId: string) => void; /** Go and change the current model. */ onSwap: () => void; onDone: (runId: string) => void;
}) {
  const [id, setId] = useState(runId);
  const [round, setRound] = useState(0); // the final is a second round of the same run
  const [budget, setBudget] = useState(1);
  const [est, setEst] = useState<Plan | null>(null);
  const [status, setStatus] = useState<RunStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [mark, setMark] = useState({ finished: -1, ms: 0, at: 0 }); // the time on calls when the last answer came in
  const [now, setNow] = useState(Date.now());

  useEffect(() => {
    setError(null);
    api<Plan>(`/api/run/estimate?${q({ path: root, workload, budget_usd: budget })}`).then(setEst).catch((e) => setError(e.message));
  }, [root, workload, budget]);
  useEffect(() => {
    if (!id) return;
    let watching = true;
    (async () => {
      while (watching) {
        const s = await api<RunStatus>(`/api/run/${id}?${q({ path: root })}`).catch((e) => { if (watching) setError((e as Error).message); return null; });
        if (!watching || !s) return;
        setStatus(s);
        setMark((m) => m.finished === s.finished ? m : { finished: s.finished, ms: s.seconds * 1000, at: Date.now() });
        if (s.error) setError(s.error);
        if (s.done || s.waiting) return;
        await new Promise((next) => setTimeout(next, 700));
      }
    })();
    return () => { watching = false; };
  }, [id, round, root]);
  const going = !!status && !status.done && !status.waiting;
  useEffect(() => {
    if (!going) return;
    const t = window.setInterval(() => setNow(Date.now()), 500);
    return () => window.clearInterval(t);
  }, [going]);

  const start = async () => {
    setError(null);
    try {
      const { run_id } = await api<{ run_id: string }>("/api/run", { path: root, workload, budget_usd: budget });
      setId(run_id); onStarted(run_id);
    } catch (e) { setError((e as Error).message); }
  };
  const approve = async (models: string[], limit: number | null) => {
    setError(null);
    try {
      await api(`/api/run/${id}/final`, { path: root, models, limit_usd: limit });
      if (!models.length) return onDone(id!);
      setMark((m) => ({ ...m, at: Date.now() })); setNow(Date.now()); // the wait for you isn't time on calls
      setStatus((s) => s && { ...s, waiting: false, lineup: null, finalists: models });
      setRound((n) => n + 1); window.scrollTo(0, 0);
    } catch (e) { setError((e as Error).message); }
  };

  // a run's own models and tests once there is one: the project may have changed since it started
  const deps = status?.models.length ? status.models : est?.plan?.deployments.map((d) => d.id) ?? [];
  const tests = status?.tests.length ? status.tests : est?.plan?.case_ids ?? [];
  const tryout = status?.tests.length ? status.tryout : est?.plan?.tryout ?? [];
  const rest = tests.length - tryout.length;
  const decided = status?.finalists ?? null; // who went on, best first; null until the tryout is over
  const on = tryout.length && decided ? deps.filter((d) => !status?.out[d]).sort((x, y) => decided.indexOf(x) - decided.indexOf(y)) : deps;
  const gone = decided ? deps.filter((d) => status?.out[d]) : [];
  const over = !!est && est.ceiling_usd > budget;
  const planned = status?.planned ?? est?.requests ?? 0;
  const elapsed = mark.ms + (going ? Math.max(0, now - mark.at) : 0);
  const eta = status && status.finished > 0 && going ? (elapsed / status.finished) * (planned - status.finished) : null;
  const spent = status ? Object.values(status.stats).reduce((a, s) => a + s.cost, 0) : 0;
  const cur = status?.stats.current;
  const cutoffs = status ? Object.values(status.stats).reduce((a, s) => a + s.cutoff, 0) : 0;

  const ids = tests.length ? tests : [...new Set(Object.values(status?.cells ?? {}).flatMap((row) => Object.keys(row)))];
  // the final goes on from the tryout, so those results stay in front of the tests it adds
  const groups = !tryout.length ? [ids] : !decided?.length ? [tryout] : [tryout, ids.filter((t) => !tryout.includes(t))].filter((g) => g.length);
  // calls go out one at a time, a model after another in the run's own order, so only one is ever answering
  const answering = going ? deps.find((d) => on.includes(d) && groups.flat().some((t) => !status?.cells[d]?.[t])) : undefined;
  const seen = new Set(Object.values(status?.cells ?? {}).flatMap((row) => Object.values(row)));
  const kinds = ["pass", "wrong", "format", "cutoff", "error"].filter((k) => k === "pass" || k === "wrong" || seen.has(k));

  const offline = !!est && est.destinations.every((d) => d.startsWith("offline"));
  const wrong = error && <Note title="That didn't work." tone="bad">{error}</Note>;

  if (!id) return ( // nothing has started: what it costs, and what will happen
    <Desk phone="sheet"
      side={<>
        <h2>Taking part<span>{deps.length || ""}</span></h2>
        <div className="side-scroll"><ul>{est && deps.map((d) => (
          <li key={d}><div><span className="art"><Logo name={est.names[d] ?? d} size={36} /></span><b>{est.names[d] ?? d}</b><small className="say">{d === "current" ? "Your model now" : "Open model"}</small></div></li>))}</ul></div>
      </>}
      foot={
        <Foot say={<label className="limit">Don't start if it could cost over $<input className="field num" type="number" min={0.01} step={0.5} value={budget} onChange={(e) => setBudget(Number(e.target.value))} /></label>}
          more={over ? <span className="red">It could cost up to {usd(est.ceiling_usd, 2)}. Raise the limit to start.</span> : undefined}>
          <button className="btn go" onClick={start} disabled={!est || over}>{tryout.length ? "Start the tryout" : "Start the run"}<Icon name="arrow" size={17} /></button>
        </Foot>}>
      <Band kicker={`Tests for ${workload}`} title="Ready to run" art={<Engraving kind={kind} id={workload} wide />} />
      {wrong}
      {est && (
        <>
          <Note title={offline ? "Demo mode: nothing is sent." : `Your tests go to ${est.destinations.join(", ")}.`}>{offline ? "The answers are made up." : est.hosts.length > 0 && `It passes them to ${est.hosts.join(", ")}.`}</Note>
          <dl className="figs">
            <div><dt>Typical cost</dt><dd>{usd(est.typical_usd, 2)}<small>for answers of a usual length</small></dd></div>
            <div><dt>At most</dt><dd>{usd(est.ceiling_usd, 2)}<small>if every answer is as long as allowed</small></dd></div>
            <div><dt>Requests</dt><dd>{est.requests}<small>{tryout.length ? `at most: ${deps.length} × ${tryout.length}, then ${FINALISTS + 1} × ${rest}` : `${tests.length} tests × ${deps.length} models`}</small></dd></div>
          </dl>
          <section className="flow"><h2>What happens</h2>
            <ol>
              {tryout.length > 0 ? <>
                <li><b>Tryout</b><p>All {deps.length} models take {tryout.length} tests<span>, the most telling ones: {tryout.join(", ")}</span></p></li>
                <li className="model"><b>You choose</b><p>The run waits for you<span>. The best {FINALISTS} are suggested, and you approve who goes on</span></p></li>
                <li><b>Final</b><p>They take the other {rest} tests<span>, next to your model</span></p></li>
              </> : <li><b>Every test</b><p>All {deps.length} models take all {tests.length} tests</p></li>}
              <li><b>Assessment</b><p>Fixed rules grade each answer<span> as it arrives. Failed calls are kept and shown</span></p></li>
            </ol></section>
        </>
      )}
    </Desk>
  );

  const side = (
    <>
      <h2>Latest answers</h2>
      <div className="side-scroll">
        {status?.latest.length ? <ul className="feed">{status.latest.map((l) => (
          <li key={`${l.model}-${l.test}`} className="fade" title={l.excerpt}><div><span className="art"><Mark kind={l.kind} size={22} /></span><b>{l.name}</b><i>{secs(l.ms)}</i>
            <small>{l.test}{l.kind !== "pass" && <em>, {(OUTCOME[l.kind] ?? l.kind).toLowerCase()}</em>}</small></div></li>))}</ul>
          : <p className="side-say">They show up here as they arrive.</p>}
      </div>
    </>
  );
  if (status?.lineup) return <Finalists key={status.run_id} s={status} rest={rest} side={side} wrong={wrong} workload={workload} onSwap={onSwap} onApprove={approve} />;

  const stage = !tryout.length ? "Every model, every test" : decided ? "The final" : "The tryout";
  return (
    <Desk phone="sheet" side={side}
      foot={
        <Foot say={status?.error ? "The run stopped early" : status?.done ? "All answers are in" : <span className="live"><Spinner />{status ? "Running" : "Opening your run"}</span>}
          more={status?.done ? "Every answer is graded and saved, failed calls included." : "You can leave this page. The run goes on."}>
          <button className="btn go" disabled={!status?.done || !!status.error} onClick={() => status && onDone(status.run_id)}>See the assessment<Icon name="arrow" size={17} /></button>
        </Foot>}>
      <Band kicker={stage} title={status ? <>{status.finished}<span> of {planned} answers in</span></> : workload} tally={!!status}
        sub={!status ? undefined : status.done ? undefined : decided ? `${decided.length === 1 ? "The one" : `The ${decided.length}`} you approved, next to your model` : tryout.length ? `The same ${tryout.length} tests for every model` : "The same tests for every model"}
        art={status ? <Tally parts={[[status.finished, "in"], [status.done ? 0 : Math.min(1, planned - status.finished), "now"], [planned - status.finished - (status.done ? 0 : 1), "out"]]} /> : <Engraving kind={kind} id={workload} wide />} />
      {wrong}
      {status && (
        <>
          <dl className="figs">
            <div><dt>Time so far</dt><dd>{clock(elapsed)}</dd></div>
            <div><dt>Time left</dt><dd>{status.done ? "Done" : eta != null ? `~${clock(eta)}` : "…"}</dd></div>
            <div><dt>Spent</dt><dd>{usd(spent, 2)}{!!est?.typical_usd && !runId && !decided && <small>of about {usd(est.typical_usd, 2)}</small>}</dd></div>
          </dl>
          <Silent s={status} d="current" onSwap={onSwap} />
          {cur && cur.answered >= 4 && (status.failed.current?.count ?? 0) < cur.answered && cur.passed * 2 < cur.answered && (
            <Note title="Your current model is missing most tests so far." tone="warn">{cur.passed} of {cur.answered} right. The tests may expect something your app doesn't, or answers may be getting cut off. Check that before you trust the comparison.</Note>
          )}
          {cutoffs > 0 && <Note title={`${cutoffs} answer${cutoffs === 1 ? "" : "s"} hit the length limit.`}>They count as cut off, not wrong.</Note>}
          <section className="race">
            <h2>How each model is doing</h2>
            {groups.length > 1 && <div className="race-names"><StepNames groups={groups} names={["Tryout", "Final"]} /></div>}
            <ul>
              {on.map((d) => {
                const s = status.stats[d], name = status.names[d] ?? d;
                const note = [d === "current" ? "Your model now" : "Open model", s?.cutoff ? `${s.cutoff} cut off` : null, s?.errors ? `${s.errors} no answer` : null].filter(Boolean).join(", ");
                return (
                  <li key={d} className={d === "current" ? "mine" : ""}>
                    <Logo name={name} size={32} />
                    <p><b>{name}</b><small>{note}</small></p>
                    {d !== "current" && status.failed[d] && <p className="told"><Words of={status.failed[d]} /></p>}
                    <Steps groups={groups} cells={status.cells[d]} live={d === answering} />
                    <p className="score"><b>{s?.passed ?? 0}</b> of {s?.answered ?? 0} right</p>
                    <p className="meta">{secs(s?.median_ms)}<br />{usd(s?.cost ?? 0, 3)}</p>
                  </li>
                );
              })}
            </ul>
            <div className="mk-key">{kinds.map((k) => <span key={k}><Mark kind={k} size={18} />{OUTCOME[k]}</span>)}</div>
          </section>
          {gone.length > 0 && (
            <section className="race gone fade">
              <h2>Out in the tryout</h2>
              <ul>
                {gone.map((d) => (
                  <li key={d}><Logo name={status.names[d] ?? d} size={22} /><p><b>{status.names[d] ?? d}</b></p>
                    <Steps groups={[tryout]} cells={status.cells[d]} /><p className="because">{status.out[d]}</p></li>
                ))}
              </ul>
            </section>
          )}
        </>
      )}
    </Desk>
  );
}

/** Why calls gave no answer, in the provider's words when it gave any. */
function Words({ of }: { of: RunStatus["failed"][string] }) {
  return of.by ? <>{of.by} says: “{of.said}”</> : <>The reason: {of.said}</>;
}

/** The current model gave no answer to some or all of its calls, so the comparison is missing its other half. */
function Silent({ s, d, onSwap }: { s: RunStatus; d: string; onSwap?: () => void }) {
  const f = s.failed[d], st = s.stats[d];
  if (!f || !st) return null;
  return <Note tone="bad" title={f.count >= st.answered ? `${s.names[d] ?? d} isn't answering.` : `${s.names[d] ?? d} gave no answer to ${f.count} of ${st.answered} tests.`}>
    <Words of={f} />{onSwap && <> <button className="link" onClick={onSwap}>Change model</button></>}</Note>;
}

/** Between the tryout and the final: who got through, who went out and why, and what the final will take. */
function Finalists({ s, rest, side, wrong, workload, onSwap, onApprove }: { s: RunStatus; rest: number; side: ReactNode; wrong: ReactNode; workload: string; onSwap: () => void; onApprove: (models: string[], limit: number | null) => Promise<void> }) {
  const line = s.lineup!;
  const [on, setOn] = useState<Record<string, boolean>>(Object.fromEntries(line.through.map((d) => [d, true])));
  const [busy, setBusy] = useState(false);
  const current = s.models.find((d) => d === "current") ?? s.models[0];
  const right = (d: string) => s.tryout.filter((t) => s.cells[d]?.[t] === "pass").length;
  const out = s.models.filter((d) => d !== current && !line.through.includes(d)).sort((a, b) => right(b) - right(a));
  const picked = s.models.filter((d) => on[d]);
  const sum = (k: "calls" | "typical_usd" | "max_usd") => picked.length ? [current, ...picked].reduce((n, d) => n + line.each[d][k], 0) : 0;
  const most = line.spent_usd + sum("max_usd");
  const over = line.limit_usd != null && most > line.limit_usd;
  const raised = Math.ceil(most * 100) / 100;
  const go = async () => { setBusy(true); await onApprove(picked, over ? raised : null); setBusy(false); };

  const none = line.through.length === 0;
  const silent = !!s.failed[current] && s.failed[current].count >= s.stats[current].answered; // nothing to compare the others with
  const row = (d: string) => <Finalist key={d} s={s} d={d} current={current} silent={silent} on={!!on[d]} onToggle={d === current ? undefined : (v) => setOn({ ...on, [d]: v })} />;
  return (
    <Desk phone="sheet" side={side}
      foot={
        <Foot say={picked.length ? `${picked.length === 1 ? "1 open model" : `${picked.length} open models`} and yours take the other ${rest} tests` : "No final"}
          more={!picked.length ? `Turn a model on to give it the other ${rest} tests.`
            : over ? <span className="red">This could bring the whole run to {usd(raised, 2)}, over your {usd(line.limit_usd, 2)} limit.</span>
              : `${sum("calls")} requests${sum("max_usd") > 0 ? `, about ${usd(sum("typical_usd"), 2)}, at most ${usd(sum("max_usd"), 2)}` : ""}. Nothing is sent until you start.`}>
          {silent && <button className="btn go" disabled={busy} onClick={onSwap}>Change model<Icon name="arrow" size={17} /></button>}
          <button className={silent ? "btn" : "btn go"} disabled={busy} onClick={go}>{silent && picked.length && !over ? "Start the final anyway" : !picked.length ? "Stop and see the assessment" : over ? `Raise the limit to ${usd(raised, 2)} and start` : "Start the final"}{!silent && <Icon name="arrow" size={17} />}</button>
        </Foot>}>
      <Band kicker={`The tryout for ${workload} is done`} title={silent ? "Nothing to compare with" : none ? "Nobody got through" : "Who goes on?"} sub={`${s.finished} answers in`} tally art={<Tally parts={[[s.finished, "in"], [sum("calls"), "out"]]} />} />
      {wrong}
      <Silent s={s} d={current} />
      <p className="lead">{silent ? `The open models answered, but there is nothing from ${s.names[current] ?? "your model"} to compare them with. Change your current model and run the tryout again. Your tests stay as they are.` : none ? "Every open model fell short. Open one to see why. You can bring it back, or stop here." : "Check what made the cut and what didn't. Three tests can be bad luck, so you can bring any of them back."}</p>
      <section className="cut"><h2>The one to beat</h2><ul>{row(current)}</ul></section>
      {line.through.length > 0 && <section className="cut"><h2>Made the cut</h2><ul>{line.through.map(row)}</ul></section>}
      {out.length > 0 && <section className="cut"><h2>Didn't make it</h2><ul>{out.map(row)}</ul></section>}
    </Desk>
  );
}

function Finalist({ s, d, current, silent, on, onToggle }: { s: RunStatus; d: string; current: string; silent: boolean; on: boolean; onToggle?: (v: boolean) => void }) {
  const [open, setOpen] = useState(false);
  const line = s.lineup!, name = s.names[d] ?? d, st = s.stats[d], mine = d === current;
  const marks = s.tryout.map((t) => s.cells[d]?.[t] ?? "missing"), right = marks.filter((k) => k === "pass").length;
  return (
    <li className={mine || on ? "" : "off"}>
      <div className="cut-row">
        {onToggle ? <Switch on={on} onChange={onToggle} label={`${name} goes on to the final`} /> : <span />}
        <Logo name={name} size={32} />
        <p><b>{name}</b><small>{mine ? (silent ? "Your model now. It gave no answers." : "Your model now. It always goes on.") : s.out[d] ?? `Got ${right} of ${marks.length} right`}</small></p>
        <span className="marks" role="img" aria-label={`${right} of ${marks.length} right`}>{marks.map((k, i) => <Mark key={i} kind={k} size={22} />)}</span>
        <p className="meta">{secs(st?.median_ms)}<br />{usd(st?.cost ?? 0, 3)}</p>
        {mine ? <span /> : <button className="turn" aria-expanded={open} aria-label={`What ${name} answered`} onClick={() => setOpen(!open)}><Icon name="chev" size={15} /></button>}
      </div>
      {open && (
        <div className="cut-body">
          {s.tryout.map((t) => (
            <div key={t}>
              <h3>{t}{line.critical.includes(t) && <em>Critical</em>}</h3>
              <Answer who={name} cell={line.answers[d]?.[t]} /><Answer who={s.names[current] ?? current} cell={line.answers[current]?.[t]} />
            </div>
          ))}
        </div>
      )}
    </li>
  );
}

function Answer({ who, cell }: { who: string; cell?: Cell }) {
  const kind = cell?.kind ?? "missing";
  return (
    <div className="cut-ans"><Mark kind={kind} size={18} />
      <div><span><b>{who}</b> {(OUTCOME[kind] ?? kind).toLowerCase()}</span>
        <pre>{cell?.calls?.length ? cell.calls.map((c) => callText(c.name, c.arguments)).join("\n") : cell?.answer || "(no answer)"}</pre>
        {kind !== "pass" && cell?.detail && <small>{cell.detail.replace(/^[^:\s]+: /, "")}</small>}</div></div>
  );
}
