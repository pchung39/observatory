import { useEffect, useMemo, useState } from "react";
import { api, type Call, type Draft, type DraftCase, type Frontier, type Preview } from "../api";
import { Icon, Spinner } from "../ui";

type Props = { root: string; call: Call; onSaved: (workload: string) => void };

export default function Tests({ root, call, onSaved }: Props) {
  const entry = call.id;
  const [preview, setPreview] = useState<Preview | null>(null);
  const [showSent, setShowSent] = useState(false);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [frontier, setFrontier] = useState<Frontier[]>([]);
  const [current, setCurrent] = useState("");
  const [perDay, setPerDay] = useState(1000);

  useEffect(() => {
    api<Preview>("/api/tests/preview", { path: root, call: entry }).then(setPreview).catch((e) => setError(e.message));
    api<Frontier[]>("/api/frontier-models").then((list) => {
      setFrontier(list);
      const seen = call.workload.call.model.value.toLowerCase();
      const guess = list.find((m) => m.model.toLowerCase().endsWith(seen) || m.model.toLowerCase().includes(seen));
      if (guess) setCurrent(guess.model);
    }).catch(() => undefined);
  }, [root, entry, call]);

  const run = async () => {
    setBusy(true); setError(null);
    try { setDraft(await api<Draft>("/api/tests/draft", { path: root, call: entry })); }
    catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  };

  const save = async () => {
    const cur = frontier.find((m) => m.model === current);
    if (!draft || !cur) return;
    setBusy(true); setError(null);
    try {
      await api("/api/tests/save", { path: root, workload: call.id, draft, calls_per_day: perDay,
        current: { model: cur.model, name: cur.name, input_per_mtok: cur.input_per_mtok, output_per_mtok: cur.output_per_mtok } });
      onSaved(call.id);
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  };

  const setCase = (i: number, c: DraftCase | null) => setDraft((d) => d && ({
    ...d, cases: c ? d.cases.map((x, j) => (j === i ? c : x)) : d.cases.filter((_, j) => j !== i) }));

  return (
    <main className="stack" style={{ gap: 32 }}>
      <section className="stack">
        <span className="eyebrow"><span className="pip" />Step 2 · Tests for {entry}</span>
        <h1 className="md">Tests that show whether a cheaper model can do this job.</h1>
        <p className="lede">A frontier model reads this call's code and drafts 12–20 tests: the common case, edge cases, and the
          mistakes that would hurt. You edit and approve them. Answers are then checked by fixed rules, never by a model.</p>
      </section>
      {error && <div className="error" role="alert">{error}</div>}

      {!draft && preview && (
        <section className="card stack fade" style={{ gap: 20 }}>
          <div className="row" style={{ gap: 10 }}><Icon name="lock" size={20} /><h2>Before anything leaves your machine</h2></div>
          {call.agent && <div className="banner warn"><Icon name="warn" size={18} /><div>This call is an agent loop, so the tests will check single steps of it.</div></div>}
          <dl className="kv">
            <dt>Sent to</dt><dd>{preview.destination}, model {preview.model}, with your OPENROUTER_API_KEY</dd>
            <dt>Files</dt><dd className="mono">{preview.files.join(", ")}</dd>
            <dt>Size</dt><dd>{preview.characters.toLocaleString()} characters (about {Math.ceil(preview.characters / 4).toLocaleString()} tokens)</dd>
          </dl>
          <div className="row">
            <button className="btn accent" onClick={run} disabled={busy}>{busy ? <><Spinner />Drafting, about a minute</> : <><Icon name="sparkle" />Send and draft tests</>}</button>
            <button className="btn ghost" onClick={() => setShowSent((s) => !s)}>{showSent ? "Hide" : "Show"} exactly what is sent</button>
          </div>
          {showSent && preview.messages.map((m) => (
            <div key={m.role} className="stack" style={{ gap: 6 }}><div className="label">{m.role}</div><pre className="answer">{m.content}</pre></div>
          ))}
        </section>
      )}

      {draft && (
        <>
          <section className="card stack">
            <div className="label">What this call does</div>
            <div style={{ fontFamily: "var(--display)", fontSize: 24, fontWeight: 600, letterSpacing: "-0.02em" }}>{draft.summary}</div>
            <div className="row" style={{ gap: 8 }}>
              {draft.json_output && <span className="chip ink">JSON answer</span>}
              {draft.critical.map((c) => <span key={c} className="chip bad">Never: {c.replaceAll("_", " ")}</span>)}
            </div>
            <details><summary className="label" style={{ cursor: "pointer" }}>Prompt the tests send</summary>
              <div className="stack" style={{ gap: 8, marginTop: 12 }}>
                <label className="label" htmlFor="sys">System</label>
                <textarea id="sys" className="field" rows={4} value={draft.system} onChange={(e) => setDraft({ ...draft, system: e.target.value })} />
                <label className="label" htmlFor="usr">User (use {"{placeholders}"} for inputs)</label>
                <textarea id="usr" className="field" rows={4} value={draft.user} onChange={(e) => setDraft({ ...draft, user: e.target.value })} />
              </div>
            </details>
          </section>

          <section className="card stack">
            <div className="row" style={{ justifyContent: "space-between" }}>
              <h2>{draft.cases.length} tests <span className="note">· edit anything, remove what does not fit</span></h2>
              <TagSummary cases={draft.cases} />
            </div>
            <div className="scroll">
              <table className="t">
                <thead><tr><th style={{ width: "16%" }}>Test</th><th style={{ width: "30%" }}>Input</th><th style={{ width: "24%" }}>Right answer</th><th>Why it matters</th><th style={{ width: 70 }}>Critical</th><th></th></tr></thead>
                <tbody>{draft.cases.map((c, i) => <CaseRow key={i} c={c} onChange={(x) => setCase(i, x)} />)}</tbody>
              </table>
            </div>
            <div><button className="btn ghost small" onClick={() => setDraft({ ...draft, cases: [...draft.cases, {
              id: `case-${draft.cases.length + 1}`, tags: [], why: "", critical: false,
              input: Object.fromEntries(draft.inputs.map((k) => [k, ""])), expect: {} }] })}><Icon name="plus" />Add a test</button></div>
          </section>

          <section className="card stack">
            <h2>Your current model</h2>
            <p className="note">The code shows <span className="mono">{call.workload.call.model.value}</span>. Pick its OpenRouter entry so it runs the same tests as the baseline.</p>
            <div className="row">
              <select className="field grow" value={current} onChange={(e) => setCurrent(e.target.value)} aria-label="Current model">
                <option value="">Choose a model…</option>
                {frontier.map((m) => <option key={m.model} value={m.model}>{m.name} · ${m.input_per_mtok.toFixed(2)} / ${m.output_per_mtok.toFixed(2)} per M tokens</option>)}
              </select>
              <label className="row" style={{ gap: 8 }}><span className="label">Calls per day</span>
                <input className="field" type="number" min={1} style={{ width: 130 }} value={perDay} onChange={(e) => setPerDay(Number(e.target.value))} /></label>
            </div>
            <div><button className="btn accent" onClick={save} disabled={busy || !current || draft.cases.length === 0}><Icon name="check" />Approve {draft.cases.length} tests<Icon name="arrow" /></button></div>
          </section>
        </>
      )}
    </main>
  );
}

function TagSummary({ cases }: { cases: DraftCase[] }) {
  const counts = useMemo(() => {
    const m = new Map<string, number>();
    cases.forEach((c) => (c.tags.length ? c.tags : ["untagged"]).forEach((t) => m.set(t, (m.get(t) ?? 0) + 1)));
    return [...m.entries()].sort((a, b) => b[1] - a[1]);
  }, [cases]);
  return <div className="row" style={{ gap: 6 }}>{counts.map(([t, n]) => <span key={t} className="chip accent">{t} · {n}</span>)}</div>;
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
        <input aria-label="Test id" className="field" style={{ width: "100%" }} value={c.id} onChange={(e) => onChange({ ...c, id: e.target.value })} />
        <input aria-label="Tags" className="field" style={{ width: "100%", marginTop: 6, fontSize: 12 }} value={c.tags.join(", ")}
          onChange={(e) => onChange({ ...c, tags: e.target.value.split(",").map((t) => t.trim()).filter(Boolean) })} placeholder="tags" />
      </td>
      <td><JsonCell label={`Input for ${c.id}`} value={c.input} onChange={(v) => onChange({ ...c, input: v })} /></td>
      <td><JsonCell label={`Right answer for ${c.id}`} value={c.expect} onChange={(v) => onChange({ ...c, expect: v })} /></td>
      <td><textarea aria-label={`Why ${c.id} matters`} className="field" rows={3} style={{ width: "100%", fontFamily: "var(--sans)" }} value={c.why ?? ""}
        onChange={(e) => onChange({ ...c, why: e.target.value })} /></td>
      <td><input type="checkbox" aria-label={`${c.id} is critical`} checked={c.critical} style={{ width: 20, height: 20 }}
        onChange={(e) => onChange({ ...c, critical: e.target.checked })} /></td>
      <td><button className="btn ghost small" aria-label={`Remove ${c.id}`} onClick={() => onChange(null)}><Icon name="x" size={14} /></button></td>
    </tr>
  );
}
