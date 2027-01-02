import { useEffect, useRef, useState } from "react";
import { api, type Call, type Recent, type Scan } from "./api";
import Assessment from "./pages/Assessment";
import Entry from "./pages/Entry";
import Models from "./pages/Models";
import Project from "./pages/Project";
import Run from "./pages/Run";
import Tests, { type Left } from "./pages/Tests";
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
  const [aim, setAim] = useState(false); // the Tests page opens on the current model, to change it
  const left = useRef<Record<string, Left>>({}); // tests being written, by project and call, so leaving the page doesn't lose them
  useEffect(() => { api<{ demo: boolean }>("/api/mode").then((m) => setDemo(m.demo)).catch(() => undefined); }, []);

  const go = (n: number) => { setStep(n); setReached((r) => Math.max(r, n)); window.scrollTo(0, 0); };
  const work = (w: string) => { setWorkload(w); setLive(null); };
  const open = (s: Scan, left?: Recent) => { // a project from the list goes on where it was left
    setScan(s); setCall(s.calls.find((c) => c.id === left?.workload) ?? null); setReached(0); setWorkload(left?.workload ?? null); setLive(null); setRunId(null);
    if (left?.stage === "results") { setRunId(left.run_id); go(4); }
    else if (left?.stage === "running" || left?.stage === "choose") { setLive(left.run_id); go(3); }
  };
  const visit = (n: number) => { setAim(false); setStep(n === 1 && !call ? 0 : n); }; // tests are written for a call, so choose one first
  const swap = () => { // change the current model of the call that is running
    const c = scan?.calls.find((x) => x.id === workload);
    if (c) { setCall(c); setAim(true); } else setAim(false);
    setStep(c ? 1 : 0); window.scrollTo(0, 0);
  };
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
          onChoose={(c) => { setAim(false); setCall(c); work(c.id); go(1); }}
          onSaved={(c) => { setCall(c); work(c.id); go(2); }} />}
        {step === 1 && call && <Tests key={`${root}:${call.id}`} root={root} call={call} demo={demo} aim={aim} left={left.current[`${root}:${call.id}`]}
          onLeft={(x) => { if (x) left.current[`${root}:${call.id}`] = x; else delete left.current[`${root}:${call.id}`]; }}
          onSaved={(project) => { setScan((s) => s && { ...s, project }); work(call.id); go(2); }} onKeep={() => { if (workload !== call.id) work(call.id); go(2); }} />}
        {step === 2 && workload && <Models kind={kind} root={root} workload={workload} onUsed={() => { setLive(null); go(3); }} onOpen={(id) => { setLive(id); go(3); }} />}
        {step === 3 && workload && <Run kind={kind} root={root} workload={workload} runId={live} onStarted={setLive} onSwap={swap} onDone={(id) => { setLive(null); setRunId(id); go(4); }} />}
        {step === 4 && runId && <Assessment kind={kind} root={root} runId={runId} onGo={setStep} />}
      </div>
    </div>
  );
}
