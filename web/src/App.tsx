import { useState } from "react";
import type { Call, Scan } from "./api";
import Assessment from "./pages/Assessment";
import Models from "./pages/Models";
import Project from "./pages/Project";
import Run from "./pages/Run";
import Tests from "./pages/Tests";

const STEPS = ["Project", "Tests", "Models", "Run", "Assessment"] as const;

export default function App() {
  const link = new URLSearchParams(window.location.search);
  const [step, setStep] = useState(link.get("run") ? 4 : 0);
  const [reached, setReached] = useState(link.get("run") ? 4 : 0);
  const [scan, setScan] = useState<Scan | null>(null);
  const [call, setCall] = useState<Call | null>(null);
  const [workload, setWorkload] = useState<string | null>(null);
  const [runId, setRunId] = useState<string | null>(link.get("run"));

  const go = (n: number) => { setStep(n); setReached((r) => Math.max(r, n)); window.scrollTo(0, 0); };
  const root = scan?.root ?? link.get("path") ?? "";

  return (
    <div className="shell">
      <header className="top">
        <div className="brand">OBSERVATORY</div>
        <nav className="steps" aria-label="Steps">
          {STEPS.map((s, i) => (
            <button key={s} className={`step ${i === step ? "on" : ""} ${i < reached ? "done" : ""}`}
              disabled={i > reached} onClick={() => setStep(i)} aria-current={i === step ? "step" : undefined}>
              {String(i + 1).padStart(2, "0")} · {s.toUpperCase()}
            </button>
          ))}
        </nav>
      </header>
      {step === 0 && <Project scan={scan} onScan={(s) => { setScan(s); setCall(null); setReached(0); }}
        onChoose={(c) => { setCall(c); setWorkload(c.workload.name); go(1); }}
        onSaved={(w) => { setWorkload(w); go(2); }} />}
      {step === 1 && call && <Tests root={root} call={call} onSaved={(w) => { setWorkload(w); go(2); }} />}
      {step === 2 && workload && <Models root={root} workload={workload} onUsed={() => go(3)} />}
      {step === 3 && workload && <Run root={root} workload={workload} onDone={(id) => { setRunId(id); go(4); }} />}
      {step === 4 && runId && <Assessment root={root} runId={runId} />}
    </div>
  );
}
