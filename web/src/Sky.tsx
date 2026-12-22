// Star trails behind the first page, after the circles in the logo. Decorative.

const rnd = (i: number) => { const x = Math.sin(i * 127.1 + 11.7) * 43758.5453; return x - Math.floor(x); };
const SKY = Array.from({ length: 74 }, (_, i) => {
  const r = 34 + Math.floor(i / 2) * 18 + rnd(i) * 7, from = rnd(i + 200) * 360, len = 26 + rnd(i + 400) * 74, a = (d: number) => (d * Math.PI) / 180;
  const p = (d: number) => `${(700 + r * Math.cos(a(d))).toFixed(1)} ${(700 + r * Math.sin(a(d))).toFixed(1)}`;
  return { d: `M${p(from)}A${r.toFixed(1)} ${r.toFixed(1)} 0 0 1 ${p(from + len)}`, w: 0.8 + rnd(i + 600) * 1.5, o: 0.16 + rnd(i + 800) * 0.6, blue: rnd(i + 900) > 0.72, wait: rnd(i + 50) * 0.5 };
});

export function Sky() {
  return (
    <svg className="sky" viewBox="0 0 1400 1400" aria-hidden="true">
      <g className="sky-turn">
        {SKY.map((s, i) => <path key={i} d={s.d} pathLength={1} strokeWidth={s.w} opacity={s.o} className={s.blue ? "blue" : undefined} style={{ animationDelay: `${s.wait}s` }} />)}
      </g>
      <circle cx="700" cy="700" r="5" />
    </svg>
  );
}
