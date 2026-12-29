import { useMemo } from "react";

type Bit = [kind: "" | "c" | "s" | "k", text: string]; // plain, comment, string, keyword
const PY = /(#.*$)|((["'])(?:\\.|(?!\3).)*\3)|\b(def|return|for|in|if|not|and|or|import|from|class|while|with|as|else|elif|try|except|raise|async|await|yield|None|True|False)\b/g;
const TS = /(\/\/.*$)|((["'`])(?:\\.|(?!\3).)*\3)|\b(function|return|for|of|in|if|import|from|export|default|class|while|as|else|try|catch|throw|async|await|const|let|new|null|undefined|true|false)\b/g;

function paint(text: string, rule: RegExp): Bit[] {
  const out: Bit[] = [];
  let at = 0;
  for (const m of text.matchAll(rule)) {
    if (m.index > at) out.push(["", text.slice(at, m.index)]);
    out.push([m[1] ? "c" : m[2] ? "s" : "k", m[0]]);
    at = m.index + m[0].length;
  }
  return at < text.length ? [...out, ["", text.slice(at)]] : out;
}

/** Colours each line. Strings that run over several lines are followed from one line to the next. */
function painted(lines: string[], focus: number, python: boolean): Bit[][] {
  const rule = python ? PY : TS, fence = python ? /"""|'''/g : /`/g;
  const pass = (inside: boolean) => {
    let wrong = false;
    const rows = lines.map((l, i): Bit[] => {
      const marks = [...l.matchAll(fence)], turns = marks.length % 2 === 1, was = inside;
      if (i === focus && was) wrong = true;
      if (!turns) return was ? [["s", l]] : paint(l, rule);
      inside = !inside;
      const m = was ? marks[0] : marks[marks.length - 1], cut = was ? m.index + m[0].length : m.index;
      return was ? [["s", l.slice(0, cut)], ...paint(l.slice(cut), rule)] : [...paint(l.slice(0, cut), rule), ["s", l.slice(cut)]];
    });
    return { rows, wrong };
  };
  const first = pass(false); // the call itself is never inside a string, so if it looks that way the excerpt began in one
  return first.wrong ? pass(true).rows : first.rows;
}

/** The lines around a call, with the call marked. */
export function Excerpt({ path, lines, start, focus, from, count }: { path: string; lines: string[]; start: number; focus: number; from: number; count: number }) {
  const rows = useMemo(() => painted(lines, focus - start, path.endsWith(".py")), [lines, focus, start, path]);
  return (
    <div className="ex" tabIndex={0} role="region" aria-label={`${path}, around line ${focus}`}><div>
      {rows.slice(from - start, from - start + count).map((bits, i) => (
        <div key={from + i} className={from + i === focus ? "on" : undefined}><span className="n">{from + i}</span>
          <code>{bits.length ? bits.map(([k, t], j) => (k ? <span key={j} className={k}>{t}</span> : t)) : " "}</code></div>
      ))}
    </div></div>
  );
}
