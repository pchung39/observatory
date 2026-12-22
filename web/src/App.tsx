import { useEffect, useState } from "react";
import { api, type Call, type Scan } from "./api";
import Assessment from "./pages/Assessment";
import Models from "./pages/Models";
import Project from "./pages/Project";
import Run from "./pages/Run";
import Tests from "./pages/Tests";
import { Sidebar } from "./ui";

export default function App() {
  const link = new URLSearchParams(window.location.search);
  const [step, setStep] = useState(link.get("run") ? 4 : 0);
  const [reached, setReached] = useState(link.get("run") ? 4 : 0);
  const [scan, setScan] = useState<Scan | null>(null);
  const [call, setCall] = useState<Call | null>(null);
  const [workload, setWorkload] = useState<string | null>(null);
  const [runId, setRunId] = useState<string | null>(link.get("run"));
  const [demo, setDemo] = useState(false);
  useEffect(() => { api<{ demo: boolean }>("/api/mode").then((m) => setDemo(m.demo)).catch(() => undefined); }, []);

  const go = (n: number) => { setStep(n); setReached((r) => Math.max(r, n)); window.scrollTo(0, 0); };
  const root = scan?.root ?? link.get("path") ?? "";
  const project = root ? root.split("/").filter(Boolean).pop() ?? root : null;

  const steps = [
    { label: "Project", sub: scan ? `${scan.calls.length} AI call${scan.calls.length === 1 ? "" : "s"} found` : "Find the AI calls" },
    { label: "Tests", sub: workload ?? "Draft and approve" },
    { label: "Models", sub: "Pick open-weight models" },
    { label: "Run", sub: "Every test, every model" },
    { label: "Assessment", sub: runId ? "Verdict ready" : "What can switch" },
  ];

  return (
    <div className={`app ${demo ? "is-demo" : ""}`}>
      {demo && <div className="demo-pill" role="status"><b>Demo mode</b><span>Made-up tests, models and answers. Nothing is sent, nothing costs money.</span></div>}
      <Sidebar steps={steps} step={step} reached={reached} project={project} onStep={setStep} onHome={() => setStep(0)} />
      <div className="main fade" key={step}>
        {step === 0 && <Project scan={scan} onScan={(s) => { setScan(s); setCall(null); setReached(0); }}
          onChoose={(c) => { setCall(c); setWorkload(c.id); go(1); }}
          onSaved={(w) => { setWorkload(w); go(2); }} />}
        {step === 1 && call && <Tests root={root} call={call} onSaved={(w) => { setWorkload(w); go(2); }} />}
        {step === 2 && workload && <Models root={root} workload={workload} onUsed={() => go(3)} />}
        {step === 3 && workload && <Run root={root} workload={workload} onDone={(id) => { setRunId(id); go(4); }} />}
        {step === 4 && runId && <Assessment root={root} runId={runId} onGo={setStep} />}
      </div>
    </div>
  );
}
