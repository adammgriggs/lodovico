// Which confirmed symbols the bottom staff pane shows, and where they sit.
//
// The pane draws one staff line: the current piece, as the person has
// confirmed it, up to the symbol they are working on. A symbol counts as
// confirmed when its status is not "suggested". Bar lines are left out.
// Rests keep the staff position stored on the region (or in the reading);
// they are never moved to a default height. An accidental the editor
// supplied is marked so the pane can draw it above the note; a printed
// accidental stays beside the note. A dot sits close to the note before it,
// and a printed accidental sits close to the note after it. Key-signature
// accidentals keep the ordinary step.
import type { Layout, PageReading, Region, ScorePiece, SymbolReading } from "./api";
import { staffAt } from "./snap";
import { printedStemUp } from "./viewer/overlays";
import { FOLLOW_SECONDS, recenterHorizontal } from "./viewer/inset";

/** The bottom pane is called Fair copy. */
export const STAFF_PANE_TITLE = "Fair copy";

/** Staff space used when the pane draws the flattened staff, in SVG units. */
export const STAFF_PANE_SP = 10;

/**
 * Equal step from one symbol to the next, in staff spaces. A little tighter
 * than a modern engraved line, close to a printed source. Slim Petrucci heads
 * are about 1.1 staff spaces wide, so this step still leaves a gap.
 */
export const STAFF_STEP = 1.7;
export const STAFF_CLEF_STEP = 2.4;
export const STAFF_MAXIMA_STEP = 2.2;

/**
 * Step from a note to the augmentation dot that belongs to it, in staff
 * spaces. The ordinary step of 1.7 left a wide gap after the note head.
 * One staff space keeps the dot close, with a small gap still visible.
 */
export const STAFF_DOT_STEP = 1.0;

/**
 * Step from a printed accidental to the note after it, in staff spaces.
 * Key-signature accidentals keep the ordinary step. A printed accidental
 * belongs with the following note, so it sits closer than 1.7.
 */
export const STAFF_PRINTED_ACCIDENTAL_STEP = 1.15;

/**
 * How far Fair copy lifts a ficta accidental above its note, in staff spaces.
 * The old lift of 2.4 left the sign high above the staff. 1.5 sits nearer
 * the note, with a small gap above the diamond.
 */
export const STAFF_FICTA_LIFT = 1.5;

/**
 * When the stem goes up, Fair copy moves the ficta accidental this far to
 * the right, in staff spaces, so the sign does not sit on the stem or the
 * flag. The stem itself stays centred on the note.
 */
export const STAFF_FICTA_SIDE = 1.4;

export { FOLLOW_SECONDS };

export type StaffMemory = { pageId: string; staff: number } | null;

export type StaffMark = {
  id: string;
  pageId: string;
  cls: string;
  pos: number;
  x: number;
  carried?: boolean;
  editorialAbove?: string | null;
  current?: boolean;
  /** Printed stem direction. Undefined when it cannot be told, or the mark is not a stemmed note. */
  stemUp?: boolean;
};

export type StaffLine = {
  pieceName: string;
  staff: number;
  pageId: string;
  marks: StaffMark[];
  currentId: string | null;
  width: number;
};

const ACC_CLS: Record<string, string> = {
  s: "accid.sharp",
  f: "accid.flat",
  n: "accid.natural",
  ss: "accid.dblsharp",
  x: "accid.dblsharp",
  ff: "accid.dblflat",
};

/** A suggestion is not yet confirmed. A missing status is treated as confirmed. */
export function isConfirmed(r: { status?: string } | null | undefined): boolean {
  return !!r && r.status !== "suggested";
}

export function isBarLine(cls: string | undefined): boolean {
  return !!cls && (cls === "barLine" || cls.startsWith("barLine."));
}

export function isEditorialAccidental(r: { cls?: string; intent?: string } | null | undefined): boolean {
  return !!r && (r.cls || "").startsWith("accid.") && r.intent === "emendation";
}

/** The piece that holds this page, or null when the page is in no named piece. */
export function pieceForPage(pieces: ScorePiece[] | undefined, pageId: string | null): ScorePiece | null {
  if (!pageId || !pieces) return null;
  return pieces.find((p) => Array.isArray(p.pages) && p.pages.includes(pageId)) || null;
}

/** Pages of the current piece, in piece order. Falls back to the current page alone. */
export function piecePageIds(pieces: ScorePiece[] | undefined, pageId: string | null, allPageIds: string[]): string[] {
  const piece = pieceForPage(pieces, pageId);
  if (piece && piece.pages.length) {
    const known = new Set(allPageIds);
    const ordered = piece.pages.filter((id) => known.has(id));
    if (ordered.length) return ordered;
  }
  return pageId ? [pageId] : [];
}

function readingOf(readings: Record<string, PageReading | null | undefined>, pageId: string, id: string): SymbolReading | undefined {
  return readings[pageId]?.symbols?.[id];
}

/** Staff index of a symbol: layout first, then the reading (the reading counts from 1). */
export function staffIndexOf(r: Region, layout: Layout | null | undefined, reading?: SymbolReading): number | null {
  const cx = r.x + r.w / 2, cy = r.y + r.h / 2;
  const hit = staffAt(layout || null, cx, cy);
  if (hit) return hit.index;
  if (reading && typeof reading.staff === "number" && reading.staff >= 1) return reading.staff - 1;
  return null;
}

/**
 * Staff position to draw. The person's stored position wins, then the reading.
 * A rest is never given a default height: if neither value is stored, the
 * box on the page is measured against the staff, which is still the source place.
 */
export function storedStaffPos(r: Region, layout: Layout | null | undefined, reading?: SymbolReading): number | null {
  if (typeof r.pos === "number" && Number.isFinite(r.pos)) return r.pos;
  if (reading && typeof reading.pos === "number" && Number.isFinite(reading.pos)) return reading.pos;
  const hit = staffAt(layout || null, r.x + r.w / 2, r.y + r.h / 2);
  return hit ? hit.pos : null;
}

function symbolsOnPage(regions: Region[], pageId: string): Region[] {
  return regions.filter((r) => r.page_id === pageId && r.kind === "symbol" && r.cls);
}

function staffCount(layout: Layout | null | undefined, regions: Region[], pageId: string, reading: PageReading | null | undefined): number {
  if (layout && Array.isArray(layout.staves) && layout.staves.length) return layout.staves.length;
  if (reading && reading.staves > 0) return reading.staves;
  let max = -1;
  for (const r of symbolsOnPage(regions, pageId)) {
    const i = staffIndexOf(r, layout, reading?.symbols[r.id]);
    if (i != null && i > max) max = i;
  }
  return max + 1;
}

function symbolsOnStaff(regions: Region[], pageId: string, staff: number, layout: Layout | null | undefined, reading: PageReading | null | undefined): Region[] {
  return symbolsOnPage(regions, pageId)
    .filter((r) => staffIndexOf(r, layout, reading?.symbols[r.id]) === staff)
    .sort((a, b) => a.x - b.x || a.y - b.y || a.id.localeCompare(b.id));
}

function signatureAlter(sig: Record<string, string>, letter: string | undefined): string | null {
  if (!letter) return null;
  return sig[letter] || null;
}

function soundingDiffers(accidGes: string | null | undefined, sig: string | null): boolean {
  const ges = accidGes || null;
  const fromSig = sig || null;
  if (!ges && !fromSig) return false;
  if (ges === "n" && !fromSig) return false;
  return ges !== fromSig;
}

function accidClass(code: string | null | undefined): string | null {
  if (!code) return null;
  return ACC_CLS[code] || null;
}

function clefClass(shape: string | undefined): string {
  if (shape === "F") return "clef.F";
  if (shape === "G") return "clef.G";
  return "clef.C";
}

type WalkItem = { region: Region; staff: number; pageId: string };

/**
 * Walk the piece in reading order and collect the confirmed symbols to draw.
 * When a symbol is selected, the walk starts at the beginning of the piece
 * and stops at that symbol. When nothing is selected, only the current
 * page's last staff (or the first staff) is shown.
 */
export function collectStaffLine(opts: {
  pieces?: ScorePiece[];
  pageIds: string[];
  pageId: string | null;
  regionId: string | null;
  lastStaff: StaffMemory;
  regions: Region[];
  layouts: Record<string, Layout | null | undefined>;
  readings: Record<string, PageReading | null | undefined>;
}): StaffLine {
  const { pieces, pageIds, pageId, regionId, lastStaff, regions, layouts, readings } = opts;
  const piece = pieceForPage(pieces, pageId);
  const pages = piecePageIds(pieces, pageId, pageIds);
  const selected = regionId ? regions.find((r) => r.id === regionId) : undefined;
  const selectedPage = selected?.page_id || pageId;
  const selectedLayout = selectedPage ? layouts[selectedPage] : null;
  const selectedReading = selected ? readingOf(readings, selected.page_id, selected.id) : undefined;
  let staff = 0;
  let stopPage = pageId;
  let stopStaff = 0;
  let stopId: string | null = selected && selected.kind === "symbol" ? selected.id : null;
  let walkWholePiece = false;

  if (selected && selected.kind === "symbol") {
    const idx = staffIndexOf(selected, selectedLayout, selectedReading);
    staff = idx == null ? 0 : idx;
    stopPage = selected.page_id;
    stopStaff = staff;
    walkWholePiece = true;
  } else if (pageId) {
    const n = staffCount(layouts[pageId], regions, pageId, readings[pageId]);
    if (lastStaff && lastStaff.pageId === pageId && lastStaff.staff >= 0 && lastStaff.staff < Math.max(n, 1)) {
      staff = lastStaff.staff;
    } else if (lastStaff && lastStaff.staff >= 0 && n > 0 && lastStaff.staff < n) {
      staff = lastStaff.staff;
    } else {
      staff = 0;
    }
    stopPage = pageId;
    stopStaff = staff;
    walkWholePiece = false;
  }

  const before: WalkItem[] = [];
  const shown: WalkItem[] = [];
  let stopped = false;

  const consider = (item: WalkItem, includeStaff: boolean) => {
    if (stopped) return;
    const r = item.region;
    const atStop = stopId && r.id === stopId;
    if (includeStaff && isConfirmed(r) && !isBarLine(r.cls)) {
      shown.push(item);
    }
    // Earlier clefs and key-signature accidentals are kept even when they are
    // still suggestions, so the staff can carry the clef and key in force.
    if (!includeStaff && (isConfirmed(r) || (r.cls || "").startsWith("clef.") || (r.cls || "").startsWith("accid."))) {
      before.push(item);
    }
    if (includeStaff && !isConfirmed(r) && ((r.cls || "").startsWith("clef.") || (r.cls || "").startsWith("accid."))) {
      before.push(item);
    }
    if (atStop) stopped = true;
    // When nothing is selected, stopId starts empty. The first confirmed
    // symbol becomes the current point for follow and highlighting. Later
    // confirmed symbols still appear: atStop only matches that first id,
    // and this assignment does not run again, so the walk is not cut short.
    if (!stopId && includeStaff && isConfirmed(r) && !isBarLine(r.cls)) {
      stopId = r.id;
    }
  };

  if (walkWholePiece) {
    for (const pid of pages) {
      const layout = layouts[pid];
      const reading = readings[pid];
      const n = staffCount(layout, regions, pid, reading);
      for (let s = 0; s < n; s++) {
        const onStaff = symbolsOnStaff(regions, pid, s, layout, reading);
        const reachedStopStaff = pid === stopPage && s === stopStaff;
        const pastStop = pages.indexOf(pid) > pages.indexOf(stopPage || "")
          || (pid === stopPage && s > stopStaff);
        if (pastStop) {
          stopped = true;
          break;
        }
        for (const r of onStaff) {
          if (stopped) break;
          if (stopId && r.id === stopId) {
            consider({ region: r, staff: s, pageId: pid }, true);
            break;
          }
          consider({ region: r, staff: s, pageId: pid }, true);
        }
        if (reachedStopStaff && stopId) stopped = true;
      }
      if (stopped) break;
    }
  } else if (pageId) {
    // Carry the clef and key from earlier pages and earlier staves of this page.
    for (const pid of pages) {
      const layout = layouts[pid];
      const reading = readings[pid];
      const n = staffCount(layout, regions, pid, reading);
      const pageIndex = pages.indexOf(pid);
      const currentIndex = pages.indexOf(pageId);
      if (pageIndex > currentIndex) break;
      for (let s = 0; s < n; s++) {
        const onStaff = symbolsOnStaff(regions, pid, s, layout, reading);
        const showThis = pid === pageId && s === staff;
        if (pid === pageId && s > staff) break;
        for (const r of onStaff) consider({ region: r, staff: s, pageId: pid }, showThis);
      }
    }
  }

  const marks = layoutMarks(shown, before, layouts, readings, stopId);
  const last = marks.length ? marks[marks.length - 1] : null;
  return {
    pieceName: piece?.name || "",
    staff,
    pageId: stopPage || pageId || "",
    marks,
    currentId: stopId,
    width: last ? last.x + 48 : 120,
  };
}

/** The next symbol Fair copy will actually draw, skipping editorial signs and bar lines. */
function nextDrawnClass(shown: WalkItem[], from: number): string | undefined {
  for (let j = from + 1; j < shown.length; j++) {
    const r = shown[j].region;
    if (isEditorialAccidental(r) || isBarLine(r.cls)) continue;
    return r.cls || undefined;
  }
  return undefined;
}

/**
 * How far to move after drawing one Fair copy symbol. Clefs, maxima, ordinary
 * notes and key-signature accidentals keep their old steps. A note followed
 * by its dot takes a shorter step, and a printed accidental takes a shorter
 * step toward the note after it.
 */
function markAdvance(cls: string, role: string | undefined, nextCls: string | undefined): number {
  if (cls.startsWith("clef.")) return STAFF_CLEF_STEP;
  if (cls.startsWith("note.maxima")) return STAFF_MAXIMA_STEP;
  if (cls.startsWith("note.") && nextCls === "dot") return STAFF_DOT_STEP;
  if (cls.startsWith("accid.") && role !== "signature") return STAFF_PRINTED_ACCIDENTAL_STEP;
  return STAFF_STEP;
}

/** True when Fair copy draws this note with a stem that goes up. */
function fairCopyStemUp(cls: string, pos: number, stemUp?: boolean): boolean {
  const stemmed = /^(note\.(minima|semiminima|fusa|semifusa))(\.colored)?$/.test(cls);
  if (!stemmed) return false;
  // Match the stem Fair copy actually draws: a stored direction wins, and
  // otherwise notes on the middle line and below usually have the stem up.
  return stemUp ?? pos <= 4;
}

/**
 * How far above its note Fair copy draws a ficta accidental, in staff spaces.
 * The sign sits nearer the note than the old lift of 2.4, and still clear of
 * the note head.
 */
export function fictaLiftForMark(_cls: string, _pos: number, _stemUp?: boolean): number {
  return STAFF_FICTA_LIFT;
}

/**
 * How far to the right Fair copy moves a ficta accidental, in staff spaces.
 * An upward stem stays in the middle of the note, so the sign steps aside.
 * A downward stem, or no stem, leaves the sign centred on the note.
 */
export function fictaShiftForMark(cls: string, pos: number, stemUp?: boolean): number {
  return fairCopyStemUp(cls, pos, stemUp) ? STAFF_FICTA_SIDE : 0;
}

function layoutMarks(
  shown: WalkItem[],
  before: WalkItem[],
  layouts: Record<string, Layout | null | undefined>,
  readings: Record<string, PageReading | null | undefined>,
  currentId: string | null,
): StaffMark[] {
  const sp = STAFF_PANE_SP;
  let x = 28;
  const marks: StaffMark[] = [];
  const carried: { clef: { shape?: string; pos?: number } | null; sig: Record<string, string> } = { clef: null, sig: {} };
  let sawClef = false;
  let sawSig = false;

  const applyClefAndSig = (item: WalkItem) => {
    const r = item.region;
    const rd = readingOf(readings, item.pageId, r.id);
    if ((r.cls || "").startsWith("clef.")) {
      carried.clef = rd?.clef || { shape: (r.cls || "clef.C").slice(5), pos: storedStaffPos(r, layouts[item.pageId], rd) ?? 4 };
      for (const k of Object.keys(carried.sig)) delete carried.sig[k];
    }
    if ((r.cls || "").startsWith("accid.") && rd?.role === "signature" && rd.pname) {
      const letter = rd.pname;
      if (r.cls === "accid.flat") carried.sig[letter] = "f";
      else if (r.cls === "accid.sharp") carried.sig[letter] = "s";
    }
  };

  for (const item of before) applyClefAndSig(item);

  const firstShown = shown[0];
  const firstIsClef = firstShown && (firstShown.region.cls || "").startsWith("clef.");
  if (carried.clef && !firstIsClef) {
    const pos = typeof carried.clef.pos === "number" ? carried.clef.pos : 4;
    marks.push({
      id: "carried-clef",
      pageId: firstShown?.pageId || "",
      cls: clefClass(carried.clef.shape),
      pos,
      x,
      carried: true,
    });
    x += sp * 2.4;
    sawClef = true;
  }

  const carriedSig: { letter: string; acc: string }[] = [];
  if (!shown.some((it) => readingOf(readings, it.pageId, it.region.id)?.role === "signature")) {
    for (const [letter, acc] of Object.entries(carried.sig)) carriedSig.push({ letter, acc });
  }
  if (carriedSig.length) {
    for (const s of carriedSig) {
      const cls = accidClass(s.acc);
      if (!cls) continue;
      marks.push({
        id: `carried-sig-${s.letter}`,
        pageId: firstShown?.pageId || "",
        cls,
        pos: 4,
        x,
        carried: true,
      });
      x += sp * 1.3;
      sawSig = true;
    }
    x += sp * 0.4;
  }

  const editorialByNote = new Map<string, string>();
  for (let i = 0; i < shown.length; i++) {
    const item = shown[i];
    if (!isEditorialAccidental(item.region)) continue;
    const rd = readingOf(readings, item.pageId, item.region.id);
    const noteId = rd?.note || shown.slice(i + 1).find((n) => (n.region.cls || "").startsWith("note."))?.region.id;
    const code = item.region.cls === "accid.flat" ? "f"
      : item.region.cls === "accid.sharp" ? "s"
      : item.region.cls === "accid.natural" ? "n"
      : item.region.cls === "accid.dblsharp" ? "ss"
      : item.region.cls === "accid.dblflat" ? "ff" : null;
    if (noteId && code) editorialByNote.set(noteId, code);
  }

  for (let i = 0; i < shown.length; i++) {
    const item = shown[i];
    const r = item.region;
    if (isEditorialAccidental(r) || isBarLine(r.cls)) continue;
    const rd = readingOf(readings, item.pageId, r.id);
    applyClefAndSig(item);
    if ((r.cls || "").startsWith("clef.")) sawClef = true;
    if (rd?.role === "signature") sawSig = true;
    const pos = storedStaffPos(r, layouts[item.pageId], rd);
    if (pos == null) continue;
    let editorialAbove: string | null = editorialByNote.get(r.id) || null;
    if (!editorialAbove && (r.cls || "").startsWith("note.")) {
      const printed = rd?.accid || null;
      const ges = rd?.accid_ges || null;
      const letter = rd?.pname;
      const fromSig = signatureAlter(carried.sig, letter);
      const supplied = !printed && soundingDiffers(ges, fromSig) && (r.intent === "emendation" || !!(rd as { editorial?: boolean } | undefined)?.editorial);
      if (supplied && ges) editorialAbove = ges === "n" ? "n" : ges;
      if (!printed && r.intent === "emendation" && ges && soundingDiffers(ges, fromSig)) editorialAbove = ges;
    }
    const stemmed = /^(note\.(minima|semiminima|fusa|semifusa))(\.colored)?$/.test(r.cls || "");
    const headY = typeof rd?.y === "number" ? rd.y : null;
    const corrected = typeof (r as { stem_up?: boolean | null }).stem_up === "boolean"
      ? (r as { stem_up?: boolean }).stem_up
      : typeof (rd as { stem_up?: boolean | null } | undefined)?.stem_up === "boolean"
        ? (rd as { stem_up?: boolean }).stem_up
        : null;
    marks.push({
      id: r.id,
      pageId: r.page_id,
      cls: r.cls || "other",
      pos,
      x,
      editorialAbove,
      current: r.id === currentId,
      stemUp: stemmed ? printedStemUp(r, headY, corrected) : undefined,
    });
    x += sp * markAdvance(r.cls || "", rd?.role, nextDrawnClass(shown, i));
  }

  void sawClef;
  void sawSig;
  return marks;
}

/**
 * Sideways follow for the staff pane. Uses the same middle-60% rule as the
 * manuscript view: stay still while the current symbol is inside that band,
 * and return a new scroll position when it leaves. The manuscript view is
 * not changed.
 */
export function staffFollowScroll(scrollLeft: number, viewWidth: number, symbolX: number): number | null {
  if (!(viewWidth > 0) || !Number.isFinite(scrollLeft) || !Number.isFinite(symbolX)) return null;
  const bounds = { x: scrollLeft, y: 0, width: viewWidth, height: 1 };
  const center = { x: scrollLeft + viewWidth / 2, y: 0 };
  const point = { x: symbolX, y: 0 };
  const xTarget = recenterHorizontal(bounds, center, point);
  if (xTarget == null) return null;
  return xTarget - viewWidth / 2;
}

/** Height of the staff drawing, including room above for editorial accidentals. */
export function staffPaneSvgHeight(): number {
  return STAFF_PANE_SP * 12;
}

/** Y of a staff position: 0 is the bottom line, 8 is the top line. */
export function staffPaneY(pos: number, svgHeight = staffPaneSvgHeight()): number {
  const bottom = svgHeight - STAFF_PANE_SP * 3.2;
  return bottom - (pos * STAFF_PANE_SP) / 2;
}
