// Where a click or a drag puts a symbol on the facsimile.
//
// Vertical: the nearest staff step (a line or a space, counting 0 as the
// bottom line). Steps above and below the staff are ledger positions. A clef
// snaps to the nearest line, because that line is the clef: position 0 is C1
// or the bottom line, 2 is G2, 4 is F3, 6 is C4 or F4.
//
// Horizontal: a grid of half a staff space. The grid starts at the nearest
// symbol already on that staff to the left of the pointer, so later notes
// stay on the same ticks as the notes before them. If nothing sits to the
// left, the grid starts at the left end of the staff. If the pointer is
// within 0.4 staff spaces of the centre of another symbol on the same staff,
// that centre wins over the grid, so a dot or an accidental can line up with
// a note and stacked rests share one upright line.
//
// Alt turns both snaps off. The point is used as given and no staff position
// is stored. Ligatures are not snapped: one staff step cannot describe them.

export const MAGNET_SPACES = 0.4;
export const GRID_SPACES = 0.5;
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

function lineY(ln: unknown, x: number): number | null {
  if (!Array.isArray(ln) || !ln.length) return null;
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

function staffEnds(st: any, lines: unknown[]): { x0: number; x1: number } {
  let x0 = num(st?.x0);
  let x1 = num(st?.x1);
  if (x0 == null || x1 == null) {
    const xs: number[] = [];
    for (const ln of lines) {
      if (!Array.isArray(ln)) continue;
      for (const p of ln) {
        if (Array.isArray(p)) {
          const px = num(p[0]);
          if (px != null) xs.push(px);
        }
      }
    }
    if (x0 == null) x0 = xs.length ? Math.min(...xs) : 0;
    if (x1 == null) x1 = xs.length ? Math.max(...xs) : x0;
  }
  return { x0, x1 };
}

/** The staff nearest to (x, y): its space and the staff position of y (0 = bottom line). */
export function staffAt(layout: { staves?: unknown } | null, x: number, y: number): StaffHit | null {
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
    if (d > 6 * space) continue;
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

function centresOnStaff(layout: { staves?: unknown } | null, regions: RegionLike[] | null, staffIndex: number, excludeId: string | null): { id: string; x: number }[] {
  const out: { id: string; x: number }[] = [];
  if (!Array.isArray(regions)) return out;
  for (const r of regions) {
    if (!r || (r.kind && r.kind !== "symbol")) continue;
    const id = r.id == null ? "" : String(r.id);
    if (excludeId && id === excludeId) continue;
    const x = num(r.x);
    const y = num(r.y);
    const w = num(r.w);
    const h = num(r.h);
    if (x == null || y == null || w == null || h == null || w <= 0 || h <= 0) continue;
    let st: StaffHit | null = null;
    try {
      st = staffAt(layout, x + w / 2, y + h / 2);
    } catch {
      st = null;
    }
    if (!st || st.index !== staffIndex) continue;
    out.push({ id, x: x + w / 2 });
  }
  return out;
}

/** Grid of half a staff space, then a magnetic pull to a neighbour's centre. */
export function snapX(x: number, space: number, x0: number, neighbours: { id?: string; x: number }[] | null): number {
  if (!Number.isFinite(x) || !(space > 1)) return Number.isFinite(x) ? x : 0;
  const half = space * GRID_SPACES;
  // Start the grid at the nearest symbol to the left, so a drifted run of
  // notes still lands on half-space ticks from the note before it. The left
  // end of the staff is used only when nothing sits to the left.
  const fallback = Number.isFinite(x0) ? x0 : 0;
  let origin = fallback;
  let left: number | null = null;
  for (const n of neighbours || []) {
    if (!n || !Number.isFinite(n.x) || n.x > x) continue;
    if (left == null || n.x > left) left = n.x;
  }
  if (left != null) origin = left;
  const grid = origin + Math.round((x - origin) / half) * half;
  const reach = MAGNET_SPACES * space;
  const hits: { id: string; x: number; d: number }[] = [];
  for (const n of neighbours || []) {
    if (!n || !Number.isFinite(n.x)) continue;
    const d = Math.abs(x - n.x);
    if (d <= reach + 1e-6) hits.push({ id: n.id == null ? "" : String(n.id), x: n.x, d });
  }
  if (!hits.length) return grid;
  hits.sort((a, b) => a.d - b.d || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0));
  return hits[0].x;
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
  const excludeId = (opts && opts.excludeId) || null;
  let st: StaffHit | null = null;
  try {
    st = staffAt(layout, fx, fy);
  } catch {
    st = null;
  }
  // A ligature keeps the click, including the staff (so its box can be sized), and does not snap.
  if (!storesPlace(cls)) return { x: fx, y: fy, pos: null, anchor: null, st, snapped: false, free: false };
  if (!st) return { x: fx, y: fy, pos: null, anchor: null, st: null, snapped: false, free: alt };
  if (alt) return { x: fx, y: fy, pos: null, anchor: null, st, snapped: false, free: true };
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
  if (cls.startsWith("clef.")) pos = nearestLine(clampPos(pos));
  if ((cls === "clef.G" || cls === "clef.G2" || cls.startsWith("clef.G")) && Math.abs(raw - 2) <= 1.25) {
    pos = 2;
  }
  const ySnap = yForPos(st, pos);
  let xSnap = fx;
  try {
    xSnap = snapX(fx, st.space, st.x0, centresOnStaff(layout, regions, st.index, excludeId));
  } catch {
    xSnap = fx;
  }
  if (!Number.isFinite(xSnap) || !Number.isFinite(ySnap)) {
    return { x: fx, y: fy, pos: null, anchor: null, st, snapped: false, free: false };
  }
  return { x: xSnap, y: ySnap, pos, anchor: pos, st, snapped: true, free: false };
}
