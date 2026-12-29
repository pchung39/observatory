// Shared pieces: the logo, the sidebar, the page bar, icons and the marks for right and wrong.

import type { CSSProperties, ReactNode } from "react";

export function LogoMark({ size = 40, alive = false }: { size?: number; alive?: boolean }) {
  return (
    <svg width={size * 1.6} height={size} viewBox="0 0 96 60" fill="none" aria-hidden="true" className={alive ? "alive" : undefined}>
      {[30, 40, 50, 60].map((cx, i) => <circle key={cx} cx={cx} cy="30" r="24" stroke="currentColor" strokeWidth="3.2" style={{ animationDelay: `${i * -0.9}s` }} />)}
      <circle className="dot" cx="59" cy="30" r="5.5" fill="currentColor" />
    </svg>
  );
}

export type NavStep = { label: string; sub: string };

/** Demo mode, said once and quietly, where it never covers anything. */
export function DemoNote() {
  return <div className="demo-note" role="status"><b>Demo mode</b><span>Everything here is made up. Nothing is sent and nothing costs money.</span></div>;
}

export function Sidebar({ steps, step, reached, project, demo, onStep, onHome }: {
  steps: NavStep[]; step: number; reached: number; project: string | null; demo: boolean; onStep: (n: number) => void; onHome: () => void;
}) {
  return (
    <aside className="side">
      <button className="logo" onClick={onHome} aria-label="Observatory, back to the start"><LogoMark size={20} /><span>Observatory</span></button>
      {project && <div className="side-proj"><span className="k">Project</span><span className="v">{project}</span></div>}
      <nav className="nav" aria-label="Steps">
        {steps.map((s, i) => {
          const state = i === step ? "on" : i < reached || (i < step) ? "done" : "";
          return (
            <button key={s.label} className={`ni ${state}`} disabled={i > reached} onClick={() => onStep(i)}
              aria-current={i === step ? "step" : undefined} aria-label={`Step ${i + 1}: ${s.label}`}>
              <span className="n" aria-hidden="true" />
              <span style={{ minWidth: 0, display: "flex", flexDirection: "column" }}><span className="l">{s.label}</span><span className="s">{s.sub}</span></span>
            </button>
          );
        })}
      </nav>
      {demo ? <DemoNote /> : <p className="side-foot">Runs on this machine. Nothing is sent until you approve it.</p>}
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
  target: <><circle cx="10" cy="10" r="7" /><circle cx="10" cy="10" r="3" /></>,
  scale: <path d="M10 3v14M5 17h10M3.5 7h13M3.5 7l-2 5h4zM16.5 7l-2 5h4z" />,
  coin: <><circle cx="10" cy="10" r="7" /><path d="M12 7.5c-.5-.7-1.2-1-2-1-1.2 0-2 .7-2 1.6 0 2.2 4 1.2 4 3.6 0 .9-.9 1.6-2 1.6-.9 0-1.6-.4-2-1M10 5.5v9" /></>,
  eye: <><path d="M2 10s3-5.5 8-5.5S18 10 18 10s-3 5.5-8 5.5S2 10 2 10z" /><circle cx="10" cy="10" r="2.3" /></>,
  rule: <path d="M4 5h12M4 10h12M4 15h7" />,
  pen: <path d="M4 16l.8-3.6L13.6 3.6a1.4 1.4 0 012 0l.8.8a1.4 1.4 0 010 2L7.6 15.2zM12 5.2l2.8 2.8" />,
  key: <><circle cx="7" cy="12" r="3.5" /><path d="M9.5 9.5L16 3M13.5 5.5l2 2" /></>,
  bolt: <path d="M11 2L4 11h5l-1 7 7-9h-5z" />,
  clock: <><circle cx="10" cy="10" r="7.5" /><path d="M10 6v4l2.5 2" /></>,
  copy: <><rect x="7" y="7" width="10" height="10" rx="2" /><path d="M13 7V5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v6a2 2 0 0 0 2 2h2" /></>,
  search: <><circle cx="9" cy="9" r="5.5" /><path d="M13 13l4 4" /></>,
  prev: <path d="M12 5l-5 5 5 5" />,
  trash: <path d="M4.5 6h11M8 6V4.5h4V6M6 6l.7 10h6.6L14 6" />,
};

/** GitHub's own mark, from its Octicons set (MIT). */
export function GitHubMark({ size = 16 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 16 16" fill="currentColor" aria-hidden="true"><path d="M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82.64-.18 1.32-.27 2-.27s1.36.09 2 .27c1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8.01 8.01 0 0 0 16 8c0-4.42-3.58-8-8-8z" /></svg>
  );
}

export function Icon({ name, size = 16 }: { name: string; size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round"
      strokeLinejoin="round" aria-hidden="true">{PATHS[name]}</svg>
  );
}

/** Brand colour and letter for each lab and host. Unknown names get a steady colour of their own. */
const MARKS: Record<string, [string, string]> = {
  anthropic: ["#d97757", "A"], openai: ["#0d0d0d", "O"], google: ["linear-gradient(135deg,#4285f4,#9b72cb 55%,#d96570)", "G"],
  deepseek: ["#4d6bfe", "D"], meta: ["linear-gradient(135deg,#0081fb,#0064e0)", "M"], mistral: ["linear-gradient(180deg,#ffd800,#ff8205 50%,#e10500)", "M"],
  moonshot: ["#16191e", "K"], kimi: ["#16191e", "K"], nvidia: ["#76b900", "N"], qwen: ["#615ced", "Q"], alibaba: ["#ff6a00", "A"],
  xai: ["#000000", "X"], "z.ai": ["#1f63ec", "Z"], zai: ["#1f63ec", "Z"], cohere: ["#39594d", "C"], openrouter: ["#5b5bd6", "R"],
  deepinfra: ["#2b6cb0", "D"], together: ["#0f6fff", "T"], fireworks: ["#6720ff", "F"], groq: ["#f55036", "G"], cerebras: ["#f15a29", "C"],
  venice: ["#c1402d", "V"], stepfun: ["#005aff", "S"], novita: ["#26d07c", "N"], parasail: ["#3b82f6", "P"], baseten: ["#1a1a1a", "B"],
  hyperbolic: ["#6c47ff", "H"], nebius: ["#052b42", "N"], lambda: ["#5a2ce3", "L"], chutes: ["#111111", "C"], siliconflow: ["#7c3aed", "S"],
  claude: ["#d97757", "A"], gpt: ["#0d0d0d", "O"], gemini: ["linear-gradient(135deg,#4285f4,#9b72cb 55%,#d96570)", "G"],
  grok: ["#000000", "X"], llama: ["linear-gradient(135deg,#0081fb,#0064e0)", "M"], glm: ["#1f63ec", "Z"],
  "amazon bedrock": ["#ff9900", "A"], azure: ["#0078d4", "A"], "google vertex": ["#4285f4", "G"], microsoft: ["#0078d4", "M"],
};
const MAKERS: Record<string, string> = {
  "meta-llama": "Meta", mistralai: "Mistral", moonshotai: "Moonshot AI", "x-ai": "xAI", "z-ai": "Z.ai", qwen: "Qwen",
  deepseek: "DeepSeek", google: "Google", openai: "OpenAI", anthropic: "Anthropic", nvidia: "NVIDIA", cohere: "Cohere", microsoft: "Microsoft",
};
/** The lab behind a model id like "deepseek/deepseek-v4.1", by its usual name. */
export const maker = (model: string) => { const org = model.split("/")[0]; return MAKERS[org] ?? org.charAt(0).toUpperCase() + org.slice(1); };

export function Logo({ name, size = 18 }: { name: string; size?: number }) {
  const n = name.toLowerCase();
  const key = Object.keys(MARKS).sort((a, b) => b.length - a.length).find((k) => n.includes(k));
  let bg: string, letter: string;
  if (key) [bg, letter] = MARKS[key];
  else {
    const h = [...n].reduce((a, c) => (a * 31 + c.charCodeAt(0)) % 360, 7);
    bg = `hsl(${h} 42% 46%)`; letter = name.trim().charAt(0).toUpperCase() || "?";
  }
  return <i className="pmark" aria-hidden="true" style={{ background: bg, width: size, height: size, fontSize: size * 0.56, borderRadius: size * 0.3 }}>{letter}</i>;
}

export function Provider({ name }: { name: string }) {
  return <span className="prov"><Logo name={name} size={16} />{name}</span>;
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

/** What became of one answer. A shape as well as a colour, so neither is needed alone. */
export const OUTCOME: Record<string, string> = { pass: "Right", wrong: "Wrong", format: "Wrong format", cutoff: "Cut off", error: "No answer", missing: "No result" };
const GLYPH: Record<string, ReactNode> = {
  pass: <path d="M6 10.4l2.7 2.7L14 7.4" />, wrong: <path d="M7 7l6 6M13 7l-6 6" />, format: <path d="M8.2 6.2L5.4 10l2.8 3.8M11.8 6.2l2.8 3.8-2.8 3.8" />,
  cutoff: <path d="M6 10h.01M10 10h.01M14 10h.01" strokeWidth="2.4" />, error: <path d="M6.8 10h6.4" />, missing: <path d="M6.8 10h6.4" />,
};
/** The same shapes as a tile, for the test grid. */
export function Tile({ kind }: { kind: string }) {
  return (
    <span className={`tile ${kind}`} aria-hidden="true">
      <svg width="20" height="20" viewBox="0 0 20 20"><g fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">{GLYPH[kind] ?? GLYPH.missing}</g></svg>
    </span>
  );
}
export function Mark({ kind, size = 20 }: { kind: string; size?: number }) {
  return (
    <svg className={`mk ${kind}`} width={size} height={size} viewBox="0 0 20 20" aria-hidden="true">
      <circle cx="10" cy="10" r="10" /><g fill="none" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">{GLYPH[kind] ?? GLYPH.missing}</g>
    </svg>
  );
}

/** A score as one bar split into its tests: full height is right, low is not, faint is still to come. With `of`,
    it fills only its share of the row, so a test is the same width on every row. */
export function Strip({ kinds, live, names, of }: { kinds: (string | undefined)[]; live?: boolean; names: string[]; of?: number }) {
  const next = live ? kinds.findIndex((k) => !k) : -1;
  return (
    <div className="strip" role="img" aria-label={`${kinds.filter((k) => k === "pass").length} of ${kinds.length} right`} style={of ? { "--share": kinds.length / of } as CSSProperties : undefined}>
      {kinds.map((k, i) => <span key={names[i]} className={k ?? (i === next ? "next" : "wait")} title={`${names[i]}: ${k ? (OUTCOME[k] ?? k).toLowerCase() : "waiting"}`} />)}
    </div>
  );
}

export function Spinner() { return <span className="spinner" aria-hidden="true" />; }
