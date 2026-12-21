import { useEffect, useMemo, useState } from "react";
import { api, type Call, type Draft, type DraftCase, type Frontier, type Preview } from "../api";
import { Bar, Icon, Spinner } from "../ui";

type Props = { root: string; call: Call; onSaved: (workload: string) => void };

export default function Tests({ root, call, onSaved }: Props) {
  const id = call.id;
  const [preview, setPreview] = useState<Preview | null>(null);
  const [showSent, setShowSent] = useState(false);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [frontier, setFrontier] = useState<Frontier[]>([]);
  const [current, setCurrent] = useState("");
  const [perDay, setPerDay] = useState(1000);

  useEffect(() => {
    api<Preview>("/api/tests/preview", { path: root, call: id }).then(setPreview).catch((e) => setError(e.message));
    api<Frontier[]>("/api/frontier-models").then((list) => {
      setFrontier(list);
      const seen = call.workload.call.model.value.toLowerCase().split(" or ");
      const guess = list.find((m) => seen.some((s) => m.model.toLowerCase().endsWith(s)));
      if (guess) setCurrent(guess.model);
    }).catch(() => undefined);
  }, [root, id, call]);

  const run = async () => {
    setBusy(true); setError(null);
    try { setDraft(await api<Draft>("/api/tests/draft", { path: root, call: id })); }
    catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  };

  const save = async () => {
    const cur = frontier.find((m) => m.model === current);
    if (!draft || !cur) return;
    setBusy(true); setError(null);
    try {
      await api("/api/tests/save", { path: root, workload: id, draft, calls_per_day: perDay,
        current: { model: cur.model, name: cur.name, input_per_mtok: cur.input_per_mtok, output_per_mtok: cur.output_per_mtok } });
      onSaved(id);
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  };

  const setCase = (i: number, c: DraftCase | null) => setDraft((d) => d && ({
    ...d, cases: c ? d.cases.map((x, j) => (j === i ? c : x)) : d.cases.filter((_, j) => j !== i) }));

  return (
    <>
      <Bar crumb={<><span>Tests</span><Icon name="chev" size={12} /><b>{id}</b></>}>
        {draft && <button className="btn accent" onClick={save} disabled={busy || !current || draft.cases.length === 0}><Icon name="check" />Approve {draft.cases.length} tests</button>}
      </Bar>
      <div className="content">
        <section className="intro"><div className="stack">
          <h1>{draft ? draft.summary : "Tests for this job"}</h1>
          <p className="lede">{draft ? "Edit anything and remove what does not fit. Answers are checked by fixed rules, never by a model."
            : "A frontier model reads this call's code and drafts 12 to 20 tests: the common case, edge cases, and the mistakes that would hurt."}</p>
        </div></section>
        {error && <p className="error" role="alert">{error}</p>}

        {!draft && preview && (
          <section className="panel">
            <div className="ph"><div className="stack"><h2>Before anything is sent</h2><p>Review what leaves this machine, then draft.</p></div><Icon name="lock" /></div>
            <div className="pb stack" style={{ gap: 16 }}>
              {call.agent && <div className="callout warn"><Icon name="warn" /><span>This call is an agent loop, so the tests will check single steps of it.</span></div>}
              <dl className="dl">
                <dt>Sent to</dt><dd>{preview.destination} · {preview.model}</dd>
                <dt>Key</dt><dd className="mono">OPENROUTER_API_KEY</dd>
                <dt>Files</dt><dd className="mono">{preview.files.join(", ")}</dd>
                <dt>Size</dt><dd>{preview.characters.toLocaleString()} characters, about {Math.ceil(preview.characters / 4).toLocaleString()} tokens</dd>
              </dl>
              {showSent && preview.messages.map((m) => (
                <div key={m.role} className="stack" style={{ gap: 6 }}><span className="small muted">{m.role}</span><pre className="answer">{m.content}</pre></div>
              ))}
            </div>
            <div className="pf">
              <button className="btn quiet" onClick={() => setShowSent((s) => !s)}>{showSent ? "Hide" : "Show"} exactly what is sent</button>
              <button className="btn accent" onClick={run} disabled={busy}>{busy ? <><Spinner />Drafting, about a minute</> : <><Icon name="spark" />Send and draft tests</>}</button>
            </div>
          </section>
        )}

        {draft && (
          <>
            <div className="grid3">
              <section className="panel">
                <div className="ph"><div className="stack"><h2>The job</h2><p>What every answer must get right.</p></div></div>
                <div className="pb stack" style={{ gap: 12 }}>
                  <div className="row" style={{ gap: 6 }}>
                    {draft.json_output && <span className="badge ink">JSON answer</span>}
                    {draft.critical.map((c) => <span key={c} className="badge bad">Never {c.replaceAll("_", " ")}</span>)}
                  </div>
                  <details>
                    <summary className="small muted" style={{ cursor: "pointer" }}>The prompt the tests send</summary>
                    <div className="stack" style={{ gap: 8, marginTop: 12 }}>
                      <label className="small muted" htmlFor="sys">System</label>
                      <textarea id="sys" className="field" rows={4} value={draft.system} onChange={(e) => setDraft({ ...draft, system: e.target.value })} />
                      <label className="small muted" htmlFor="usr">User, with {"{placeholders}"} for inputs</label>
                      <textarea id="usr" className="field" rows={4} value={draft.user} onChange={(e) => setDraft({ ...draft, user: e.target.value })} />
                    </div>
                  </details>
                </div>
              </section>
              <section className="panel">
                <div className="ph"><div className="stack"><h2>Baseline</h2><p>Your current model, run on the same tests.</p></div></div>
                <div className="pb stack" style={{ gap: 12 }}>
                  <label className="stack" style={{ gap: 6 }}><span className="small muted">Model on OpenRouter (the code shows <span className="mono">{call.workload.call.model.value}</span>)</span>
                    <select className="field" value={current} onChange={(e) => setCurrent(e.target.value)}>
                      <option value="">Choose a model</option>
                      {frontier.map((m) => <option key={m.model} value={m.model}>{m.name} · ${m.input_per_mtok.toFixed(2)} in, ${m.output_per_mtok.toFixed(2)} out per M</option>)}
                    </select></label>
                  <label className="stack" style={{ gap: 6 }}><span className="small muted">Calls per day, for monthly cost</span>
                    <input className="field" type="number" min={1} value={perDay} onChange={(e) => setPerDay(Number(e.target.value))} /></label>
                </div>
              </section>
            </div>

            <section className="panel">
              <div className="ph"><div className="stack"><h2>{draft.cases.length} tests</h2><TagSummary cases={draft.cases} /></div>
                <button className="btn ghost" onClick={() => setDraft({ ...draft, cases: [...draft.cases, {
                  id: `case-${draft.cases.length + 1}`, tags: [], why: "", critical: false,
                  input: Object.fromEntries(draft.inputs.map((k) => [k, ""])), expect: {} }] })}><Icon name="plus" size={14} />Add a test</button></div>
              <div className="scroll">
                <table className="t">
                  <thead><tr><th style={{ width: "17%" }}>Test</th><th style={{ width: "30%" }}>Input</th><th style={{ width: "25%" }}>Right answer</th><th>Why it matters</th><th>Critical</th><th></th></tr></thead>
                  <tbody>{draft.cases.map((c, i) => <CaseRow key={i} c={c} onChange={(x) => setCase(i, x)} />)}</tbody>
                </table>
              </div>
              <div className="pf"><span className="small muted">Saved under <span className="mono">.observatory/</span> in your project.</span>
                <button className="btn accent" onClick={save} disabled={busy || !current || draft.cases.length === 0}>Approve {draft.cases.length} tests<Icon name="arrow" /></button></div>
            </section>
          </>
        )}
      </div>
    </>
  );
}

function TagSummary({ cases }: { cases: DraftCase[] }) {
  const counts = useMemo(() => {
    const m = new Map<string, number>();
    cases.forEach((c) => (c.tags.length ? c.tags : ["untagged"]).forEach((t) => m.set(t, (m.get(t) ?? 0) + 1)));
    return [...m.entries()].sort((a, b) => b[1] - a[1]);
  }, [cases]);
  return <span className="row" style={{ gap: 6, marginTop: 6 }}>{counts.map(([t, n]) => <span key={t} className="badge">{t} <span className="faint">{n}</span></span>)}</span>;
}

function JsonCell({ value, onChange, label }: { value: unknown; onChange: (v: never) => void; label: string }) {
  const [text, setText] = useState(JSON.stringify(value, null, 1));
  const [bad, setBad] = useState(false);
  return (
    <textarea aria-label={label} className="field" rows={Math.min(8, text.split("\n").length + 1)} style={{ width: "100%", borderColor: bad ? "var(--bad)" : undefined }}
      value={text} onChange={(e) => {
        setText(e.target.value);
        try { onChange(JSON.parse(e.target.value) as never); setBad(false); } catch { setBad(true); }
      }} />
  );
}

function CaseRow({ c, onChange }: { c: DraftCase; onChange: (c: DraftCase | null) => void }) {
  return (
    <tr>
      <td className="top">
        <input aria-label="Test id" className="field" style={{ width: "100%", fontWeight: 500 }} value={c.id} onChange={(e) => onChange({ ...c, id: e.target.value })} />
        <input aria-label="Tags" className="field small" style={{ width: "100%", marginTop: 6 }} value={c.tags.join(", ")} placeholder="tags"
          onChange={(e) => onChange({ ...c, tags: e.target.value.split(",").map((t) => t.trim()).filter(Boolean) })} />
      </td>
      <td className="top"><JsonCell label={`Input for ${c.id}`} value={c.input} onChange={(v) => onChange({ ...c, input: v })} /></td>
      <td className="top"><JsonCell label={`Right answer for ${c.id}`} value={c.expect} onChange={(v) => onChange({ ...c, expect: v })} /></td>
      <td className="top"><textarea aria-label={`Why ${c.id} matters`} className="field" rows={3} style={{ width: "100%", fontFamily: "var(--sans)", fontSize: 13.5 }} value={c.why ?? ""}
        onChange={(e) => onChange({ ...c, why: e.target.value })} /></td>
      <td className="top"><input type="checkbox" aria-label={`${c.id} is critical`} checked={c.critical} style={{ width: 18, height: 18, marginTop: 12 }}
        onChange={(e) => onChange({ ...c, critical: e.target.checked })} /></td>
      <td className="top"><button className="btn quiet" aria-label={`Remove ${c.id}`} onClick={() => onChange(null)} style={{ marginTop: 2 }}><Icon name="x" size={14} /></button></td>
    </tr>
  );
}
