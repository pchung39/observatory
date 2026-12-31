import { useEffect, useRef } from "react";

/* "Interlocked", the Observatory drawing: a stack of blocks that is part cream and part green. Now and then
 * one block lifts out of the cream side, crosses over and settles into the green side, as one model replaces another. */

type Ink = readonly [face: string, line: string];
type Point = readonly [x: number, y: number];
type Block = readonly [i: number, j: number];
type Box = readonly [left: number, top: number, right: number, bottom: number];
type Move = { from: Block; to: Block; at: number };

const CREAM: Ink = ["#f8f5ea", "#171816"], GREEN: Ink = ["#e4f0e4", "#17513f"], HOT: Ink = ["#fb5a22", "#a5340a"];
const SIDE = 8, LAYERS = 3, LINES = 7; // blocks along each side, layers in the stack, engraved lines on a block
const GAP = 2.15, SLAB = 0.42; // between layers, and the thickness of one, in half-widths of a block
const TRIP = 4.2, CYCLE = 18; // seconds for one crossing, and before the same block crosses again

const clamp = (x: number) => Math.min(1, Math.max(0, x));
const soft = (x: number) => { const v = clamp(x); return v * v * (3 - 2 * v); };
const mix = (a: number, b: number, t: number) => a + (b - a) * t;
const key = (b: Block) => `${b[0]},${b[1]}`;

/** Draws on the canvas until the function it returns is called. Still for people who ask for less motion,
 *  paused when off screen, and drawn again when resized. */
function interlocked(cv: HTMLCanvasElement): () => void {
  const main = cv.getContext("2d");
  if (!main) return () => undefined;
  const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
  let g = main; // where to draw: the page, or the picture of everything that never moves
  let ground: HTMLCanvasElement | null = null;
  let W = 0, H = 0, scale = 1, A = 1, ox = 0, oy = 0, seam = 0, raf = 0, seen = true, now = 3; // a still drawing shows one block halfway across
  let moves: Move[] = [], holes = new Set<string>();

  // where things are ---------------------------------------------------------------------------
  const height = (l: number, i: number, j: number) => { // terraces, so neighbours of the same height read as one piece
    if (i < 0 || j < 0 || i >= SIDE || j >= SIDE) return -1;
    const v = 0.5 + 0.27 * Math.sin(i * 0.62 + l * 2.3 + 0.6) + 0.27 * Math.cos(j * 0.55 - i * 0.21 + l * 1.4);
    return A * 0.23 * (1 + Math.round(clamp(v) * 4));
  };
  const green = (l: number, i: number, j: number) => i - j >= seam - l + [2, 2, -1, -1][((j % 4) + 4) % 4]; // the teeth
  const inkOf = (l: number, i: number, j: number) => (green(l, i, j) ? GREEN : CREAM);
  const at = (i: number, j: number, l: number, z: number): Point => [ox + (i - j) * A, oy + l * GAP * A + ((i + j) * A) / 2 - z];

  // how a block is drawn -----------------------------------------------------------------------
  const fill = (color: string, ...points: Point[]) => {
    g.beginPath(); points.forEach(([x, y], n) => (n ? g.lineTo(x, y) : g.moveTo(x, y))); g.closePath();
    g.fillStyle = color; g.fill();
  };
  const seal = (color: string) => { g.strokeStyle = color; g.lineWidth = 0.6; g.stroke(); }; // hides hairlines between blocks
  const line = (color: string, a: Point, b: Point) => {
    g.strokeStyle = color; g.lineWidth = 1.1; g.beginPath(); g.moveTo(a[0], a[1]); g.lineTo(b[0], b[1]); g.stroke();
  };
  /** Lines between two edges: from a–b on one side to d–e on the other. */
  const rules = (color: string, width: number, n: number, a: Point, b: Point, d: Point, e: Point, first = 1) => {
    g.strokeStyle = color; g.lineWidth = width; g.lineCap = "square"; g.beginPath();
    for (let q = first; q < n; q++) {
      const u = q / n;
      g.moveTo(mix(a[0], d[0], u), mix(a[1], d[1], u)); g.lineTo(mix(b[0], e[0], u), mix(b[1], e[1], u));
    }
    g.stroke();
  };
  /** A block whose top is z high and whose sides run down by h. Edges only where the neighbour differs. */
  const column = (l: number, i: number, j: number, z: number, h: number, [face, ink]: Ink, edge: (x: number, y: number) => boolean = () => true) => {
    const a = at(i, j, l, z), b = at(i + 1, j, l, z), c = at(i + 1, j + 1, l, z), d = at(i, j + 1, l, z);
    const down = (p: Point): Point => [p[0], p[1] + h], n = Math.max(1, Math.round(h / 4));
    fill(face, d, c, down(c), down(d)); seal(face); rules(ink, 0.95, n, d, c, down(d), down(c));
    fill(ink, c, b, down(b), down(c)); rules(face, 0.6, n, c, b, down(c), down(b));
    fill(face, a, b, c, d); seal(face); rules(ink, 0.8, LINES, a, b, d, c, 0);
    if (edge(0, 1)) line(ink, d, c);
    if (edge(1, 0)) line(ink, b, c);
    if (edge(-1, 0)) line(ink, a, d);
    if (edge(0, -1)) line(ink, a, b);
  };
  const cell = (l: number, i: number, j: number) => {
    const hole = (x: number, y: number) => l === 0 && holes.has(key([x, y]));
    const h = hole(i, j) ? 0 : height(l, i, j), ink = inkOf(l, i, j);
    column(l, i, j, h, h + SLAB * A, ink, (x, y) => Math.abs(height(l, i + x, j + y) - h) > 0.5 || hole(i + x, j + y) || inkOf(l, i + x, j + y) !== ink);
  };
  /** The blocks of a layer that touch a box, back to front. */
  const each = (l: number, box: Box, f: (i: number, j: number) => void) => {
    for (let s = 0; s < 2 * SIDE - 1; s++) for (let i = Math.max(0, s - SIDE + 1); i <= Math.min(SIDE - 1, s); i++) {
      const [x, y] = at(i, s - i, l, 0);
      if (x + A >= box[0] && x - A <= box[2] && y + A * (1 + SLAB) >= box[1] && y - A <= box[3]) f(i, s - i);
    }
  };

  // what moves ---------------------------------------------------------------------------------
  /** Pick blocks near the seam that are in plain view, well apart from each other. */
  const plan = () => {
    moves = []; holes = new Set();
    const cream: Block[] = [], greens: Block[] = [];
    each(0, [W * 0.1, H * 0.1, W * 0.95, H * 0.95], (i, j) => {
      const off = i - j - seam, steps = Math.round(height(0, i, j) / A / 0.23);
      if (steps < 3 || steps > 4) return;
      if (off >= -5 && off <= -1 && !green(0, i, j)) cream.push([i, j]);
      if (off >= 2 && off <= 7 && green(0, i, j)) greens.push([i, j]);
    });
    const apart = (p: Block) => moves.every((m) => [m.from, m.to].every((q) => Math.abs(p[0] - q[0]) + Math.abs(p[1] - q[1]) > 2));
    const nearest = (list: Block[], y: number) => {
      const far = (p: Block) => Math.abs(at(p[0], p[1], 0, 0)[1] - y * H);
      return list.filter(apart).reduce<Block | null>((best, p) => (best && far(best) <= far(p) ? best : p), null);
    };
    for (const [y1, y2] of [[0.36, 0.3], [0.62, 0.72], [0.2, 0.5], [0.78, 0.42], [0.48, 0.85], [0.28, 0.6]]) {
      const from = nearest(cream, y1), to = nearest(greens, y2);
      if (from && to) moves.push({ from, to, at: 0 });
    }
    moves.forEach((m, n) => { m.at = (n * CYCLE) / moves.length; });
  };
  /** Draw everything that never moves once, to copy under each frame. */
  const bake = () => {
    ground = document.createElement("canvas"); ground.width = cv.width; ground.height = cv.height;
    const under = ground.getContext("2d");
    if (!under) return;
    g = under; g.setTransform(scale, 0, 0, scale, 0, 0); g.lineJoin = "round";
    for (let l = LAYERS - 1; l >= 0; l--) each(l, [0, 0, W, H], (i, j) => cell(l, i, j));
    g = main;
  };
  /** Draw again the few blocks around one that is changing. */
  const patch = (b: Block, live: Map<string, () => void>) => {
    const [x, y] = at(b[0], b[1], 0, 0), px = (v: number) => Math.round(v * scale) / scale;
    const box: Box = [px(x - A - 3), px(y - A * 3), px(x + A + 3), px(y + A * 1.7)];
    g.save(); g.beginPath(); g.rect(box[0], box[1], box[2] - box[0], box[3] - box[1]); g.clip();
    for (let l = LAYERS - 1; l >= 0; l--) each(l, box, (i, j) => { cell(l, i, j); if (l === 0) live.get(key([i, j]))?.(); });
    g.restore();
  };
  const fade = (alpha: number, f: () => void) => { if (alpha <= 0) return; g.globalAlpha = Math.min(1, alpha); f(); g.globalAlpha = 1; };

  const paint = (t: number) => {
    if (!ground) return;
    g.setTransform(1, 0, 0, 1, 0, 0); g.clearRect(0, 0, cv.width, cv.height); g.drawImage(ground, 0, 0);
    g.setTransform(scale, 0, 0, scale, 0, 0); g.lineJoin = "round";
    const up = A * 1.2, landed = 0.8 + TRIP, live = new Map<string, () => void>(), flying: [i: number, j: number, z: number, h: number][] = [];
    holes = new Set();
    for (const { from, to, at: start } of moves) {
      const [ai, aj] = from, [bi, bj] = to, ha = height(0, ai, aj), hb = height(0, bi, bj);
      const c = (t + CYCLE - start) % CYCLE, p = clamp((c - 0.8) / TRIP);
      if (c > 0 && c < landed + 3.2) { // the cream side: lift out, leave a gap, close the gap
        holes.add(key(from));
        live.set(key(from), () => {
          if (p < 0.24) {
            const z = ha + up * soft(p / 0.24);
            column(0, ai, aj, z, ha, CREAM); fade(c / 0.6, () => column(0, ai, aj, z, ha, HOT));
          } else { const h = ha * soft((c - landed - 1) / 2.2); if (h > 0.5) column(0, ai, aj, h, h, CREAM); }
        });
      }
      if (p >= 0.24 && p < 0.76) { const q = soft((p - 0.24) / 0.52), h = mix(ha, hb, q); flying.push([mix(ai, bi, q), mix(aj, bj, q), up + h, h]); }
      if (c < landed + 1.4 || c > CYCLE - 2.6) { // the green side: a gap opens, the block drops in, and it cools to green
        holes.add(key(to));
        live.set(key(to), () => {
          if (c > CYCLE - 2.6) { const h = hb * (1 - soft((c - CYCLE + 2.6) / 2.2)); if (h > 0.5) column(0, bi, bj, h, h, GREEN); }
          else if (p >= 0.76 && p < 1) column(0, bi, bj, hb + up * (1 - soft((p - 0.76) / 0.24)), hb, HOT);
          else if (p >= 1) { column(0, bi, bj, hb, hb, GREEN); fade(1 - (c - landed) / 1.3, () => column(0, bi, bj, hb, hb, HOT)); }
        });
      }
    }
    for (const m of moves) for (const b of [m.from, m.to]) if (live.has(key(b))) patch(b, live);
    for (const [i, j, z, h] of flying) column(0, i, j, z, h, HOT);
  };

  // size, and the clock ------------------------------------------------------------------------
  const size = () => {
    W = cv.clientWidth; H = cv.clientHeight;
    if (!W || !H) return;
    scale = Math.min(2, devicePixelRatio || 1); cv.width = Math.round(W * scale); cv.height = Math.round(H * scale);
    // the front corner stands on the floor of the picture, under the seam, and the rest runs off its edges
    A = Math.min(H * 0.096, Math.max(W * 0.097, H * 0.088)); ox = W * 0.63; oy = H - 10 - 8.72 * A - (SIDE * A) / 2; seam = 0;
    plan(); bake(); paint(now);
  };
  const step = (ms: number) => { now = ms / 1000; if (seen && W) paint(now); raf = requestAnimationFrame(step); };
  const resized = new ResizeObserver(size); resized.observe(cv); size();
  const shown = new IntersectionObserver((e) => { seen = e[e.length - 1].isIntersecting; }); shown.observe(cv);
  if (!still) raf = requestAnimationFrame(step);
  return () => { cancelAnimationFrame(raf); resized.disconnect(); shown.disconnect(); };
}

/** Fills whatever it is placed in. */
export function Interlocked() {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => (ref.current ? interlocked(ref.current) : undefined), []);
  return <canvas ref={ref} aria-hidden="true" />;
}
