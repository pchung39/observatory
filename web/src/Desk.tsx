// The frame every step shares: what you can choose on the left, the one thing you're looking at in the middle,
// and what happens next along the bottom.

import { type KeyboardEvent, type ReactNode, type UIEvent, useEffect, useRef } from "react";
import { Icon } from "./ui";

/** `phone` says how the two parts share a small screen: by turns, or one above the other. */
export function Desk({ side, foot, children, phone = "turns", open = false, back, onBack, at, onScroll }: {
  side: ReactNode; foot: ReactNode; children: ReactNode; phone?: "turns" | "side" | "sheet" | "only"; open?: boolean;
  back?: string; onBack?: () => void; at?: unknown; onScroll?: (e: UIEvent<HTMLDivElement>) => void;
}) {
  const sheet = useRef<HTMLDivElement>(null);
  useEffect(() => { sheet.current?.scrollTo(0, 0); }, [at]); // something else is shown, so start at its top
  return (
    <div className={`desk on-phone-${phone} ${open ? "open" : ""}`}>
      <section className="side">{side}</section>
      <div className="sheet" ref={sheet} onScroll={onScroll}>
        {onBack && <button className="back" onClick={onBack}><Icon name="arrow" size={17} />{back}</button>}
        {children}
      </div>
      {foot}
    </div>
  );
}

/** What the middle is about, beside a drawing. A `tally` is a drawing that counts, so none of it is hidden. */
export function Band({ kicker, title, sub, art, tally, tall, children }: {
  kicker: ReactNode; title: ReactNode; sub?: ReactNode; art?: ReactNode; tally?: boolean; tall?: boolean; children?: ReactNode;
}) {
  return (
    <header className={`band ${tally ? "tally" : ""} ${tall ? "tall" : ""}`}>
      <div><p>{kicker}</p><h1>{title}</h1>{sub && <code>{sub}</code>}{children}</div>
      {art && <span>{art}</span>}
    </header>
  );
}

/** The next step: where things stand on the left, the one main button last on the right. */
export function Foot({ say, more, children }: { say: ReactNode; more?: ReactNode; children?: ReactNode }) {
  return <footer className="foot"><div><b>{say}</b>{more && <small>{more}</small>}</div><div className="do">{children}</div></footer>;
}

/** Something worth knowing before reading on. */
export function Note({ title, tone, children }: { title: ReactNode; tone?: "warn" | "bad"; children?: ReactNode }) {
  return <div className={`note ${tone ?? ""}`} role={tone === "bad" ? "alert" : undefined}><p><b>{title}</b> {children}</p></div>;
}

export function Switch({ on, onChange, label, tone, children }: { on: boolean; onChange: (v: boolean) => void; label?: string; tone?: "red"; children?: ReactNode }) {
  return <label className={`switch ${tone ?? ""}`}><input type="checkbox" checked={on} onChange={(e) => onChange(e.target.checked)} aria-label={label} /><i aria-hidden="true" />{children && <span>{children}</span>}</label>;
}

/** Up and down move through the list on the left, choosing as they go. */
export function arrows(e: KeyboardEvent<HTMLElement>) {
  const by = { ArrowDown: 1, ArrowUp: -1 }[e.key];
  if (!by) return;
  const rows = [...e.currentTarget.querySelectorAll<HTMLButtonElement>("li button:not(:disabled)")], from = rows.indexOf(document.activeElement as HTMLButtonElement);
  if (from < 0) return;
  e.preventDefault();
  const to = rows[(from + by + rows.length) % rows.length];
  to.focus(); to.click();
}
