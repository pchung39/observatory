// Shared pieces: the logo, the stepper, icons and the marks for right and wrong.

import type { ReactNode } from "react";

export function LogoMark({ size = 40 }: { size?: number }) {
  return (
    <svg width={size * 1.6} height={size} viewBox="0 0 96 60" fill="none" aria-hidden="true">
      {[30, 40, 50, 60].map((cx) => <circle key={cx} cx={cx} cy="30" r="24" stroke="currentColor" strokeWidth="3.2" />)}
      <circle cx="59" cy="30" r="5.5" fill="currentColor" />
    </svg>
  );
}

export function Logo({ onClick }: { onClick?: () => void }) {
  return (
    <button className="logo" onClick={onClick} aria-label="Observatory, back to the start">
      <LogoMark size={22} /><span>Observatory</span>
    </button>
  );
}

export function Stepper({ steps, step, reached, onStep }: { steps: readonly string[]; step: number; reached: number; onStep: (n: number) => void }) {
  return (
    <nav className="stepper" aria-label="Steps">
      <span className="st-count">{step + 1} of {steps.length}</span>
      {steps.map((s, i) => (
        <button key={s} className={`st ${i === step ? "on" : i <= reached ? "done" : ""}`} disabled={i > reached}
          onClick={() => onStep(i)} aria-current={i === step ? "step" : undefined}>
          <span className="n">0{i + 1}</span>{s}
        </button>
      ))}
    </nav>
  );
}

const PATHS: Record<string, ReactNode> = {
  arrow: <path d="M4 10h12M11 5l5 5-5 5" />,
  check: <path d="M4 10.5l4 4 8-9" />,
  x: <path d="M5 5l10 10M15 5L5 15" />,
  plus: <path d="M10 4v12M4 10h12" />,
};

export function Icon({ name, size = 16 }: { name: string; size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round"
      strokeLinejoin="round" aria-hidden="true">{PATHS[name]}</svg>
  );
}

/** How sure discovery is of a fact: seen in the code, inferred from it, or unknown. */
export function Sure({ status }: { status: string }) {
  const label = status === "observed" ? "seen in code" : status;
  return (
    <svg width="9" height="9" viewBox="0 0 10 10" role="img" aria-label={label}>
      {status === "observed" ? <circle cx="5" cy="5" r="4" fill="currentColor" />
        : status === "inferred" ? <circle cx="5" cy="5" r="3.3" fill="none" stroke="currentColor" strokeWidth="1.4" />
          : <path d="M1.5 5h7" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />}
    </svg>
  );
}

export function Mark({ kind, size = 11 }: { kind: string; size?: number }) {
  if (kind === "pass") return <svg width={size} height={size} viewBox="0 0 12 12" aria-hidden="true"><circle cx="6" cy="6" r="5" fill="#0e0e0e" /></svg>;
  if (kind === "format") return <svg width={size} height={size} viewBox="0 0 12 12" aria-hidden="true"><circle cx="6" cy="6" r="4.2" fill="none" stroke="#a25a00" strokeWidth="1.6" /></svg>;
  if (kind === "error" || kind === "missing") return <svg width={size} height={size} viewBox="0 0 12 12" aria-hidden="true"><path d="M2 6h8" stroke="#a9a9a4" strokeWidth="2" strokeLinecap="round" /></svg>;
  return <svg width={size} height={size} viewBox="0 0 12 12" aria-hidden="true"><path d="M2.5 2.5l7 7M9.5 2.5l-7 7" stroke="#c2381f" strokeWidth="1.8" strokeLinecap="round" /></svg>;
}

export function Spinner() { return <span className="spinner" aria-hidden="true" />; }

export function Legend({ vertical = false }: { vertical?: boolean }) {
  return (
    <div className={`${vertical ? "stack" : "row"} small muted`} style={{ gap: vertical ? 6 : 16 }}>
      <span className="row" style={{ gap: 6 }}><Mark kind="pass" />Right</span>
      <span className="row" style={{ gap: 6 }}><Mark kind="fail" />Wrong</span>
      <span className="row" style={{ gap: 6 }}><Mark kind="format" />Format only</span>
      <span className="row" style={{ gap: 6 }}><Mark kind="error" />No answer</span>
    </div>
  );
}
