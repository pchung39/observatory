import { useEffect, useState, type FormEvent } from "react";
import { api, type Kind, type Recent, type Scan, type Start } from "../api";
import { Engraving } from "../Engraving";
import { Interlocked } from "../Interlocked";
import { DemoNote, GitHubMark, Icon, LogoMark, Spinner } from "../ui";

const STAGE: Record<Recent["stage"], string> = {
  calls: "", tests: "Tests ready", running: "Running now", choose: "Choose who goes on", results: "Results ready", stopped: "Run stopped early",
};
const calls = (n: number) => (n === 0 ? "No AI calls found" : `${n} AI call${n === 1 ? "" : "s"} found`);

const LINK = /^\s*(https?:|git@|www\.|github\.com)/i; // what is typed is a link, not a folder

/** "2 hours ago" or "yesterday" for a week, then the date. */
function ago(iso: string | null): string {
  const then = iso ? new Date(iso) : null;
  if (!then || Number.isNaN(then.getTime())) return "";
  const minutes = Math.round((Date.now() - then.getTime()) / 60_000);
  const midnight = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const days = Math.round((midnight(new Date()) - midnight(then)) / 86_400_000);
  const say = new Intl.RelativeTimeFormat("en", { numeric: "auto" });
  if (minutes < 1) return "just now";
  if (days < 1) return minutes < 60 ? say.format(-minutes, "minute") : say.format(-Math.round(minutes / 60), "hour");
  if (days < 7) return say.format(-days, "day");
  return then.toLocaleDateString("en", { month: "short", day: "numeric", ...(then.getFullYear() !== new Date().getFullYear() && { year: "numeric" }) });
}

const PICTURE: Record<string, Kind> = { "support-logs": "text" }; // logs are lines of text; the rest are fields being filled

const NEXT = [
  ["Find", "See each AI call and how your app uses it."],
  ["Test", "Approve 10 tests written for that call."],
  ["Compare", "See which models match and what they cost."],
];

/** The way in: open a project, or go back to one where you left it. */
export default function Entry({ demo, onOpen }: { demo: boolean; onOpen: (scan: Scan, left?: Recent) => void }) {
  const [source, setSource] = useState("");
  const [busy, setBusy] = useState<string | null>(null); // what is being opened
  const [error, setError] = useState<string | null>(null);
  const [offer, setOffer] = useState<Start | null>(null);
  useEffect(() => { api<Start>("/api/start").then(setOffer).catch(() => undefined); }, []);

  const open = async (from: string, left?: Recent) => {
    setBusy(from); setError(null);
    try { onOpen(await api<Scan>("/api/open", { source: from }), left); }
    catch (e) { setError(String((e as Error).message)); setBusy(null); }
  };
  const submit = (e: FormEvent) => { e.preventDefault(); if (source.trim()) open(source.trim()); };
  const end = (from: string) => (busy === from ? <Spinner /> : <Icon name="arrow" size={17} />);

  return (
    <div className="entry">
      <div className="en-desk">
        <header>
          <span className="en-logo"><LogoMark size={28} />Observatory<span>by Throughput</span></span>
          {demo && <DemoNote />}
        </header>
        <main>
          <h1>Start with your code<i>.</i></h1>
          <p className="en-lead">Observatory finds the AI calls in your project, then tests whether an open model can do the same job.</p>
          <label htmlFor="source">Your project</label>
          <form onSubmit={submit}>
            {LINK.test(source) ? <GitHubMark size={19} /> : <Icon name="folder" size={19} />}
            <input id="source" placeholder="Folder or GitHub link" value={source} onChange={(e) => setSource(e.target.value)}
              autoComplete="off" autoCapitalize="off" spellCheck={false} autoFocus />
            <button disabled={busy !== null}>{busy !== null && busy === source.trim() ? <><Spinner />Reading</> : "Open"}</button>
          </form>
          {error && <p className="en-error" role="alert">{error}</p>}

          {offer && offer.recent.length > 0 && <section>
            <h2>Recent</h2>
            <ul className="en-recent">{offer.recent.map((r) => (
              <li key={r.path}><button disabled={busy !== null} onClick={() => open(r.path, r)}>
                <span className="en-name"><b>{r.name}</b><small title={r.path}>{r.shown}</small></span>
                <span className="en-stage"><span className={r.stage === "choose" ? "you" : undefined}>{STAGE[r.stage] || calls(r.calls)}</span><small>{ago(r.opened)}</small></span>
                {end(r.path)}
              </button></li>))}</ul>
          </section>}

          {offer && offer.recent.length === 0 && offer.examples.length > 0 && <section>
            <h2>Or try an example</h2>
            <ul className="en-examples">{offer.examples.map((x) => (
              <li key={x.name}><button disabled={busy !== null} onClick={() => open(x.source)}>
                <span className={`en-picture ${PICTURE[x.name] ?? "data"}`}><Engraving kind={PICTURE[x.name] ?? "data"} id={x.name} strip /></span>
                <span className="en-name"><b>{x.name}</b><small>{x.about}</small></span>
                {end(x.source)}
              </button></li>))}</ul>
          </section>}
        </main>
        <footer>Runs on your machine. You see everything before it is sent.</footer>
      </div>
      <aside>
        <div className="en-art"><Interlocked /></div>
        <ol>{NEXT.map(([name, what], i) => <li key={name}><b>{i + 1}. {name}</b><span>{what}</span></li>)}</ol>
      </aside>
    </div>
  );
}
