// Choosing the current model from OpenRouter's few hundred: providers on the left, models on the
// right, search over both, and the batch or free copies of a model folded into chips on its row.

import { useEffect, useMemo, useRef, useState } from "react";
import { day, past, type Frontier } from "./api";
import { Icon, Logo } from "./ui";

type Group = { key: string; provider: string; name: string; base: Frontier; variants: { label: string; m: Frontier }[] };

const VARIANTS = new Set(["batch", "free", "extended", "nitro", "thinking", "online", "beta", "exacto"]);
const SUGGESTED = "In your code";

/** Labs and OpenRouter spell versions differently (claude-sonnet-4-5, claude-sonnet-4.5), and code may add a date. */
export const plain = (s: string) => s.toLowerCase().trim().replace(/(-\d{8}|-\d{4}-\d{2}-\d{2}|-latest)$/, "").replace(/\./g, "-");
/** Whether a name from the code means this model. */
export const means = (hint: string, model: string) => !!hint && (plain(model) === hint || plain(model).endsWith(`/${hint}`));

/** Fold "X (batch)" and "x:free" into X, so each model is one row. */
function group(list: Frontier[]): Group[] {
  const out = new Map<string, { provider: string; name: string; items: { label: string | null; m: Frontier }[] }>();
  for (const m of list) {
    const paren = m.name.match(/^(.*?)\s*\(([^)]+)\)$/);
    const suffix = m.model.includes(":") ? m.model.split(":").pop()!.toLowerCase() : "";
    let name = m.name, label: string | null = null;
    if (paren && VARIANTS.has(paren[2].toLowerCase())) { name = paren[1]; label = paren[2].toLowerCase(); }
    else if (VARIANTS.has(suffix)) label = suffix;
    const key = `${m.provider}\u0000${name}`;
    if (!out.has(key)) out.set(key, { provider: m.provider, name, items: [] });
    out.get(key)!.items.push({ label, m });
  }
  return [...out.entries()].map(([key, g]) => {
    const base = g.items.find((x) => x.label === null) ?? g.items[0];
    const variants = g.items.filter((x) => x !== base).map((x) => ({ label: x.label ?? "standard", m: x.m }));
    return { key, provider: g.provider, name: g.name, base: base.m, variants };
  });
}

export const money = (n: number) => (n === 0 ? "free" : `$${n < 1 ? n.toFixed(2) : n < 10 ? n.toFixed(2) : n.toFixed(0)}`);
/** Where the output price sits between 10¢ and $100 per M, on a log scale. */
const ruler = (out: number) => Math.max(4, Math.min(100, ((Math.log10(Math.max(out, 0.1)) + 1) / 3) * 100));

/** "/" opens the search, as it does in most developer tools. */
export function useSlash(open: () => void) {
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.key !== "/" || e.metaKey || e.ctrlKey || e.altKey || (e.target as HTMLElement).closest("input, textarea, select")) return;
      e.preventDefault(); open();
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [open]);
}

/** `start` is the lab to open on when the code names no model here. `focus` puts the cursor in the search. `tags` are the
    models to suggest, best first, each with a word on why. `cost` shows one price for the whole job instead of two rates.
    `add` turns choosing one into adding several: which are in the list already, why some can't be, and the other sizes of each. */
export default function ModelPicker({ models, value, onChange, hints = [], tags, cost, start, focus, onClose, add }: {
  models: Frontier[]; value: string; onChange: (model: string) => void; hints?: string[]; tags?: [model: string, why: string][];
  cost?: { head: string; foot: string; of: (m: Frontier) => string }; start?: string; focus?: boolean; onClose?: () => void;
  add?: { has: Set<string>; not: Map<string, string>; sizes: Map<string, string[]>; onSizes: (models: string[]) => void };
}) {
  const [q, setQ] = useState("");
  const [prov, setProv] = useState<string | null>(() => tags?.length ? SUGGESTED : models.find((m) => m.provider === start)?.provider ?? null);
  const [hi, setHi] = useState(-1);
  const listRef = useRef<HTMLDivElement>(null);

  const groups = useMemo(() => group(models), [models]);
  const matches = (g: Group) => [g.base, ...g.variants.map((v) => v.m)].some((m) => hints.some((h) => means(h, m.model)));
  const suggested = useMemo(() => tags ? tags.flatMap(([id]) => groups.find((g) => g.base.model === id) ?? []) : groups.filter(matches), [groups, hints, tags]); // eslint-disable-line react-hooks/exhaustive-deps
  const providers = useMemo(() => {
    const m = new Map<string, number>();
    groups.forEach((g) => m.set(g.provider, (m.get(g.provider) ?? 0) + 1));
    return [...m.entries()];
  }, [groups]);

  const shown = useMemo(() => {
    const words = q.toLowerCase().split(/\s+/).filter(Boolean);
    if (words.length) return groups.filter((g) => words.every((w) => `${g.provider} ${g.name} ${g.base.model}`.toLowerCase().includes(w)));
    if (prov === SUGGESTED) return suggested;
    return prov ? groups.filter((g) => g.provider === prov) : groups;
  }, [groups, q, prov, suggested]);

  useEffect(() => { setHi(-1); }, [q, prov]);
  useEffect(() => { if (hi >= 0) listRef.current?.querySelector(`[data-i="${hi}"]`)?.scrollIntoView({ block: "nearest" }); }, [hi]);

  const pick = (m: Frontier) => { if (!add || !(add.has.has(m.model) || add.not.has(m.model))) onChange(m.model); };
  const keys = (e: React.KeyboardEvent) => {
    if (e.key === "ArrowDown") { e.preventDefault(); setHi((h) => Math.min(shown.length - 1, h + 1)); }
    else if (e.key === "ArrowUp") { e.preventDefault(); setHi((h) => Math.max(0, h - 1)); }
    else if (e.key === "Enter" && shown[Math.max(0, hi)]) { e.preventDefault(); pick(shown[Math.max(0, hi)].base); }
    else if (e.key === "Escape") { if (q) setQ(""); else onClose?.(); }
  };

  let lastProv = "";
  return (
    <div className="pop">
      <div className="pop-search">
        <Icon name="search" size={16} />
        <input autoFocus={focus} value={q} onChange={(e) => setQ(e.target.value)} onKeyDown={keys} spellCheck={false}
          placeholder={`Search ${groups.length} models`} aria-label="Search models" aria-controls="model-list" />
        {q && <button className="link" onClick={() => setQ("")} aria-label="Clear search"><Icon name="x" size={13} /></button>}
        {onClose && <button className="link" onClick={onClose}>{add ? "Done" : "Keep the current one"}<kbd>esc</kbd></button>}
      </div>
      <div className="pop-body">
        <nav className="pop-rail" aria-label="Providers">
          {suggested.length > 0 && <button className={prov === SUGGESTED && !q ? "on" : ""} onClick={() => { setProv(SUGGESTED); setQ(""); }}>
            <Icon name="spark" size={13} /><span>{tags ? "Suggested" : SUGGESTED}</span><i>{suggested.length}</i></button>}
          <button className={prov === null && !q ? "on" : ""} onClick={() => { setProv(null); setQ(""); }}><span>All providers</span><i>{groups.length}</i></button>
          <span className="rail-h">A–Z</span>
          {providers.map(([p, n]) => (
            <button key={p} className={prov === p && !q ? "on" : ""} onClick={() => { setProv(p); setQ(""); }}><Logo name={p} size={18} /><span>{p}</span><i>{n}</i></button>
          ))}
        </nav>
        <div className="pop-list" id="model-list" role="listbox" ref={listRef} aria-label="Models">
          <div className="mrow mhead" aria-hidden="true"><span>Model</span>{cost ? <span className="mprice job">{cost.head}</span> : <><span className="mprice">In</span><span className="mprice">Out</span></>}<span>{cost ? "" : "Price"}</span><span /></div>
          {shown.length === 0 && <p className="hint">No model matches “{q}”.</p>}
          {shown.map((g, i) => {
            const head = (prov === null || q) && g.provider !== lastProv ? g.provider : null;
            lastProv = g.provider;
            const not = add?.not.get(g.base.model), on = add ? add.has.has(g.base.model) : [g.base, ...g.variants.map((v) => v.m)].some((m) => m.model === value);
            const sizes = add?.sizes.get(g.base.model) ?? [], first = !shown.slice(0, i).some((x) => sizes.includes(x.base.model)); // offered once for each family
            const more = first ? sizes.filter((x) => !add!.has.has(x)) : [];
            return (
              <div key={g.key}>
                {head && <div className="pop-h"><Logo name={head} size={14} />{head}</div>}
                <div data-i={i} role="option" aria-selected={on} aria-disabled={!!not || undefined} className={`mrow ${i === hi ? "hi" : ""} ${on ? "on" : ""} ${not ? "not" : ""}`}
                  onMouseEnter={() => setHi(i)} onClick={() => pick(g.base)}>
                  <span className="mname">
                    {add ? <span className="plus" aria-hidden="true">{on ? <Icon name="check" size={14} /> : !not && <Icon name="plus" size={14} />}</span> : <span className="radio-dot" aria-hidden="true" />}
                    <span className="pn">{g.name}</span>
                    {tags?.filter(([id]) => id === g.base.model).map(([id, why]) => <em key={id}>{why}</em>)}
                    {g.base.ends && <small>{past(g.base.ends) ? "Ended" : "Ends"} {day(g.base.ends)}</small>}
                    {add && more.length > 1 && <button className="chip" onClick={(e) => { e.stopPropagation(); add.onSizes(more); }}>{more.length === sizes.length ? `Add all ${more.length} sizes` : `Add the other ${more.length} sizes`}</button>}
                    {g.variants.map((v) => (
                      <button key={v.label} className={`chip ${v.m.model === value ? "on" : ""}`} title={`${money(v.m.input_per_mtok)} in · ${money(v.m.output_per_mtok)} out`}
                        onClick={(e) => { e.stopPropagation(); pick(v.m); }}>{v.label}</button>
                    ))}
                  </span>
                  {not ? <span className="mprice job">{not}</span> : cost ? <span className="mprice job">{cost.of(g.base)}</span> : <><span className="mprice">{money(g.base.input_per_mtok)}</span>
                    <span className="mprice">{money(g.base.output_per_mtok)}</span></>}
                  <span className="ruler" aria-hidden="true" hidden={!!not}><span style={{ width: `${ruler(g.base.output_per_mtok)}%` }} /></span>
                  <span className="check">{on && !add && <Icon name="check" size={14} />}</span>
                </div>
              </div>
            );
          })}
          {tags && prov === SUGGESTED && !q && <p className="hint">Search for any other, or <button className="link" onClick={() => setProv(null)}>see all {groups.length}</button></p>}
        </div>
      </div>
      <div className="pop-foot">{cost ? cost.foot : <>Prices per million tokens.<span> The bar shows the output price, from 10¢ to $100.</span></>}</div>
    </div>
  );
}
