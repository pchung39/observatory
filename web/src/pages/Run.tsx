import { useEffect, useState } from "react";
import { api, callText, type Cell, FINALISTS, q, type Estimate, type RunStatus, secs, usd } from "../api";
import { Bar, Icon, Logo, Mark, OUTCOME, Spinner, Strip } from "../ui";

type Plan = Estimate & { plan?: { deployments: { id: string; name?: string | null }[]; case_ids: string[]; tryout: string[] } };

const clock = (ms: number) => { const s = Math.max(0, Math.round(ms / 1000)); return s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${String(s % 60).padStart(2, "0")}s`; };

/** `runId` is a run to show at once: one that is still going, or waiting for its finalists. */
export default function Run({ root, workload, runId, onStarted, onDone }: {
  root: string; workload: string; runId: string | null; onStarted: (runId: string) => void; onDone: (runId: string) => void;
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
      setRound((n) => n + 1); window.scrollTo({ top: 0, behavior: "smooth" });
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
  const pct = planned ? Math.round(((status?.finished ?? 0) / planned) * 100) : 0;
  const elapsed = mark.ms + (going ? Math.max(0, now - mark.at) : 0);
  const eta = status && status.finished > 0 && going ? (elapsed / status.finished) * (planned - status.finished) : null;
  const spent = status ? Object.values(status.stats).reduce((a, s) => a + s.cost, 0) : 0;
  const cur = status?.stats.current;
  const cutoffs = status ? Object.values(status.stats).reduce((a, s) => a + s.cutoff, 0) : 0;

  const ids = tests.length ? tests : [...new Set(Object.values(status?.cells ?? {}).flatMap((row) => Object.keys(row)))];
  const seen = new Set(Object.values(status?.cells ?? {}).flatMap((row) => Object.values(row)));
  const kinds = ["pass", "wrong", "format", "cutoff", "error"].filter((k) => k === "pass" || k === "wrong" || seen.has(k));

  return (
    <>
      <Bar crumb={<><span>Run</span><Icon name="chev" size={12} /><b>{workload}</b></>}>
        {(going || (id && !status && !error)) && <span className="row small muted"><Spinner />Running</span>}
        {status?.done && !status.error && <button className="btn accent" onClick={() => onDone(status.run_id)}>See the assessment<Icon name="arrow" /></button>}
      </Bar>
      <div className="content">
        <section className="intro"><div className="stack">
          <h1>{!status ? (id ? "Opening your run" : "Ready to run") : status.done ? "All answers are in" : status.lineup ? (status.lineup.through.length ? "Who goes on?" : "Nobody got through") : !tryout.length ? "Running your tests" : decided ? "The final" : "The tryout"}</h1>
          <p className="lede">{!status ? (id ? "" : tryout.length ? "A quick tryout, then a final once you approve it. Fixed rules grade each answer as it arrives." : "Every model takes every test. Fixed rules grade each answer as it arrives.")
            : status.done ? (decided?.length === 0 ? "The run stopped after the tryout." : "Every answer is graded and saved, failed calls included.")
              : status.lineup ? (status.lineup.through.length ? "The tryout is done. Check what made the cut and what didn't, then start the final. Nothing is sent until you do."
                : "Every open model fell short in the tryout. Open one to see why. You can bring it back, or stop here.")
                : !tryout.length ? "Every model is taking the same tests. Failed calls are kept and shown."
                  : decided ? `The ${decided.length === 1 ? "one you approved takes" : `${decided.length} you approved take`} the other ${rest} tests, next to your model.`
                    : `Every model takes the same ${tryout.length} tests. Then you choose who goes on.`}</p>
        </div></section>
        {error && <p className="problem" role="alert">{error}</p>}

        {est && !id && (
          <section className="panel">
            <div className="ph"><div className="stack"><h2>What it will cost</h2><p>{est.destinations.every((d) => d.startsWith("offline")) ? "Demo mode: nothing is sent." : `Your tests go to ${est.destinations.join(", ")}${est.hosts.length ? `, which passes them to ${est.hosts.join(", ")}` : ""}.`}</p></div></div>
            {tryout.length > 0 && (
              <ol className="legs">
                <li><b>Tryout</b><span>All {deps.length} models take your {tryout.length} most telling tests: {tryout.map((t, i) => <span key={t}>{i > 0 && ", "}<code>{t}</code></span>)}. Then the run waits for you.</span></li>
                <li><b>Final</b><span>You approve who goes on. The best {FINALISTS} are suggested, and take the other {rest} tests next to your model.</span></li>
              </ol>
            )}
            <div className="stats">
              <div className="stat"><span className="k">Requests</span><span className="v">{est.requests}</span><span className="d">{tryout.length ? `at most: ${deps.length} × ${tryout.length}, then ${FINALISTS + 1} × ${rest}` : `${tests.length} tests × ${deps.length} models`}</span></div>
              <div className="stat"><span className="k">Typical cost</span><span className="v">{usd(est.typical_usd, 2)}</span><span className="d">for answers of a usual length</span></div>
              <div className="stat"><span className="k">At most</span><span className="v">{usd(est.ceiling_usd, 2)}</span><span className="d">if every answer is as long as allowed</span></div>
            </div>
            <div className="pf">
              <label className="row small" style={{ gap: 10 }}>Don't start if it could cost more than
                <span className="row" style={{ gap: 4 }}>$<input className="field num" type="number" min={0.01} step={0.5} value={budget}
                  onChange={(e) => setBudget(Number(e.target.value))} style={{ width: 96 }} /></span></label>
              <span className="row">{over && <span className="small is-bad">It could cost up to {usd(est.ceiling_usd, 2)}</span>}
                <button className="btn accent" onClick={start} disabled={over}>{tryout.length ? "Start the tryout" : `Run ${est.requests} requests`}<Icon name="arrow" /></button></span>
            </div>
          </section>
        )}

        {status?.lineup && <Finalists key={status.run_id} s={status} rest={rest} onApprove={approve} />}

        {status && !status.lineup && (
          <>
            <section className="night watch">
              <div className="watch-top">
                <p className="watch-count"><b>{status.finished}</b> of {planned} answers in</p>
                <dl className="watch-now">
                  <div><dt>Time so far</dt><dd>{clock(elapsed)}</dd></div>
                  <div><dt>Time left</dt><dd>{status.done ? "Done" : eta != null ? `~${clock(eta)}` : "…"}</dd></div>
                  <div><dt>Spent</dt><dd>{usd(spent, 2)}{!!est?.typical_usd && !runId && !decided && <span> of ~{usd(est.typical_usd, 2)}</span>}</dd></div>
                </dl>
              </div>
              <div className="watch-bar" role="progressbar" aria-label="Answers in" aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct}><span style={{ width: `${pct}%` }} /></div>
              <ul className="watch-models">
                {on.map((d) => {
                  const s = status.stats[d], name = status.names[d] ?? d;
                  const note = [d === "current" ? "Your model now" : "Open model", s?.cutoff ? `${s.cutoff} cut off` : null, s?.errors ? `${s.errors} no answer` : null].filter(Boolean).join(" · ");
                  return (
                    <li key={d}>
                      <span className="wm-name"><Logo name={name} size={28} /><span><b>{name}</b><span>{note}</span></span></span>
                      <Strip kinds={(tryout.length && !decided?.length ? tryout : ids).map((t) => status.cells[d]?.[t])} names={ids} of={ids.length} live={!status.done} />
                      <span className="wm-score"><b>{s?.passed ?? 0}</b> of {s?.answered ?? 0} right</span>
                      <span className="wm-meta">{secs(s?.median_ms)}<br />{usd(s?.cost ?? 0, 3)}</span>
                    </li>
                  );
                })}
              </ul>
              {gone.length > 0 && (
                <div className="watch-out fade">
                  <h2>Out in the tryout</h2>
                  <ul>
                    {gone.map((d) => (
                      <li key={d}>
                        <span className="wm-name"><Logo name={status.names[d] ?? d} size={20} /><b>{status.names[d] ?? d}</b></span>
                        <span className="wo-why"><Strip kinds={tryout.map((t) => status.cells[d]?.[t])} names={tryout} of={ids.length} /><span>{status.out[d]}</span></span>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              <div className="strip-key">{kinds.map((k) => <span key={k}><i className={k} />{OUTCOME[k]}</span>)}</div>
            </section>
            {cur && cur.answered >= 4 && cur.passed * 2 < cur.answered && (
              <div className="callout warn"><Icon name="warn" />
                <span><b>Your current model is missing most tests so far</b> ({cur.passed} of {cur.answered} right). The tests may expect something your
                  app doesn't, or answers may be getting cut off. Check that before you trust the comparison.</span></div>
            )}
            {cutoffs > 0 && (
              <div className="callout plain"><Icon name="info" />
                <span><b>{cutoffs} answer{cutoffs === 1 ? "" : "s"} hit the length limit.</b> They count as cut off, not wrong.</span></div>
            )}

            {status.latest.length > 0 && (
              <section className="panel">
                <div className="ph"><div className="stack"><h2>Latest answers</h2></div></div>
                <ul className="feed">
                  {status.latest.map((l) => (
                    <li key={`${l.model}-${l.test}`} className="fade">
                      <Mark kind={l.kind} size={18} />
                      <div className="stack" style={{ gap: 4, minWidth: 0 }}>
                        <span className="small"><b>{l.name}</b> <span className="muted">on</span> <span className="mono">{l.test}</span>
                          <span className="muted"> · {(OUTCOME[l.kind] ?? l.kind).toLowerCase()} · {secs(l.ms)}</span></span>
                        <span className="excerpt mono">{l.excerpt || "(empty answer)"}</span>
                      </div>
                    </li>
                  ))}
                </ul>
              </section>
            )}
          </>
        )}
      </div>
    </>
  );
}

/** Between the tryout and the final: who got through, who went out and why, and what the final will take. */
function Finalists({ s, rest, onApprove }: { s: RunStatus; rest: number; onApprove: (models: string[], limit: number | null) => Promise<void> }) {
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
  const row = (d: string) => <Finalist key={d} s={s} d={d} current={current} on={!!on[d]} onToggle={d === current ? undefined : (v) => setOn({ ...on, [d]: v })} />;

  return (
    <section className="night watch cut fade">
      <ul>{row(current)}</ul>
      {line.through.length > 0 && <><h2>Made the cut</h2><ul>{line.through.map(row)}</ul></>}
      {out.length > 0 && <><h2>Didn't make it</h2><ul>{out.map(row)}</ul></>}
      <div className="cut-go">
        <p>{picked.length ? <><b>{picked.length === 1 ? "1 open model" : `${picked.length} open models`} and yours take the other {rest} tests</b>
          <span>{sum("calls")} requests{sum("max_usd") > 0 && `, about ${usd(sum("typical_usd"), 2)}, at most ${usd(sum("max_usd"), 2)}`}</span></>
          : <><b>No final</b><span>Turn a model on to give it the other {rest} tests</span></>}
          {over && <span className="cut-over">This could bring the whole run to {usd(raised, 2)}, over your {usd(line.limit_usd, 2)} limit.</span>}</p>
        <button className="btn on-night" disabled={busy} onClick={go}>{!picked.length ? "Stop and see the assessment" : over ? `Raise the limit to ${usd(raised, 2)} and start` : "Start the final"}<Icon name="arrow" size={14} /></button>
      </div>
    </section>
  );
}

function Finalist({ s, d, current, on, onToggle }: { s: RunStatus; d: string; current: string; on: boolean; onToggle?: (v: boolean) => void }) {
  const [open, setOpen] = useState(false);
  const line = s.lineup!, name = s.names[d] ?? d, st = s.stats[d], mine = d === current;
  const marks = s.tryout.map((t) => s.cells[d]?.[t] ?? "missing"), right = marks.filter((k) => k === "pass").length;
  return (
    <li className={mine || on ? "" : "off"}>
      <div className="cut-row">
        {onToggle ? <label className="switch on-accent"><input type="checkbox" checked={on} onChange={(e) => onToggle(e.target.checked)} aria-label={`${name} goes on to the final`} /><span className="track" aria-hidden="true" /></label> : <span />}
        <span className="wm-name"><Logo name={name} size={28} /><b>{name}</b></span>
        <span className="cut-marks" role="img" aria-label={`${right} of ${marks.length} right`}>{marks.map((k, i) => <Mark key={i} kind={k} size={20} />)}</span>
        <span className="cut-why">{mine ? "Your model now. It always goes on." : s.out[d] ?? `Got ${right} of ${marks.length} right`}</span>
        <span className="wm-meta">{secs(st?.median_ms)}<br />{usd(st?.cost ?? 0, 3)}</span>
        {mine ? <span /> : <button className="cut-more" aria-expanded={open} aria-label={`What ${name} answered`} onClick={() => setOpen(!open)}><Icon name="chev" /></button>}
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
      <div><span>{who} <i>· {(OUTCOME[kind] ?? kind).toLowerCase()}</i></span>
        <pre>{cell?.calls?.length ? cell.calls.map((c) => callText(c.name, c.arguments)).join("\n") : cell?.answer || "(no answer)"}</pre>
        {kind !== "pass" && cell?.detail && <small>{cell.detail.replace(/^[^:\s]+: /, "")}</small>}</div></div>
  );
}
