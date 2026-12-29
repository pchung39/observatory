import { useEffect, useState } from "react";
import { api, type Call, type Recent, type Scan } from "./api";
import Assessment from "./pages/Assessment";
import Entry from "./pages/Entry";
import Models from "./pages/Models";
import Project from "./pages/Project";
import Run from "./pages/Run";
import Tests from "./pages/Tests";
import { Top } from "./ui";

const STEPS = ["Project", "Tests", "Models", "Run", "Assessment"];

export default function App() {
  const link = new URLSearchParams(window.location.search);
  const [step, setStep] = useState(link.get("run") ? 4 : 0);
  const [reached, setReached] = useState(link.get("run") ? 4 : 0);
  const [scan, setScan] = useState<Scan | null>(null);
  const [call, setCall] = useState<Call | null>(null);
  const [workload, setWorkload] = useState<string | null>(null);
  const [runId, setRunId] = useState<string | null>(link.get("run"));
  const [live, setLive] = useState<string | null>(null); // the run the Run page shows, so leaving the page doesn't lose it
  const [demo, setDemo] = useState(false);
  useEffect(() => { api<{ demo: boolean }>("/api/mode").then((m) => setDemo(m.demo)).catch(() => undefined); }, []);

  const go = (n: number) => { setStep(n); setReached((r) => Math.max(r, n)); window.scrollTo(0, 0); };
  const work = (w: string) => { setWorkload(w); setLive(null); };
  const open = (s: Scan, left?: Recent) => { // a project from the list goes on where it was left
    setScan(s); setCall(s.calls.find((c) => c.id === left?.workload) ?? null); setReached(0); setWorkload(left?.workload ?? null); setLive(null); setRunId(null);
    if (left?.stage === "results") { setRunId(left.run_id); go(4); }
    else if (left?.stage === "running" || left?.stage === "choose") { setLive(left.run_id); go(3); }
  };
  const visit = (n: number) => setStep(n === 1 && !call ? 0 : n); // tests are written for a call, so choose one first
  const leave = () => { setScan(null); setStep(0); };
  const root = scan?.root ?? link.get("path") ?? "";
  const project = root ? root.split("/").filter(Boolean).pop() ?? root : null;

  const kind = scan?.calls.find((c) => c.id === workload)?.kind ?? "data"; // each call keeps its drawing through every step
  const start = step === 0 && !scan; // the first page stands alone, without the steps

  if (start) return <Entry demo={demo} onOpen={open} />;

  return (
    <div className="app">
      <Top demo={demo} steps={STEPS} step={step} reached={reached} project={project} onStep={visit} onProject={leave} />
      <div className="main fade" key={step}>
        {step === 0 && scan && <Project scan={scan} chosen={call?.id ?? null}
          onChoose={(c) => { setCall(c); work(c.id); go(1); }}
          onSaved={(w) => { work(w); go(2); }} />}
        {step === 1 && call && <Tests root={root} call={call} demo={demo} onSaved={(w) => { work(w); go(2); }} />}
        {step === 2 && workload && <Models kind={kind} root={root} workload={workload} onUsed={() => { setLive(null); go(3); }} onOpen={(id) => { setLive(id); go(3); }} />}
        {step === 3 && workload && <Run kind={kind} root={root} workload={workload} runId={live} onStarted={setLive} onDone={(id) => { setLive(null); setRunId(id); go(4); }} />}
        {step === 4 && runId && <Assessment kind={kind} root={root} runId={runId} onGo={setStep} />}
      </div>
    </div>
  );
}
