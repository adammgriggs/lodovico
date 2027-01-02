import { clickToOriginY } from "./anchors";

// Where a click or a drag puts a symbol on the facsimile.
//
// Vertical: the nearest staff step (a line or a space, counting 0 as the
// bottom line). Steps above and below the staff are ledger positions. A clef
// snaps to the nearest line, because that line is the clef: position 0 is C1
// or the bottom line, 2 is G2, 4 is F3, 6 is C4 or F4.
//
// Sideways, the click keeps the pointer's x. Vertical snap still runs.
// Ligatures are not snapped: one staff step cannot describe them.
// Ink fitting is a separate step in the facsimile: by default placement is
// free sideways; holding Alt snaps to the ink.

export const POS_MIN = -12;
export const POS_MAX = 20;

export type StaffHit = {
  index: number;
  space: number;
  pos: number;
  /** Staff position before it was rounded to a line or a space. Clefs snap from this. */
  raw: number;
  snapY: number;
  x0: number;
  x1: number;
};

export type Place = {
  x: number;
  y: number;
  pos: number | null;
  anchor: number | null;
  st: StaffHit | null;
  snapped: boolean;
  free: boolean;
};

type RegionLike = {
  id?: string;
  kind?: string;
  x?: number;
  y?: number;
  w?: number;
  h?: number;
};

/** A ligature is several notes and is not placed on one staff step. */
export function storesPlace(cls: string): boolean {
  return !!cls && !cls.startsWith("ligature");
}

/** Nearest staff line (an even position). Exactly on a space, the line above wins. */
export function nearestLine(pos: number): number {
  if (!Number.isFinite(pos)) return 0;
  return 2 * Math.round(pos / 2);
}

function clampPos(pos: number): number {
  if (!Number.isFinite(pos)) return 0;
  if (pos < POS_MIN) return POS_MIN;
  if (pos > POS_MAX) return POS_MAX;
  return pos;
}

function num(v: unknown): number | null {
  const n = typeof v === "number" ? v : typeof v === "string" && v.trim() !== "" ? Number(v) : NaN;
  return Number.isFinite(n) ? n : null;
}

// Each staff line is a list of points. Sorting that list on every lookup
// was wasted work, so the sorted points are kept with the line itself.
const linePts = new WeakMap<object, [number, number][]>();

/** Sorted points of one staff line, prepared once and reused. */
export function sortedLinePoints(ln: unknown): [number, number][] | null {
  if (!Array.isArray(ln) || !ln.length) return null;
  const cached = linePts.get(ln);
  if (cached) return cached;
  const pts: [number, number][] = [];
  for (const p of ln) {
    if (!Array.isArray(p) || p.length < 2) continue;
    const px = num(p[0]);
    const py = num(p[1]);
    if (px == null || py == null) continue;
    pts.push([px, py]);
  }
  if (!pts.length) return null;
  pts.sort((a, b) => a[0] - b[0]);
  linePts.set(ln, pts);
  return pts;
}

/** Height of one staff-line polyline at image x. The sorted points are kept with the line. */
export function lineY(ln: unknown, x: number): number | null {
  const pts = sortedLinePoints(ln);
  if (!pts) return null;
  if (x <= pts[0][0]) return pts[0][1];
  for (let i = 1; i < pts.length; i++) {
    if (x <= pts[i][0]) {
      const [x0, y0] = pts[i - 1];
      const [x1, y1] = pts[i];
      return x1 === x0 ? y1 : y0 + ((y1 - y0) * (x - x0)) / (x1 - x0);
    }
  }
  return pts[pts.length - 1][1];
}

const staffEndsCache = new WeakMap<object, { x0: number; x1: number }>();

function staffEnds(st: any, lines: unknown[]): { x0: number; x1: number } {
  if (st && typeof st === "object") {
    const hit = staffEndsCache.get(st);
    if (hit) return hit;
  }
  let x0 = num(st?.x0);
  let x1 = num(st?.x1);
  if (x0 == null || x1 == null) {
    const xs: number[] = [];
    for (const ln of lines) {
      const pts = sortedLinePoints(ln);
      if (!pts) continue;
      for (const p of pts) xs.push(p[0]);
    }
    if (x0 == null) x0 = xs.length ? Math.min(...xs) : 0;
    if (x1 == null) x1 = xs.length ? Math.max(...xs) : x0;
  }
  const ends = { x0, x1 };
  if (st && typeof st === "object") staffEndsCache.set(st, ends);
  return ends;
}

/**
 * The staff nearest to (x, y): its space and the staff position of y (0 = bottom line).
 * reach is how many staff spaces from the middle still count. Notes use 6.
 * A carried rest may use a slightly wider reach so it catches the staff as readily.
 */
export function staffAt(layout: { staves?: unknown } | null, x: number, y: number, reach = 6): StaffHit | null {
  if (!layout || !Array.isArray(layout.staves) || !Number.isFinite(x) || !Number.isFinite(y)) return null;
  let best: (StaffHit & { d: number }) | null = null;
  for (let i = 0; i < layout.staves.length; i++) {
    const st = layout.staves[i] as any;
    const lines = st?.lines;
    if (!Array.isArray(lines) || lines.length < 5) continue;
    const top = lineY(lines[0], x);
    const bottom = lineY(lines[4], x);
    if (top == null || bottom == null) continue;
    const space = (bottom - top) / 4;
    if (!(space > 1) || !Number.isFinite(space)) continue;
    const ends = staffEnds(st, lines);
    if (x < ends.x0 - 3 * space || x > ends.x1 + 3 * space) continue;
    const mid = (top + bottom) / 2;
    const d = Math.abs(y - mid);
    if (d > reach * space) continue;
    const raw = (bottom - y) / (space / 2);
    const pos = clampPos(Math.round(raw));
    const snapY = bottom - (pos * space) / 2;
    if (!Number.isFinite(snapY) || !Number.isFinite(raw)) continue;
    if (!best || d < best.d) best = { index: i, space, pos, raw, snapY, x0: ends.x0, x1: ends.x1, d };
  }
  if (!best) return null;
  return { index: best.index, space: best.space, pos: best.pos, raw: best.raw, snapY: best.snapY, x0: best.x0, x1: best.x1 };
}

export function yForPos(st: StaffHit, pos: number): number {
  return st.snapY + ((st.pos - pos) * st.space) / 2;
}

/**
 * The five-line staff itself, in image pixels: the top line and the bottom line.
 * staffAt's snapY is the snapped height of the queried point, not the bottom
 * line, so the staff band is rebuilt from that point's staff position.
 */
export function staffBandY(st: StaffHit): { top: number; bottom: number } {
  const bottom = yForPos(st, 0);
  const top = yForPos(st, 8);
  return { top, bottom };
}

/** Ledger lines outside the staff. The space just beyond the staff has none. */
export function ledgerPositions(pos: number): number[] {
  const out: number[] = [];
  if (!Number.isFinite(pos)) return out;
  if (pos >= 10) for (let p = 10; p <= pos && p <= 24; p += 2) out.push(p);
  if (pos <= -2) for (let p = -2; p >= pos && p >= -16; p -= 2) out.push(p);
  return out;
}

/**
 * The staff positions at which the editor may draw each kind of rest.
 * 0 is the bottom line, 2, 4 and 6 are the next lines up, and 8 is the top line.
 * Every rest drawing is anchored to a line, and every allowed position keeps
 * the drawing within the five staff lines:
 * - a semibreve rest hangs below its line;
 * - a breve rest rises to the next line, filling one space;
 * - minim and shorter rests stand on their line;
 * - a longa rest (perfect or imperfect) is centred on its line and fills two spaces;
 * - the maxima rest drawing rises two spaces above its line and extends one below.
 * These positions only control the drawing. They do not change the reader's labels.
 * An empty list means the symbol is not a rest with these restrictions.
 */
export function validRestPositions(cls: string): readonly number[] {
  const base = (cls || "").endsWith(".colored") ? cls.slice(0, -8) : cls;
  switch (base) {
    case "rest.semibrevis": return [2, 4, 6, 8];
    // A breve rest hangs from a line, so the top line is not offered.
    case "rest.brevis": return [0, 2, 4, 6];
    // Minim and shorter rests sit on a line, and prints do set them on the
    // top line as well, so every line from the bottom to the top is allowed.
    case "rest.minima":
    case "rest.semiminima":
    case "rest.fusa":
    case "rest.semifusa": return [0, 2, 4, 6, 8];
    case "rest.longa":
    case "rest.longa.perfecta":
    case "rest.longa.imperfecta": return [2, 4, 6];
    case "rest.maxima": return [2, 4];
    default: return [];
  }
}

/** Closest allowed line for a rest, or null for other symbols. Halfway between two lines, choose the upper one. */
export function nearestRestPos(cls: string, pos: number): number | null {
  const valid = validRestPositions(cls);
  if (!valid.length) return null;
  if (!Number.isFinite(pos)) pos = 4;
  let best = valid[0];
  for (const p of valid) {
    if (Math.abs(p - pos) <= Math.abs(best - pos)) best = p;
  }
  return best;
}

/** Notes snap within 6 staff spaces of the staff middle. A carried rest uses 8. */
const REST_REACH = 8;

/**
 * The staff a carried rest should snap to. The rest's own line is tried
 * first, then the box middle, with a reach at least as wide as a note's.
 */
export function staffForRest(layout: { staves?: unknown } | null, x: number, lineY: number, boxY: number): StaffHit | null {
  return staffAt(layout, x, lineY, REST_REACH) || staffAt(layout, x, boxY, REST_REACH);
}

/**
 * The next allowed position when the person moves a rest up (positive delta) or down.
 * An older rest that sits between allowed lines first moves to the nearest allowed one.
 * At the edge of the staff the rest stays on the last allowed line.
 */
export function stepRestPos(cls: string, pos: number, delta: number): number | null {
  const valid = validRestPositions(cls);
  if (!valid.length) return null;
  if (!valid.includes(pos)) return nearestRestPos(cls, pos);
  if (Math.abs(delta) > 1) return nearestRestPos(cls, pos + delta);
  const i = valid.indexOf(pos) + Math.sign(delta);
  return valid[Math.max(0, Math.min(valid.length - 1, i))];
}

type RestBox = { x: number; y: number; w: number; h: number };

/**
 * Carry or nudge a rest by translating the line on which its drawing is anchored.
 * Rest boxes are often taller above that line than below it (or the reverse),
 * so the box keeps its existing distance from the drawing instead of being recentred.
 */
export function moveRestBox(
  cls: string, box: RestBox, currentPos: number, dx: number, dy: number,
  layout: { staves?: unknown } | null, nextPos?: number,
): { box: RestBox; pos: number } | null {
  if (!validRestPositions(cls).length) return null;
  const cx = box.x + box.w / 2, cy = box.y + box.h / 2;
  const old = staffForRest(layout, cx, cy, cy);
  const anchor = old ? yForPos(old, currentPos) : cy;
  const target = staffForRest(layout, cx + dx, anchor + dy, cy + dy);
  if (!target) return null;
  // Always land on the nearest allowed line for this rest, the same firm
  // jump a note makes onto the nearest staff step.
  const pos = nextPos ?? nearestRestPos(cls, target.raw)!;
  return { box: { ...box, x: box.x + dx, y: box.y + yForPos(target, pos) - anchor }, pos };
}

/**
 * Move a note by its head rather than by the middle of its box.
 * A breve box is often taller than it is wide, and a reader box may sit a
 * little above or below the printed head. Snapping the box middle then puts
 * the head on the wrong line or space. The stored staff position names the
 * head when the person has already set it.
 */
export function moveNoteBox(
  box: { x: number; y: number; w: number; h: number },
  currentPos: number | null | undefined,
  dx: number,
  dy: number,
  layout: { staves?: unknown } | null,
): { box: { x: number; y: number; w: number; h: number }; pos: number; x: number; y: number } | null {
  const cx = box.x + box.w / 2, cy = box.y + box.h / 2;
  const old = staffAt(layout, cx, cy);
  const head = old && typeof currentPos === "number" && Number.isFinite(currentPos)
    ? yForPos(old, currentPos)
    : cy;
  const target = staffAt(layout, cx + dx, head + dy) || staffAt(layout, cx + dx, cy + dy);
  if (!target) return null;
  const pos = clampPos(Math.round(target.raw));
  const snapY = yForPos(target, pos);
  return {
    box: { x: box.x + dx, y: box.y + (snapY - head), w: box.w, h: box.h },
    pos,
    x: cx + dx,
    y: snapY,
  };
}

export function placeAt(
  cls: string,
  x: number,
  y: number,
  layout: { staves?: unknown } | null,
  regions: RegionLike[] | null,
  opts?: { alt?: boolean; excludeId?: string | null },
): Place {
  const fx = Number.isFinite(x) ? x : 0;
  const fy = Number.isFinite(y) ? y : 0;
  const alt = !!(opts && opts.alt);
  let st: StaffHit | null = null;
  try {
    st = staffAt(layout, fx, fy);
    // A rest click is aimed at the ink the eye sees. Move that click onto
    // the rest's hanging or standing line before the staff snap runs.
    if (st && (cls || "").startsWith("rest.")) {
      const originY = clickToOriginY(cls, fy, st.space);
      st = staffAt(layout, fx, originY) || st;
    }
  } catch {
    st = null;
  }
  // A ligature keeps the click, including the staff (so its box can be sized), and does not snap.
  if (!storesPlace(cls)) return { x: fx, y: fy, pos: null, anchor: null, st, snapped: false, free: false };
  if (!st) return { x: fx, y: fy, pos: null, anchor: null, st: null, snapped: false, free: alt };
  // The sideways place is the one the caller already chose: the pointer, or
  // the ink fit when Alt asked for it. Vertical snap still runs, so the sign
  // sits on a line or a space.
  let pos = st.pos;
  const raw = typeof st.raw === "number" ? st.raw : st.pos;
  // Round to a line from the real height, not from an already-rounded step.
  // Rounding twice sent a G clef that was just above the G line up to the next line.
  if (cls.startsWith("clef.")) pos = nearestLine(raw);
  // A G clef (clef.G or clef.G2) clicked near the G line sits on that line
  // (position 2), never in the space above or below it.
  if (cls === "clef.G" || cls === "clef.G2" || cls.startsWith("clef.G")) {
    if (Math.abs(raw - 2) <= 1.25) pos = 2;
  }
  // A mensuration sign or a proportion figure is centred on the middle line.
  if (cls.startsWith("mensur.") || cls.startsWith("proport.")) pos = 4;
  pos = clampPos(pos);
  // Rests go to an allowed line inside the staff, even when Alt keeps the
  // sideways position free.
  const restPos = nearestRestPos(cls, raw);
  if (restPos != null) pos = restPos;
  if (cls.startsWith("clef.")) pos = nearestLine(clampPos(pos));
  if ((cls === "clef.G" || cls === "clef.G2" || cls.startsWith("clef.G")) && Math.abs(raw - 2) <= 1.25) {
    pos = 2;
  }
  const ySnap = yForPos(st, pos);
  if (!Number.isFinite(fx) || !Number.isFinite(ySnap)) {
    return { x: fx, y: fy, pos: null, anchor: null, st, snapped: false, free: false };
  }
  return { x: fx, y: ySnap, pos, anchor: pos, st, snapped: true, free: alt };
}
