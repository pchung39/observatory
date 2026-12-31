import { useMemo } from "react";
import { type Kind } from "./api";

/** The same numbers every time for the same call, so each call keeps its own drawing. */
function seeded(id: string) {
  let h = 2166136261;
  for (const c of id) h = Math.imul(h ^ c.charCodeAt(0), 16777619);
  return () => ((h = (Math.imul(h ^ (h >>> 15), 2246822507) + 0x9e3779b9) | 0) >>> 0) / 4294967296;
}
const n = (v: number) => v.toFixed(1);
const line = (points: [number, number][]) => points.map(([x, y], i) => `${i ? "L" : "M"}${n(x)} ${n(y)}`).join("");

/** Data is rows of ticks, like fields being filled. The second path is the empty part of each row. */
function ticks(next: () => number, w: number, h: number, wide: boolean) {
  const rows = h > 100 ? 6 : 4, gap = h / rows, bar = gap * 0.62, edge = h > 100 ? 0 : 4; // a small one keeps clear of its frame
  let full = "", empty = "";
  for (let i = 0; i < rows; i++) {
    const y = i * gap + (gap - bar) / 2, end = w * (0.45 + next() * 0.5);
    for (let x = edge; x < w - edge * 0.75; x += wide ? 5 : 3) {
      const tick = `M${n(x)} ${n(y)}v${n(bar)}`;
      if (x <= end) full += tick; else empty += tick;
    }
  }
  return [full, empty];
}

/** Text is running lines. */
function waves(next: () => number, w: number, h: number, wide: boolean) {
  const phase = next() * 6, pace = 0.8 + next() * 0.5, high = wide ? 13 : 4, long = wide ? 150 : 26;
  let d = "";
  for (let y = -high; y < h + high; y += wide ? 5 : 2.9) {
    const points: [number, number][] = [];
    for (let x = 0; x <= w; x += wide ? 6 : 2)
      points.push([x, y + high * Math.sin((x / long) * 6.283 * pace + phase + y / (wide ? 46 : 15)) * (0.45 + 0.55 * Math.sin((x / w) * 3.1))]);
    d += line(points);
  }
  return [d, ""];
}

/** Tools are lines reaching out from one point. */
function rays(next: () => number, w: number, h: number, wide: boolean) {
  const cx = wide ? w * 0.7 : w / 2, cy = wide ? h * 0.56 : h / 2, many = wide ? 92 : 32, twist = (next() - 0.5) * 1.1, from = wide ? 15 : 4.5;
  let d = "";
  for (let i = 0; i < many; i++) {
    const a = (i / many) * 6.2832;
    d += line([0, 1, 2, 3, 4, 5].map((j) => { const r = from + ((w - from) * j) / 5, b = a + (twist * j) / 5; return [cx + r * Math.cos(b), cy + r * Math.sin(b)]; }));
  }
  return [d, ""];
}

const DRAW = { data: ticks, text: waves, tools: rays };
const STROKE = { data: [1.4, 2], text: [1, 1.1], tools: [0.9, 1] };

/** A line drawing that says what a call returns. Small for the list, wide for the heading, and a strip for the top of a card. */
export function Engraving({ kind, id, wide = false, strip = false }: { kind: Kind; id: string; wide?: boolean; strip?: boolean }) {
  const w = strip ? 260 : wide ? 600 : 36, h = strip ? 64 : wide ? 112 : 36, big = wide || strip;
  const [full, empty] = useMemo(() => DRAW[kind](seeded(id), w, h, big), [kind, id, w, h, big]);
  return (
    <svg viewBox={`0 0 ${w} ${h}`} {...(big ? { preserveAspectRatio: strip ? "xMidYMid slice" : "xMaxYMid slice" } : { width: w, height: h })}
      fill="none" stroke="currentColor" strokeWidth={STROKE[kind][big ? 1 : 0]} aria-hidden="true">
      <path d={full} />{empty && <path d={empty} opacity={big ? 0.22 : 0.3} />}
    </svg>
  );
}

/** One tick for each thing counted, so the drawing is also the number. Filled from left to right. */
export function Tally({ parts }: { parts: [count: number, look: "out" | "in" | "now"][] }) {
  const all = parts.flatMap(([n, look]) => Array<string>(Math.max(0, n)).fill(look));
  const rows = all.length > 260 ? 7 : all.length > 120 ? 5 : all.length > 72 ? 4 : 3, cols = Math.ceil(all.length / rows);
  const w = 480, h = 80, gap = h / rows, step = Math.min(20, w / Math.max(1, cols)), left = w - step * cols;
  const path = (look: string) => all.map((x, i) => (x === look ? `M${n(left + step * (Math.floor(i / rows) + 0.5))} ${n((i % rows) * gap + gap * 0.17)}v${n(gap * 0.66)}` : "")).join("");
  return (
    <svg viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="xMaxYMid meet" fill="none" stroke="currentColor" strokeWidth={Math.min(4, step * 0.36)} aria-hidden="true">
      <path d={path("out")} opacity={0.26} /><path d={path("in")} /><path d={path("now")} stroke="#e2430f" strokeWidth={Math.min(5, step * 0.5)} />
    </svg>
  );
}
