import { useEffect, useMemo, useState } from "react";
import { api, type Call, type Draft, type DraftCase, type Frontier, type Preview } from "../api";
import { Icon, Spinner } from "../ui";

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
      <header className="head">
        <div className="stack">
          <span className="kicker">Tests for <b>{id}</b></span>
          <h1>{draft ? draft.summary : "Tests that show whether a cheaper model can do this job."}</h1>
          <p className="lede">{draft ? "Edit anything, remove what does not fit. Answers are checked by fixed rules, never by a model."
            : "A frontier model reads this call's code and drafts 12 to 20 tests: the common case, edge cases, and the mistakes that would hurt."}</p>
        </div>
      </header>
      {error && <p className="error" role="alert" style={{ paddingBottom: 24 }}>{error}</p>}

      {!draft && preview && (
        <section className="sec">
          <div className="sl"><b>Before sending</b>Nothing has left this machine yet.</div>
          <div className="stack" style={{ gap: 24 }}>
            {call.agent && <p className="note warn">This call is an agent loop, so the tests will check single steps of it.</p>}
            <dl className="dl">
              <dt>Sent to</dt><dd>{preview.destination}, model {preview.model}</dd>
              <dt>Key</dt><dd className="mono">OPENROUTER_API_KEY</dd>
              <dt>Files</dt><dd className="mono">{preview.files.join(", ")}</dd>
              <dt>Size</dt><dd>{preview.characters.toLocaleString()} characters, about {Math.ceil(preview.characters / 4).toLocaleString()} tokens</dd>
            </dl>
            <div className="row">
              <button className="btn" onClick={run} disabled={busy}>{busy ? <><Spinner />Drafting, about a minute</> : <>Send and draft tests<Icon name="arrow" /></>}</button>
              <button className="btn link" onClick={() => setShowSent((s) => !s)}>{showSent ? "Hide" : "Show"} exactly what is sent</button>
            </div>
            {showSent && preview.messages.map((m) => (
              <div key={m.role} className="stack" style={{ gap: 6 }}><span className="small muted">{m.role}</span><pre className="answer">{m.content}</pre></div>
            ))}
          </div>
        </section>
      )}

      {draft && (
        <>
          <section className="sec">
            <div className="sl"><b>The job</b>What every test checks against.</div>
            <div className="stack" style={{ gap: 18 }}>
              <div className="row" style={{ gap: 16 }}>
                {draft.json_output && <span className="tag">JSON answer</span>}
                {draft.critical.map((c) => <span key={c} className="tag bad">Never {c.replaceAll("_", " ")}</span>)}
              </div>
              <details>
                <summary className="small muted" style={{ cursor: "pointer" }}>The prompt the tests send</summary>
                <div className="stack" style={{ gap: 8, marginTop: 14 }}>
                  <label className="small muted" htmlFor="sys">System</label>
                  <textarea id="sys" className="field" rows={4} value={draft.system} onChange={(e) => setDraft({ ...draft, system: e.target.value })} />
                  <label className="small muted" htmlFor="usr">User, with {"{placeholders}"} for inputs</label>
                  <textarea id="usr" className="field" rows={4} value={draft.user} onChange={(e) => setDraft({ ...draft, user: e.target.value })} />
                </div>
              </details>
            </div>
          </section>

          <section className="sec">
            <div className="sl"><b>{draft.cases.length} tests</b><TagSummary cases={draft.cases} /></div>
            <div className="stack">
              <div className="scroll">
                <table className="t">
                  <thead><tr><th style={{ width: "17%" }}>Test</th><th style={{ width: "30%" }}>Input</th><th style={{ width: "25%" }}>Right answer</th><th>Why it matters</th><th>Critical</th><th></th></tr></thead>
                  <tbody>{draft.cases.map((c, i) => <CaseRow key={i} c={c} onChange={(x) => setCase(i, x)} />)}</tbody>
                </table>
              </div>
              <div><button className="btn link" onClick={() => setDraft({ ...draft, cases: [...draft.cases, {
                id: `case-${draft.cases.length + 1}`, tags: [], why: "", critical: false,
                input: Object.fromEntries(draft.inputs.map((k) => [k, ""])), expect: {} }] })}><Icon name="plus" size={14} />Add a test</button></div>
            </div>
          </section>

          <section className="sec">
            <div className="sl"><b>Your current model</b>The baseline every open-weight model is compared with.</div>
            <div className="stack" style={{ gap: 20 }}>
              <p className="small muted">The code shows <span className="mono" style={{ color: "var(--ink)" }}>{call.workload.call.model.value}</span>. Pick its OpenRouter entry.</p>
              <div className="row" style={{ alignItems: "flex-end" }}>
                <label className="stack" style={{ gap: 6, flex: "1 1 320px" }}><span className="small muted">Model</span>
                  <select className="field" value={current} onChange={(e) => setCurrent(e.target.value)}>
                    <option value="">Choose a model</option>
                    {frontier.map((m) => <option key={m.model} value={m.model}>{m.name} · ${m.input_per_mtok.toFixed(2)} in, ${m.output_per_mtok.toFixed(2)} out per M</option>)}
                  </select></label>
                <label className="stack" style={{ gap: 6 }}><span className="small muted">Calls per day</span>
                  <input className="field" type="number" min={1} style={{ width: 140 }} value={perDay} onChange={(e) => setPerDay(Number(e.target.value))} /></label>
              </div>
            </div>
          </section>

          <section className="sec">
            <div />
            <div className="row between">
              <span className="small muted">Saved under <span className="mono">.observatory/</span> in your project.</span>
              <button className="btn" onClick={save} disabled={busy || !current || draft.cases.length === 0}>Approve {draft.cases.length} tests<Icon name="arrow" /></button>
            </div>
          </section>
        </>
      )}
    </>
  );
}

function TagSummary({ cases }: { cases: DraftCase[] }) {
  const counts = useMemo(() => {
    const m = new Map<string, number>();
    cases.forEach((c) => (c.tags.length ? c.tags : ["untagged"]).forEach((t) => m.set(t, (m.get(t) ?? 0) + 1)));
    return [...m.entries()].sort((a, b) => b[1] - a[1]);
  }, [cases]);
  return <span className="stack" style={{ gap: 2, marginTop: 8 }}>{counts.map(([t, n]) => <span key={t}>{t} <span className="faint">{n}</span></span>)}</span>;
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
      <td>
        <input aria-label="Test id" className="field" style={{ width: "100%", fontWeight: 500 }} value={c.id} onChange={(e) => onChange({ ...c, id: e.target.value })} />
        <input aria-label="Tags" className="field small" style={{ width: "100%", marginTop: 6 }} value={c.tags.join(", ")} placeholder="tags"
          onChange={(e) => onChange({ ...c, tags: e.target.value.split(",").map((t) => t.trim()).filter(Boolean) })} />
      </td>
      <td><JsonCell label={`Input for ${c.id}`} value={c.input} onChange={(v) => onChange({ ...c, input: v })} /></td>
      <td><JsonCell label={`Right answer for ${c.id}`} value={c.expect} onChange={(v) => onChange({ ...c, expect: v })} /></td>
      <td><textarea aria-label={`Why ${c.id} matters`} className="field" rows={3} style={{ width: "100%", fontFamily: "var(--sans)", fontSize: 13.5 }} value={c.why ?? ""}
        onChange={(e) => onChange({ ...c, why: e.target.value })} /></td>
      <td><input type="checkbox" aria-label={`${c.id} is critical`} checked={c.critical} style={{ width: 18, height: 18, marginTop: 12 }}
        onChange={(e) => onChange({ ...c, critical: e.target.checked })} /></td>
      <td><button className="btn link" aria-label={`Remove ${c.id}`} onClick={() => onChange(null)} style={{ marginTop: 6 }}><Icon name="x" size={14} /></button></td>
    </tr>
  );
}
