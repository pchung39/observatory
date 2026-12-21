// Shared pieces: the logo, the sidebar, the page bar, icons and the marks for right and wrong.

import type { ReactNode } from "react";

export function LogoMark({ size = 40 }: { size?: number }) {
  return (
    <svg width={size * 1.6} height={size} viewBox="0 0 96 60" fill="none" aria-hidden="true">
      {[30, 40, 50, 60].map((cx) => <circle key={cx} cx={cx} cy="30" r="24" stroke="currentColor" strokeWidth="3.2" />)}
      <circle cx="59" cy="30" r="5.5" fill="currentColor" />
    </svg>
  );
}

export type NavStep = { label: string; sub: string };

export function Sidebar({ steps, step, reached, project, onStep, onHome }: {
  steps: NavStep[]; step: number; reached: number; project: string | null; onStep: (n: number) => void; onHome: () => void;
}) {
  return (
    <aside className="side">
      <button className="logo" onClick={onHome} aria-label="Observatory, back to the start"><LogoMark size={20} /><span>Observatory</span></button>
      {project && <div className="side-proj"><span className="k">Project</span><span className="v">{project}</span></div>}
      <nav className="nav" aria-label="Steps">
        <span className="nav-h">Steps</span>
        {steps.map((s, i) => {
          const state = i === step ? "on" : i < reached || (i < step) ? "done" : "";
          return (
            <button key={s.label} className={`ni ${state}`} disabled={i > reached} onClick={() => onStep(i)}
              aria-current={i === step ? "step" : undefined} aria-label={`Step ${i + 1}: ${s.label}`}>
              <span className="n">{state === "done" ? <Icon name="check" size={13} /> : i + 1}</span>
              <span style={{ minWidth: 0, display: "flex", flexDirection: "column" }}><span className="l">{s.label}</span><span className="s">{s.sub}</span></span>
            </button>
          );
        })}
      </nav>
      <div className="side-foot"><Icon name="lock" size={14} /><span>Runs on this machine. Nothing is sent without your approval.</span></div>
    </aside>
  );
}

/** The sticky bar at the top of every page: where you are, and the one main action. */
export function Bar({ crumb, children }: { crumb: ReactNode; children?: ReactNode }) {
  return <div className="bar"><div className="crumb">{crumb}</div><div className="row" style={{ flexWrap: "nowrap" }}>{children}</div></div>;
}

const PATHS: Record<string, ReactNode> = {
  arrow: <path d="M4 10h12M11 5l5 5-5 5" />,
  check: <path d="M4 10.5l4 4 8-9" />,
  x: <path d="M5 5l10 10M15 5L5 15" />,
  plus: <path d="M10 4v12M4 10h12" />,
  lock: <><rect x="4" y="9" width="12" height="8" rx="2" /><path d="M7 9V6.5a3 3 0 016 0V9" /></>,
  folder: <path d="M2.5 5.5A1.5 1.5 0 014 4h4l2 2h6a1.5 1.5 0 011.5 1.5v7A1.5 1.5 0 0116 16H4a1.5 1.5 0 01-1.5-1.5z" />,
  warn: <path d="M10 3l8 14H2zM10 8v4M10 14.5v.5" />,
  info: <><circle cx="10" cy="10" r="7.5" /><path d="M10 9v5M10 6.5v.5" /></>,
  chev: <path d="M8 5l5 5-5 5" />,
  spark: <path d="M10 2.5l1.6 4.6 4.9 1.4-4.9 1.4L10 14.5l-1.6-4.6L3.5 8.5l4.9-1.4z" />,
  refresh: <path d="M16 10a6 6 0 11-1.8-4.3M16 3.5v3.2h-3.2" />,
};

export function Icon({ name, size = 16 }: { name: string; size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round"
      strokeLinejoin="round" aria-hidden="true">{PATHS[name]}</svg>
  );
}

const PROVIDERS: Record<string, string> = { openai: "#111111", anthropic: "#c8643b", openrouter: "#2448f0", mistral: "#e0661a", google: "#3a7bd5" };
export function Provider({ name }: { name: string }) {
  const key = Object.keys(PROVIDERS).find((k) => name.toLowerCase().includes(k));
  return <span className="prov"><i style={{ background: key ? PROVIDERS[key] : "#8a8a86" }}>{name.slice(0, 1).toUpperCase()}</i>{name}</span>;
}

/** How sure discovery is of a fact: seen in the code, inferred from it, or unknown. */
export function Sure({ status }: { status: string }) {
  const label = status === "observed" ? "seen in code" : status;
  return (
    <svg width="9" height="9" viewBox="0 0 10 10" role="img" aria-label={label} style={{ flex: "none" }}>
      {status === "observed" ? <circle cx="5" cy="5" r="4" fill="currentColor" />
        : status === "inferred" ? <circle cx="5" cy="5" r="3.3" fill="none" stroke="currentColor" strokeWidth="1.4" />
          : <path d="M1.5 5h7" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />}
    </svg>
  );
}

export function Mark({ kind, size = 11 }: { kind: string; size?: number }) {
  if (kind === "pass") return <svg width={size} height={size} viewBox="0 0 12 12" aria-hidden="true"><circle cx="6" cy="6" r="5" fill="#111" /></svg>;
  if (kind === "format") return <svg width={size} height={size} viewBox="0 0 12 12" aria-hidden="true"><circle cx="6" cy="6" r="4.2" fill="none" stroke="#9a5800" strokeWidth="1.6" /></svg>;
  if (kind === "error" || kind === "missing") return <svg width={size} height={size} viewBox="0 0 12 12" aria-hidden="true"><path d="M2 6h8" stroke="#a6a6a1" strokeWidth="2" strokeLinecap="round" /></svg>;
  return <svg width={size} height={size} viewBox="0 0 12 12" aria-hidden="true"><path d="M2.5 2.5l7 7M9.5 2.5l-7 7" stroke="#c0361d" strokeWidth="1.8" strokeLinecap="round" /></svg>;
}

export function Spinner() { return <span className="spinner" aria-hidden="true" />; }

export function Legend() {
  return (
    <div className="row small muted" style={{ gap: 14 }}>
      <span className="row" style={{ gap: 6 }}><Mark kind="pass" />Right</span>
      <span className="row" style={{ gap: 6 }}><Mark kind="fail" />Wrong</span>
      <span className="row" style={{ gap: 6 }}><Mark kind="format" />Format only</span>
      <span className="row" style={{ gap: 6 }}><Mark kind="error" />No answer</span>
    </div>
  );
}
