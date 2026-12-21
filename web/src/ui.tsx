// Shared pieces: the logo, the stepper, icons, marks for right and wrong, small charts.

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
      <LogoMark size={26} /><span>Observatory</span>
    </button>
  );
}

export function Stepper({ steps, step, reached, onStep }: { steps: readonly string[]; step: number; reached: number; onStep: (n: number) => void }) {
  return (
    <nav className="stepper" aria-label="Steps">
      {steps.map((s, i) => (
        <div key={s} className="row" style={{ gap: 0, flexWrap: "nowrap" }}>
          {i > 0 && <span className="st-line" aria-hidden="true" />}
          <button className={`st ${i === step ? "on" : i < reached || (i < step) ? "done" : ""}`} disabled={i > reached}
            onClick={() => onStep(i)} aria-current={i === step ? "step" : undefined} aria-label={`Step ${i + 1}: ${s}`}>
            <span className="n">{i < step || (i < reached && i !== step) ? <Icon name="check" size={12} /> : i + 1}</span>
            <span className="t">{s}</span>
          </button>
        </div>
      ))}
    </nav>
  );
}

const PATHS: Record<string, ReactNode> = {
  check: <path d="M4 10.5l4 4 8-9" />,
  arrow: <path d="M4 10h12M11 5l5 5-5 5" />,
  folder: <path d="M2.5 5.5a1.5 1.5 0 011.5-1.5h4l2 2h6a1.5 1.5 0 011.5 1.5v7A1.5 1.5 0 0116 16H4a1.5 1.5 0 01-1.5-1.5z" />,
  github: <path d="M10 2a8 8 0 00-2.5 15.6c.4 0 .5-.2.5-.4v-1.5c-2.2.5-2.7-1-2.7-1-.4-.9-.9-1.2-.9-1.2-.7-.5.1-.5.1-.5.8.1 1.2.8 1.2.8.7 1.2 1.9.9 2.3.7.1-.5.3-.9.5-1.1-1.8-.2-3.6-.9-3.6-3.9 0-.9.3-1.6.8-2.1-.1-.2-.4-1 .1-2.1 0 0 .7-.2 2.2.8a7.6 7.6 0 014 0c1.5-1 2.2-.8 2.2-.8.4 1.1.2 1.9.1 2.1.5.6.8 1.3.8 2.1 0 3.1-1.9 3.7-3.6 3.9.3.3.6.8.6 1.5v2.2c0 .2.1.5.6.4A8 8 0 0010 2z" />,
  input: <path d="M3 10h9M9 6l4 4-4 4M15 4v12" />,
  prompt: <path d="M4 4h12v9H9l-4 3v-3H4z" />,
  model: <><circle cx="10" cy="10" r="3" /><path d="M10 2v3M10 15v3M2 10h3M15 10h3M4.3 4.3l2.1 2.1M13.6 13.6l2.1 2.1M4.3 15.7l2.1-2.1M13.6 6.4l2.1-2.1" /></>,
  parse: <path d="M7 4c-2 0-2 1.5-2 3s-1 3-2 3c1 0 2 1.5 2 3s0 3 2 3M13 4c2 0 2 1.5 2 3s1 3 2 3c-1 0-2 1.5-2 3s0 3-2 3" />,
  out: <path d="M4 10h9M10 6l4 4-4 4M3 4v12" />,
  warn: <path d="M10 3l8 14H2zM10 8v4M10 14.5v.5" />,
  lock: <><rect x="4" y="9" width="12" height="8" rx="2" /><path d="M7 9V6.5a3 3 0 016 0V9" /></>,
  sparkle: <path d="M10 2l1.8 5.2L17 9l-5.2 1.8L10 16l-1.8-5.2L3 9l5.2-1.8z" />,
  x: <path d="M5 5l10 10M15 5L5 15" />,
  plus: <path d="M10 4v12M4 10h12" />,
};

export function Icon({ name, size = 16 }: { name: keyof typeof PATHS | string; size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round"
      strokeLinejoin="round" aria-hidden="true">{PATHS[name]}</svg>
  );
}

const PROVIDERS: Record<string, string> = { openai: "#0e0e0e", anthropic: "#c8643b", openrouter: "#2448f0", mistral: "#e0661a", google: "#3a7bd5" };
export function Provider({ name }: { name: string }) {
  const key = Object.keys(PROVIDERS).find((k) => name.toLowerCase().includes(k));
  return <span className="prov"><i style={{ background: key ? PROVIDERS[key] : "#8a8a86" }}>{name.slice(0, 1).toUpperCase()}</i>{name}</span>;
}

export function Mark({ kind, size = 12 }: { kind: string; size?: number }) {
  if (kind === "pass") return <svg width={size} height={size} viewBox="0 0 12 12" aria-hidden="true"><circle cx="6" cy="6" r="5.3" fill="#0e0e0e" /></svg>;
  if (kind === "format") return <svg width={size} height={size} viewBox="0 0 12 12" aria-hidden="true"><circle cx="6" cy="6" r="4.4" fill="none" stroke="#a25a00" strokeWidth="1.8" /></svg>;
  if (kind === "error" || kind === "missing") return <svg width={size} height={size} viewBox="0 0 12 12" aria-hidden="true"><path d="M1.5 6h9" stroke="#8a8a86" strokeWidth="2.2" strokeLinecap="round" /></svg>;
  return <svg width={size} height={size} viewBox="0 0 12 12" aria-hidden="true"><path d="M2 2l8 8M10 2l-8 8" stroke="#c2381f" strokeWidth="2" strokeLinecap="round" /></svg>;
}

export function Ring({ value, total, size = 120, label }: { value: number; total: number; size?: number; label?: string }) {
  const r = 46, c = 2 * Math.PI * r, f = total ? value / total : 0;
  return (
    <svg width={size} height={size} viewBox="0 0 120 120" role="img" aria-label={`${value} of ${total}${label ? ` ${label}` : ""}`}>
      <circle cx="60" cy="60" r={r} fill="none" stroke="#e7e7e3" strokeWidth="10" />
      <circle cx="60" cy="60" r={r} fill="none" stroke="currentColor" strokeWidth="10" strokeLinecap="round"
        strokeDasharray={`${c * f} ${c}`} transform="rotate(-90 60 60)" />
      <text x="60" y="58" textAnchor="middle" style={{ font: "600 26px var(--display)", letterSpacing: "-0.03em" }} fill="currentColor">{value}/{total}</text>
      {label && <text x="60" y="78" textAnchor="middle" style={{ font: "600 10px var(--display)", letterSpacing: "0.08em" }} fill="#6b6b68">{label.toUpperCase()}</text>}
    </svg>
  );
}

export function Spinner() { return <span className="spinner" aria-hidden="true" />; }

export function OrbitArt() {
  return (
    <svg className="art" viewBox="0 0 400 400" fill="none" aria-hidden="true">
      <g className="spin r3"><circle cx="200" cy="200" r="182" stroke="#dcdcd7" strokeDasharray="2 7" /></g>
      <g className="spin"><ellipse cx="200" cy="200" rx="160" ry="60" stroke="#0e0e0e" strokeWidth="1.5" /><circle cx="360" cy="200" r="9" fill="#2448f0" /></g>
      <g className="spin r2" style={{ transformOrigin: "200px 200px" }}><ellipse cx="200" cy="200" rx="60" ry="150" stroke="#0e0e0e" strokeWidth="1.5" transform="rotate(35 200 200)" />
        <circle cx="114" cy="78" r="7" fill="#0e0e0e" /></g>
      <g className="spin r3"><ellipse cx="200" cy="200" rx="130" ry="100" stroke="#0e0e0e" strokeWidth="1.5" strokeDasharray="4 6" transform="rotate(-25 200 200)" />
        <circle cx="318" cy="145" r="6" fill="#fff" stroke="#0e0e0e" strokeWidth="1.5" /></g>
      <g transform="translate(152 170)" color="#0e0e0e"><LogoMark size={60} /></g>
    </svg>
  );
}
