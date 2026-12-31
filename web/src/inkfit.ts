// Best-fit placement of a symbol on the page ink.
//
// When the person clicks to put a sign down, Lodovico looks at the dark ink
// near the click and slides the sign onto that ink. A note uses a
// centre-surround score on a note-head window, after the staff lines are
// taken out, so a stem or a line cannot pull the head off the pitch.
// Other signs are centred on the ink blob inside the class box.
//
// The functions here only look at arrays of darkness in image pixels. The
// facsimile pane fills those arrays from the native page image.

export type InkImage = {
  width: number;
  height: number;
  /** Darkness 0 (paper) to 1 (ink), row-major. */
  data: ArrayLike<number>;
};

export type FitResult = {
  x: number;
  y: number;
  found: boolean;
  score?: number;
  stemUp?: boolean;
};

export type NoteFitOpts = {
  /** Staff-line y values in the same coordinates as the click. */
  lineYs?: number[];
  /** Half-thickness of a staff line, in staff spaces. Default 0.12. */
  lineThickness?: number;
  /** Half-width of the head window, in staff spaces. A breve needs a taller window. */
  headRx?: number;
  /** Half-height of the head window, in staff spaces. */
  headRy?: number;
};

const HEAD_RX = 0.6;
const HEAD_RY = 0.45;
/** A breve is a tall rectangle, so the diamond-sized window sits on its rim instead of its middle. */
const BREVE_RX = 0.52;
const BREVE_RY = 0.78;
const RING_RX = 1.0;
const RING_RY = 0.75;
const STEM_STRIP = 0.12;
const SEARCH_X = 0.6;
const SEARCH_Y = 0.5;
const SCORE_MIN = 0.35;
const STABLE_MOVE = 0.3;
const STABLE_GAIN = 1.15;

function at(img: InkImage, x: number, y: number): number {
  const ix = Math.round(x);
  const iy = Math.round(y);
  if (ix < 0 || iy < 0 || ix >= img.width || iy >= img.height) return 0;
  const v = img.data[iy * img.width + ix];
  return typeof v === "number" && Number.isFinite(v) ? v : 0;
}

function copyInk(img: InkImage): { width: number; height: number; data: Float32Array } {
  const data = new Float32Array(img.width * img.height);
  for (let i = 0; i < data.length; i++) {
    const v = img.data[i];
    data[i] = typeof v === "number" && Number.isFinite(v) ? v : 0;
  }
  return { width: img.width, height: img.height, data };
}

/**
 * Take thin staff lines out of a darkness patch. A head that crosses a line
 * is taller than the line, so its ink stays.
 */
export function suppressStaffLines(img: InkImage, lineYs: number[], space: number, thicknessSp = 0.12): InkImage {
  if (!(space > 1) || !lineYs.length) return img;
  const thick = Math.max(1, thicknessSp * space);
  const band = Math.max(1, Math.round(thick));
  const maxRun = Math.max(2, Math.round(2 * thick) + 1);
  const out = copyInk(img);
  for (const lineY of lineYs) {
    if (!Number.isFinite(lineY)) continue;
    const yc = Math.round(lineY);
    for (let x = 0; x < out.width; x++) {
      let y0 = yc;
      let y1 = yc;
      while (y0 > 0 && at(out, x, y0 - 1) >= 0.35) y0--;
      while (y1 < out.height - 1 && at(out, x, y1 + 1) >= 0.35) y1++;
      const run = y1 - y0 + 1;
      const onLine = yc >= 0 && yc < out.height && at(out, x, yc) >= 0.35;
      if (!onLine && run > maxRun) continue;
      if (run > maxRun) continue;
      const ya = Math.max(0, yc - band);
      const yb = Math.min(out.height - 1, yc + band);
      for (let y = ya; y <= yb; y++) out.data[y * out.width + x] = 0;
    }
  }
  return out;
}

function ellipseMean(
  img: InkImage,
  cx: number,
  cy: number,
  rx: number,
  ry: number,
  skip?: (x: number, y: number) => boolean,
): number {
  if (!(rx > 0) || !(ry > 0)) return 0;
  let sum = 0;
  let n = 0;
  const x0 = Math.floor(cx - rx), x1 = Math.ceil(cx + rx);
  const y0 = Math.floor(cy - ry), y1 = Math.ceil(cy + ry);
  for (let y = y0; y <= y1; y++) {
    for (let x = x0; x <= x1; x++) {
      const dx = (x - cx) / rx;
      const dy = (y - cy) / ry;
      if (dx * dx + dy * dy > 1) continue;
      if (skip && skip(x, y)) continue;
      sum += at(img, x, y);
      n++;
    }
  }
  return n ? sum / n : 0;
}

/** How much dark ink sits inside a note-head ellipse centred at (cx, cy). */
export function noteheadInk(img: InkImage, cx: number, cy: number, space: number): number {
  const rx = HEAD_RX * space;
  const ry = HEAD_RY * space;
  if (!(rx > 0) || !(ry > 0)) return 0;
  let sum = 0;
  const x0 = Math.floor(cx - rx), x1 = Math.ceil(cx + rx);
  const y0 = Math.floor(cy - ry), y1 = Math.ceil(cy + ry);
  for (let y = y0; y <= y1; y++) {
    for (let x = x0; x <= x1; x++) {
      const dx = (x - cx) / rx;
      const dy = (y - cy) / ry;
      if (dx * dx + dy * dy <= 1) sum += at(img, x, y);
    }
  }
  return sum;
}

/**
 * Centre-surround score: mean ink in the head ellipse minus mean ink in the
 * ring around it. A thin vertical strip is left out of the ring so a stem
 * does not lower the score of a true head.
 */
export function noteheadScore(img: InkImage, cx: number, cy: number, space: number, opts?: NoteFitOpts): number {
  const rx = opts?.headRx && opts.headRx > 0 ? opts.headRx : HEAD_RX;
  const ry = opts?.headRy && opts.headRy > 0 ? opts.headRy : HEAD_RY;
  const irx = rx * space, iry = ry * space;
  const orx = Math.max(RING_RX, rx + 0.4) * space, ory = Math.max(RING_RY, ry + 0.3) * space;
  const strip = STEM_STRIP * space;
  const inner = ellipseMean(img, cx, cy, irx, iry);
  const ring = ellipseMean(img, cx, cy, orx, ory, (x, y) => {
    const dx = (x - cx) / irx;
    const dy = (y - cy) / iry;
    if (dx * dx + dy * dy <= 1) return true;
    return Math.abs(x - cx) <= strip;
  });
  return inner - ring;
}

/**
 * Search near the click for the note-head place with the best centre-surround
 * score. Horizontal reach is 0.6 staff spaces; vertical reach is 0.5.
 * Steps are one image pixel. A score of 0.35 or less keeps the click.
 */
export function fitNotehead(img: InkImage, clickX: number, clickY: number, space: number, opts?: NoteFitOpts): FitResult {
  if (!(space > 1) || !Number.isFinite(clickX) || !Number.isFinite(clickY)) {
    return { x: clickX, y: clickY, found: false, score: 0 };
  }
  const prepared = opts?.lineYs?.length
    ? suppressStaffLines(img, opts.lineYs, space, opts.lineThickness ?? 0.12)
    : img;
  const dxMax = Math.round(SEARCH_X * space);
  const dyMax = Math.round(SEARCH_Y * space);
  let best = -Infinity;
  let bx = clickX, by = clickY;
  const consider = (x: number, y: number) => {
    const score = noteheadScore(prepared, x, y, space, opts);
    if (score > best) {
      best = score;
      bx = x;
      by = y;
    }
  };
  // Coarse pass every 2 image pixels, then a 1-pixel pass around the best place.
  for (let dy = -dyMax; dy <= dyMax; dy += 2) {
    for (let dx = -dxMax; dx <= dxMax; dx += 2) consider(clickX + dx, clickY + dy);
  }
  const fx0 = Math.max(clickX - dxMax, bx - 2);
  const fx1 = Math.min(clickX + dxMax, bx + 2);
  const fy0 = Math.max(clickY - dyMax, by - 2);
  const fy1 = Math.min(clickY + dyMax, by + 2);
  for (let y = fy0; y <= fy1; y++) {
    for (let x = fx0; x <= fx1; x++) consider(x, y);
  }
  if (!(best > SCORE_MIN)) return { x: clickX, y: clickY, found: false, score: best };
  return { x: bx, y: by, found: true, score: best };
}

/** Window size for a note head. A breve is taller than a diamond, so it uses its own window. */
export function noteFitWindow(cls: string): { headRx: number; headRy: number } | undefined {
  const base = (cls || "").endsWith(".colored") ? cls.slice(0, -8) : cls;
  if (base === "note.brevis") return { headRx: BREVE_RX, headRy: BREVE_RY };
  return undefined;
}

export type StableHead = {
  x: number;
  y: number;
  score: number;
  clickX: number;
  clickY: number;
  found: boolean;
};

/**
 * Keep the last hover head unless the cursor has moved more than 0.3 staff
 * spaces, or the new score beats the old one by more than 15%.
 */
export function stableNotehead(prev: StableHead | null, next: FitResult, clickX: number, clickY: number, space: number): FitResult {
  if (!prev || !prev.found) return next;
  if (!(space > 1)) return next;
  const moved = Math.hypot(clickX - prev.clickX, clickY - prev.clickY);
  if (moved > STABLE_MOVE * space) return next;
  const nextScore = typeof next.score === "number" ? next.score : 0;
  if (next.found && nextScore > prev.score * STABLE_GAIN) return next;
  return { x: prev.x, y: prev.y, found: true, score: prev.score };
}

/** True when ink above the head clearly beats ink below, or the reverse. */
export function stemFromInk(img: InkImage, headX: number, headY: number, space: number): boolean | undefined {
  const reach = 3.2 * space;
  const halfW = 0.25 * space;
  let above = 0, below = 0;
  for (let y = 1; y <= reach; y++) {
    for (let x = -halfW; x <= halfW; x++) {
      above += at(img, headX + x, headY - y);
      below += at(img, headX + x, headY + y);
    }
  }
  if (above > below * 1.4 && above > space) return true;
  if (below > above * 1.4 && below > space) return false;
  return undefined;
}

/**
 * Centre a non-note sign on the ink blob inside its class box around the click.
 * If no ink is found, the click is kept.
 */
export function fitBlob(
  img: InkImage,
  clickX: number,
  clickY: number,
  left: number,
  right: number,
  above: number,
  below: number,
): FitResult {
  const x0 = Math.floor(clickX - left);
  const x1 = Math.ceil(clickX + right);
  const y0 = Math.floor(clickY - above);
  const y1 = Math.ceil(clickY + below);
  let mass = 0, sx = 0, sy = 0;
  for (let y = y0; y <= y1; y++) {
    for (let x = x0; x <= x1; x++) {
      const v = at(img, x, y);
      if (v < 0.35) continue;
      mass += v;
      sx += x * v;
      sy += y * v;
    }
  }
  if (!(mass > 1)) return { x: clickX, y: clickY, found: false };
  return { x: sx / mass, y: sy / mass, found: true };
}

/** Interpolate a staff-line polyline at image x. */
export function lineYAt(line: unknown, x: number): number | null {
  if (!Array.isArray(line) || !line.length) return null;
  const pts: [number, number][] = [];
  for (const p of line) {
    if (!Array.isArray(p) || p.length < 2) continue;
    const px = Number(p[0]);
    const py = Number(p[1]);
    if (!Number.isFinite(px) || !Number.isFinite(py)) continue;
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
