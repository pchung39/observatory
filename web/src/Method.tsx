// "How this works": the method behind the picks and the grades, opened on demand in a side panel.
import { useEffect, useRef } from "react";
import type { Candidates } from "./api";
import { Icon, Mark } from "./ui";

type Considered = NonNullable<Candidates["considered"]>;

const RULES: { group: string; items: string[] }[] = [
  { group: "Can it do the job", items: ["Room for your inputs", "Long enough answers", "Reliable JSON, when you need it", "Tools, when you use them", "Reasoning, when the job needs it"] },
  { group: "Can you rely on it", items: ["A license that allows your use", "Open to download", "Not being retired", "Steady uptime", "Not compressed too far"] },
  { group: "Is it worth it", items: ["Cheaper than what you pay now", "Under your price limit", "A published price"] },
];

const ROLES = [
  { icon: "target", name: "Strongest", rule: "The highest score on an independent benchmark index, among the models that fit.", why: "If even this one fails your tests, keep your current model." },
  { icon: "scale", name: "Best value", rule: "The most benchmark score per dollar. Or, if a model already knew the answers but broke the format, that model again with the format enforced.", why: "Tests whether you need the strongest at all." },
  { icon: "coin", name: "Cheapest", rule: "The lowest cost above a minimum size for this kind of job, such as 7B parameters for extraction.", why: "Tests whether the job is easy enough for a small model." },
];

const CHECKS = ["The exact text", "Contains a phrase", "Matches a pattern", "A JSON field equals a value", "A JSON field is one of several values", "Valid JSON, or JSON in a set shape", "Stays under a length"];

const OUTCOMES: [string, string, string][] = [
  ["pass", "Right", "every check passed"],
  ["wrong", "Wrong", "a check failed"],
  ["format", "Wrong format", "the right value, in the wrong shape"],
  ["cutoff", "Cut off", "hit the length limit before finishing"],
  ["error", "No answer", "the call failed, after retries"],
];

const VERDICTS: [string, string, string][] = [
  ["good", "No problems found", "Right on every test your model gets right, no critical miss, and it answered every call. That is a reason to try it, not proof."],
  ["accent", "Matches on part", "The same, but only for some kinds of request (the tags on your tests), with no critical miss anywhere."],
  ["outline", "Falls short", "Anything less. Your current model stays."],
  ["outline", "No verdict", "Your own model failed most of the tests, so there was nothing sound to compare with."],
];

export default function Method({ open, onClose, considered, start }: { open: boolean; onClose: () => void; considered?: Considered | null; start?: "grading" }) {
  const panel = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const key = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", key);
    panel.current?.focus();
    if (start) document.getElementById(`method-${start}`)?.scrollIntoView();
    return () => window.removeEventListener("keydown", key);
  }, [open, onClose, start]);
  if (!open) return null;
  const c = considered;
  return (
    <div className="drawer-back" onClick={onClose}>
      <aside className="drawer" role="dialog" aria-modal="true" aria-label="How Observatory picks and grades" ref={panel} tabIndex={-1} onClick={(e) => e.stopPropagation()}>
        <div className="drawer-head">
          <span className="te-h">How this works</span>
          <button className="btn quiet" onClick={onClose} aria-label="Close"><Icon name="x" size={16} /></button>
        </div>
        <div className="drawer-body method">
          <header>
            <h1>How Observatory picks and grades</h1>
            <p className="lede">Fixed rules from start to finish. No model judges another model's answers, so the same answers always get the same grade.</p>
          </header>

          <ol className="m-flow" aria-label="The steps">
            {[["Every open model", c ? `${c.models}` : "All"], ["Ruled in", c ? `${c.fit}` : "Fit"], ["Picked", c ? `${c.picked}` : "3"], ["Your tests", "Same for all"], ["Verdict", "By rule"]].map(([k, v], i) => (
              <li key={k} className={i === 2 ? "on" : ""}><b>{v}</b><span>{k}</span></li>
            ))}
          </ol>

          <section>
            <h2><span className="m-n">1</span>Look at every open model</h2>
            <p>We read today's catalog of open-weight models and every host that serves them: price, how much text each takes in and gives back, features, license and uptime. The same model at two hosts counts as two options, because price and speed differ.</p>
          </section>

          <section>
            <h2><span className="m-n">2</span>Rule out what can't do this job</h2>
            <p>Each option must pass every check below. A model is out when none of its hosts pass, and we show the reason most of them failed.</p>
            <div className="m-rules">
              {RULES.map((g) => (
                <div key={g.group}><span className="te-h">{g.group}</span>
                  <ul>{g.items.map((r) => <li key={r}><Icon name="check" size={13} />{r}</li>)}</ul></div>
              ))}
            </div>
          </section>

          <section>
            <h2><span className="m-n">3</span>Pick three, each for its own reason</h2>
            <p>No blended score. Each pick tests a different idea, and they come from different model families, so one weak family can't sink all three.</p>
            <div className="m-roles">
              {ROLES.map((r) => (
                <div key={r.name} className="m-role">
                  <span className="row" style={{ gap: 8 }}><Icon name={r.icon} size={15} /><b>{r.name}</b></span>
                  <span className="small">{r.rule}</span>
                  <span className="small muted">{r.why}</span>
                </div>
              ))}
            </div>
            <p className="small muted">Each pick is pinned to one host, so the price and speed you see are what you would get.</p>
          </section>

          <section>
            <h2><span className="m-n">4</span>Run the same tests on every model</h2>
            <p>Your current model and the three picks get the same tests with your app's own prompt, settings and length limit, read from your code. If any of it can't be read, we say so. Every request, answer and timing is saved, failed calls included, so any grade can be checked by hand.</p>
          </section>

          <section id="method-grading">
            <h2><span className="m-n">5</span>Grade each answer by fixed checks</h2>
            <p>Each test carries the checks a right answer must pass. A program applies them, the same way every time, after reading the answer the way your app does.</p>
            <div className="m-example">
              <span className="te-h">Example test</span>
              <div className="m-ex-row"><span className="muted small">Expected</span><code>{'{"answer": "REF-1042"}'}</code></div>
              <div className="m-ex-row"><span className="muted small">Model said</span><code>{'{"answer": "REF-1024"}'}</code></div>
              <div className="m-ex-checks">
                <span className="ok"><Icon name="check" size={13} />Valid JSON</span>
                <span className="bad"><Icon name="x" size={13} />answer equals REF-1042</span>
                <span className="m-ex-end"><Mark kind="wrong" /></span><b className="small">Wrong</b>
              </div>
            </div>
            <div className="m-two">
              <div><span className="te-h">Checks a test can use</span><ul className="m-list">{CHECKS.map((x) => <li key={x}>{x}</li>)}</ul></div>
              <div><span className="te-h">Each answer comes out as</span>
                <ul className="m-list out">{OUTCOMES.map(([k, w, d]) => <li key={k}><Mark kind={k} size={18} /><span><b>{w}</b> <span className="muted">{d}</span></span></li>)}</ul></div>
            </div>
            <div className="callout plain"><span className="crit-pin" style={{ position: "static", flex: "none", marginTop: 7 }} /><span><b>Critical tests</b> are the mistakes you can't afford. One miss there, and a model can't take over any part of the job.</span></div>
          </section>

          <section>
            <h2><span className="m-n">6</span>Compare with your model, not with perfect</h2>
            <p>A test your current model also fails doesn't count against an open model. What matters is whether it gets right what yours gets right.</p>
            <div className="m-verdicts">
              {VERDICTS.map(([tone, name, rule]) => <div key={name}><span className={`badge ${tone}`}>{name}</span><span className="small">{rule}</span></div>)}
            </div>
            <p className="small muted">Cost comes from each host's published prices and the tokens each answer used, at your calls per day. Speed is the typical time to a full answer, measured from this machine.</p>
          </section>

          <section>
            <h2><span className="m-n">7</span>What it can't tell you</h2>
            <ul className="m-list">
              <li>With fewer than 30 tests, a run can spot problems but can't rule them out.</li>
              <li>A grade is only as good as the expected answer. If your own model fails a test, check the test first.</li>
              <li>Real traffic is messier than any test set. Move a small share first and keep comparing.</li>
            </ul>
          </section>
        </div>
      </aside>
    </div>
  );
}
