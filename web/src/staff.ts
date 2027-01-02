// Which symbols the bottom staff pane shows, and where they sit.
//
// The pane draws one staff line: every confirmed symbol of the current
// piece, in reading order, including symbols after the one now selected.
// When the page is not in a named piece, the line shows every confirmed
// symbol on that page's staves. The selected symbol stays marked as the
// current point, so it can stay highlighted and in the middle of the pane.
// A symbol counts as confirmed when its status is not "suggested".
// The currently selected suggestion is drawn as well, in a preview style,
// using its stored stem direction and staff position. Other suggestions stay
// off the line.
// Custos signs are left out: a custos points from the end of one staff
// to the first note of the next, and Fair copy is one continuous line.
// Bar lines stay, drawn as full-height strokes at their place on the line.
// Rests keep the staff position stored on the region (or in the reading);
// they are never moved to a default height. An accidental the editor
// supplied is marked so the pane can draw it above the note; a printed
// accidental stays beside the note. A dot sits close to the note before it,
// and the next note sits a little closer after the dot than an ordinary step.
// A printed accidental sits close to the note after it. A printed
// accidental before a mensuration sign keeps a wider gap. A clef sits closer
// to a following key signature. Key-signature accidentals stack right after
// the clef, each at its own staff position, with a small LilyPond-style gap
// of about 0.9 of the accidental's width. They do not take a note-like step.
// After the last signature accidental the usual gap before the first note
// stays.
//
// The source often reprints the same clef and the same key signature at the
// start of later staves. Fair copy is one continuous line, so it keeps the
// opening clef and signature, keeps a later clef or signature only when that
// value actually changes, and leaves out the repeats.
import type { Layout, PageReading, Region, ScorePiece, SymbolReading } from "./api";
import { boxExtents, hasFlippableStem } from "./palette";
import { staffAt } from "./snap";
import { printedStemUp } from "./glyphs/draw";
import { FOLLOW_SECONDS } from "./viewer/inset";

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
/** Gap after a clef when the next sign is not a key-signature accidental. */
export const STAFF_CLEF_STEP = 2.1;
/** Wider gap after a clef when a note or a mensuration sign follows. */
export const STAFF_CLEF_NOTE_STEP = 2.4;
/** Tighter gap from a clef to the first key-signature accidental. */
export const STAFF_CLEF_SIG_STEP = 1.65;
/**
 * Gap between two accidentals of one key signature, as a share of the
 * accidental's width. LilyPond packs a signature this tightly; each sign
 * keeps its own staff position and does not take a note-like step.
 */
export const STAFF_SIG_GAP = 0.9;
export const STAFF_MAXIMA_STEP = 2.2;
/** Least space before a wide mensuration or time sign. */
export const STAFF_TIME_BEFORE_STEP = 1.85;
/** Space after a mensuration or time sign, so the next note or rest is clear. */
export const STAFF_TIME_STEP = 2.0;

/**
 * Step from a note to the augmentation dot that belongs to it, in staff
 * spaces. The ordinary step of 1.7 left a wide gap after the note head.
 * One staff space keeps the dot close, with a small gap still visible.
 */
export const STAFF_DOT_STEP = 1.0;

/**
 * Step from an augmentation dot to the next symbol, in staff spaces.
 * The ordinary step of 1.7 left 2.7 staff spaces from a dotted note to the
 * next note. 1.25 after the dot tightens that gap, while a following
 * mensuration sign still keeps the wider floor used for those signs.
 */
export const STAFF_AFTER_DOT_STEP = 1.25;

/**
 * Step from a printed accidental to the note after it, in staff spaces.
 * Key-signature accidentals keep the ordinary step. A printed accidental
 * belongs with the following note, so it sits closer than 1.7.
 */
export const STAFF_PRINTED_ACCIDENTAL_STEP = 1.15;

/**
 * The gap Fair copy leaves between the bottom of a ficta accidental and
 * whatever sits highest directly beneath it, in staff spaces. The same gap
 * is used every time, so the sign always looks attached to its note without
 * touching the staff or the note.
 */
export const STAFF_FICTA_CLEARANCE = 0.45;

/**
 * Fair copy draws the ficta sign a little smaller than the staff's own
 * symbols, at this share of the staff space (see staffpane.tsx).
 */
export const STAFF_FICTA_SCALE = 0.85;

/**
 * How far the bottom of each ficta sign reaches below the point it is drawn
 * around, in its own staff spaces, before the 0.85 scaling.
 *
 * The sharp and the flat are the Parmesan outlines, whose stored boxes give
 * these edges (the sharp runs from -0.44 to 0.44, the flat ends at 0.364).
 * The natural is a filled outline whose right stem ends at 1.92.
 */
const FICTA_BOTTOM_SP: Record<string, number> = {
  s: 0.44,
  f: 0.364,
  n: 1.92,
};

/**
 * How far the top of a note reaches above the centre of its head, in staff
 * spaces, and how far an upward stem reaches when the note has one.
 *
 * Diamond heads (semibreve and shorter) reach 0.768 above the centre, and
 * the square breve, longa and maxima heads reach 0.78. A minim, semiminim,
 * fusa or semifusa with its stem up adds the Fair copy stem of 3.05 above
 * the top of the head. Its flag hangs down from the stem tip, so the tip is
 * the highest point. A longa or maxima draws its stem as part of the head,
 * and that stem reaches 2.532 above the centre when it points up.
 */
function noteTopAboveCentre(cls: string, pos: number, stemUp: boolean | undefined): number {
  const base = cls.endsWith(".colored") ? cls.slice(0, -8) : cls;
  // The drawing follows the stored stem direction, and when none is stored it
  // puts the stem up on the middle line and below. Use the same choice here.
  const up = stemUp ?? pos <= 4;
  if (base === "note.longa" || base === "note.maxima") return up ? 2.532 : 0.78;
  if (base === "note.brevis") return 0.78;
  const headTop = 0.768;
  const stemmed = base === "note.minima" || base === "note.semiminima" || base === "note.fusa" || base === "note.semifusa";
  return stemmed && up ? headTop + 3.05 : headTop;
}

/**
 * How far Fair copy lifts a ficta accidental above the centre of its note,
 * in staff spaces.
 *
 * The sign used to be lifted by a fixed 1.9 staff spaces. That left it
 * floating far above a stem-down note high on the staff, and too close to
 * the top line when the note sat inside the staff. Instead, find the highest
 * thing directly beneath the sign: the top staff line, the top of the note
 * head, or the top of an upward stem. Then put the bottom edge of the sign
 * the fixed clearance above that point. Heights are measured upward from the
 * centre of the note head.
 */
export function fictaLiftStaffSpaces(mark: { cls: string; pos: number; stemUp?: boolean; editorialAbove?: string | null }): number {
  const topStaffLine = (8 - mark.pos) / 2;
  const highest = Math.max(topStaffLine, noteTopAboveCentre(mark.cls, mark.pos, mark.stemUp));
  const bottom = (FICTA_BOTTOM_SP[mark.editorialAbove || "s"] ?? 0.75) * STAFF_FICTA_SCALE;
  return highest + STAFF_FICTA_CLEARANCE + bottom;
}

/** The Fair copy place of a ficta accidental: centred on the note, lifted above whatever is beneath it. */
export function fictaAccidentalTransform(sp: number, mark: { cls: string; pos: number; stemUp?: boolean; editorialAbove?: string | null }): string {
  return `translate(0,${-sp * fictaLiftStaffSpaces(mark)})`;
}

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
  /** Drawn as a preview of the selected suggestion, not yet confirmed. */
  preview?: boolean;
  /** Printed stem direction. Undefined when it cannot be told, or the mark is not a stemmed note. */
  stemUp?: boolean;
  /** Shared ligature group name, when the person joined this note to its neighbours. */
  ligature?: string | null;
  ligStart?: boolean;
  ligEnd?: boolean;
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
};

/** A suggestion is not yet confirmed. A missing status is treated as confirmed. */
export function isConfirmed(r: { status?: string } | null | undefined): boolean {
  return !!r && r.status !== "suggested";
}

export function isBarLine(cls: string | undefined): boolean {
  return !!cls && (cls === "barLine" || cls.startsWith("barLine.") || cls === "repeat.sign");
}

/** A custos is the direct at the end of a staff. Fair copy does not draw it. */
export function isCustos(cls: string | undefined): boolean {
  return cls === "custos";
}

/** Custos signs are left out of the Fair copy line. Bar lines stay. */
function omittedFromFairCopy(cls: string | undefined): boolean {
  return isCustos(cls);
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

/** The clef now in force: its letter and the staff line it sits on. */
type ClefInForce = { shape: string; pos: number };

/**
 * Read the clef a symbol stands for. The reading wins when it has a shape
 * and a line; otherwise the class and the stored staff place are used.
 */
function clefOf(item: WalkItem, layouts: Record<string, Layout | null | undefined>, readings: Record<string, PageReading | null | undefined>): ClefInForce {
  const r = item.region;
  const rd = readingOf(readings, item.pageId, r.id);
  const shape = rd?.clef?.shape || (r.cls || "clef.C").slice(5) || "C";
  const pos = typeof rd?.clef?.pos === "number" ? rd.clef.pos
    : storedStaffPos(r, layouts[item.pageId], rd) ?? 4;
  return { shape, pos };
}

/** True when two clefs are the same letter on the same staff line. */
function sameClef(a: ClefInForce | null, b: ClefInForce | null): boolean {
  return !!a && !!b && a.shape === b.shape && a.pos === b.pos;
}

/** True when two key signatures alter the same letters in the same way. */
function sameSignature(a: Record<string, string>, b: Record<string, string>): boolean {
  const keys = new Set([...Object.keys(a), ...Object.keys(b)]);
  for (const k of keys) {
    if ((a[k] || "") !== (b[k] || "")) return false;
  }
  return true;
}

/**
 * The run of key-signature accidentals that starts at this symbol. A printed
 * signature is a short group after the clef; the group is the whole key.
 */
function signatureRun(
  items: WalkItem[],
  from: number,
  readings: Record<string, PageReading | null | undefined>,
): { map: Record<string, string>; end: number } | null {
  const first = items[from];
  const rd0 = readingOf(readings, first.pageId, first.region.id);
  if (!(first.region.cls || "").startsWith("accid.") || rd0?.role !== "signature") return null;
  const map: Record<string, string> = {};
  let end = from;
  for (let i = from; i < items.length; i++) {
    const item = items[i];
    const rd = readingOf(readings, item.pageId, item.region.id);
    if (!(item.region.cls || "").startsWith("accid.") || rd?.role !== "signature" || !rd.pname) break;
    if (item.region.cls === "accid.flat") map[rd.pname] = "f";
    else if (item.region.cls === "accid.sharp") map[rd.pname] = "s";
    end = i;
  }
  return { map, end };
}

type WalkItem = { region: Region; staff: number; pageId: string };

/**
 * Walk the piece in reading order and collect the confirmed symbols to draw.
 * The walk always covers the whole piece, or every staff of the current page
 * when that page is not in a named piece. A selected symbol stays the current
 * point; symbols after it are still drawn. When nothing is selected, the
 * current point is the first confirmed symbol of the current staff, or of
 * the piece when no staff is remembered.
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
  /** Horizontal stretch of the Fair copy line. 1 keeps the ordinary gaps. */
  spacing?: number;
}): StaffLine {
  const { pieces, pageIds, pageId, regionId, lastStaff, regions, layouts, readings } = opts;
  const spacing = typeof opts.spacing === "number" && Number.isFinite(opts.spacing) && opts.spacing > 0 ? opts.spacing : 1;
  const piece = pieceForPage(pieces, pageId);
  const pages = piecePageIds(pieces, pageId, pageIds);
  const selected = regionId ? regions.find((r) => r.id === regionId) : undefined;
  const selectedPage = selected?.page_id || pageId;
  const selectedLayout = selectedPage ? layouts[selectedPage] : null;
  const selectedReading = selected ? readingOf(readings, selected.page_id, selected.id) : undefined;
  let staff = 0;
  let stopPage = pageId;
  let currentId: string | null = selected && selected.kind === "symbol" ? selected.id : null;
  const hasSelection = !!(selected && selected.kind === "symbol");

  if (hasSelection && selected) {
    const idx = staffIndexOf(selected, selectedLayout, selectedReading);
    staff = idx == null ? 0 : idx;
    stopPage = selected.page_id;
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
  }

  const before: WalkItem[] = [];
  const shown: WalkItem[] = [];

  const consider = (item: WalkItem) => {
    const r = item.region;
    const preview = !!(regionId && r.id === regionId && r.status === "suggested");
    if ((isConfirmed(r) || preview) && !omittedFromFairCopy(r.cls)) {
      shown.push(item);
    } else if (!shown.length && ((r.cls || "").startsWith("clef.") || (r.cls || "").startsWith("accid."))) {
      // An opening clef or key-signature accidental that is still a suggestion
      // is kept so the staff can carry the clef and key in force.
      before.push(item);
    }
  };

  if (pageId || hasSelection) {
    for (const pid of pages) {
      const layout = layouts[pid];
      const reading = readings[pid];
      const n = staffCount(layout, regions, pid, reading);
      for (let s = 0; s < n; s++) {
        const onStaff = symbolsOnStaff(regions, pid, s, layout, reading);
        for (const r of onStaff) consider({ region: r, staff: s, pageId: pid });
      }
    }
  }

  let marks = layoutMarks(shown, before, layouts, readings, currentId, spacing);
  if (!hasSelection) {
    const drawn = new Set(marks.filter((m) => !m.carried).map((m) => m.id));
    const currentPage = lastStaff?.pageId || pageId;
    const onStaff = shown.find((it) => drawn.has(it.region.id) && it.pageId === currentPage && it.staff === staff);
    currentId = onStaff?.region.id || marks.find((m) => !m.carried)?.id || shown[0]?.region.id || null;
    marks = layoutMarks(shown, before, layouts, readings, currentId, spacing);
  }
  const last = marks.length ? marks[marks.length - 1] : null;
  return {
    pieceName: piece?.name || "",
    staff,
    pageId: stopPage || pageId || "",
    marks,
    currentId,
    width: last ? last.x + 48 : 120,
  };
}

/** The next symbol Fair copy will actually draw, skipping editorial signs, bar lines and custos signs. */
function nextDrawnClass(shown: WalkItem[], from: number): string | undefined {
  for (let j = from + 1; j < shown.length; j++) {
    const r = shown[j].region;
    if (isEditorialAccidental(r) || omittedFromFairCopy(r.cls)) continue;
    return r.cls || undefined;
  }
  return undefined;
}

/** A mensuration or time sign. These drawings are wide, so they need extra room. */
function isWideTimeSign(cls: string | undefined): boolean {
  return !!cls && (cls.startsWith("time.") || cls.startsWith("mensur.") || cls.startsWith("proport."));
}

/**
 * How far to move after drawing one Fair copy symbol. A clef sits closer to
 * a following key signature, and keeps a wider gap before a note or a
 * mensuration sign. A printed accidental sits close only when a note follows.
 * A wide mensuration sign needs room before it and after it. A dot sits
 * closer to the next symbol than the ordinary step.
 */
function markAdvance(cls: string, role: string | undefined, nextCls: string | undefined): number {
  let step = STAFF_STEP;
  if (cls.startsWith("clef.")) {
    if (nextCls?.startsWith("accid.")) step = STAFF_CLEF_SIG_STEP;
    else if (nextCls?.startsWith("note.") || isWideTimeSign(nextCls)) step = STAFF_CLEF_NOTE_STEP;
    else step = STAFF_CLEF_STEP;
  } else if (cls.startsWith("note.maxima")) {
    step = STAFF_MAXIMA_STEP;
  } else if (cls.startsWith("note.") && nextCls === "dot") {
    step = STAFF_DOT_STEP;
  } else if (cls === "dot") {
    step = STAFF_AFTER_DOT_STEP;
  } else if (cls.startsWith("accid.") && role !== "signature" && !!nextCls && nextCls.startsWith("note.")) {
    step = STAFF_PRINTED_ACCIDENTAL_STEP;
  } else if (cls.startsWith("accid.") && role === "signature") {
    // After the last signature accidental, keep the ordinary gap before the
    // first note. A following mensuration sign still takes the wider floor.
    step = STAFF_STEP;
  } else if (isWideTimeSign(cls)) {
    step = STAFF_TIME_STEP;
  }
  if (isWideTimeSign(nextCls) && step < STAFF_TIME_BEFORE_STEP) step = STAFF_TIME_BEFORE_STEP;
  return step;
}

function layoutMarks(
  shown: WalkItem[],
  before: WalkItem[],
  layouts: Record<string, Layout | null | undefined>,
  readings: Record<string, PageReading | null | undefined>,
  currentId: string | null,
  spacing = 1,
): StaffMark[] {
  const sp = STAFF_PANE_SP;
  // Spacing stretches only the gaps between symbols. The drawings themselves
  // stay the same size. A missing or invalid value keeps the ordinary gaps.
  const stretch = typeof spacing === "number" && Number.isFinite(spacing) && spacing > 0 ? spacing : 1;
  let x = 28;
  const marks: StaffMark[] = [];
  const carried: { clef: ClefInForce | null; sig: Record<string, string> } = { clef: null, sig: {} };
  let drewClef = false;
  let drewSig = false;

  // Remember the clef and key signature in force. A clef change does not
  // by itself change the key: the key changes only when a new signature
  // group is read. That way a restated signature after a clef change can
  // still be recognised as a repeat of the same key.
  const applyClefAndSig = (item: WalkItem) => {
    const r = item.region;
    const rd = readingOf(readings, item.pageId, r.id);
    if ((r.cls || "").startsWith("clef.")) {
      carried.clef = clefOf(item, layouts, readings);
    }
    if ((r.cls || "").startsWith("accid.") && rd?.role === "signature" && rd.pname) {
      const letter = rd.pname;
      if (r.cls === "accid.flat") carried.sig[letter] = "f";
      else if (r.cls === "accid.sharp") carried.sig[letter] = "s";
    }
  };

  for (const item of before) applyClefAndSig(item);

  // Earlier confirmed music means a clef or key is already in force on the
  // continuous line. A carried mark would then only repeat that value.
  const earlierConfirmed = before.some((item) => isConfirmed(item.region) && !omittedFromFairCopy(item.region.cls));
  const firstShown = shown[0];
  const firstClefItem = shown.find((it) => (it.region.cls || "").startsWith("clef."));
  const firstClefRepeat = !!(firstClefItem && carried.clef && sameClef(clefOf(firstClefItem, layouts, readings), carried.clef));
  const firstSigAt = shown.findIndex((it) => {
    const rd = readingOf(readings, it.pageId, it.region.id);
    return (it.region.cls || "").startsWith("accid.") && rd?.role === "signature";
  });
  const firstSig = firstSigAt >= 0 ? signatureRun(shown, firstSigAt, readings) : null;
  const firstSigRepeat = !!(firstSig && Object.keys(carried.sig).length && sameSignature(firstSig.map, carried.sig));

  // Carry an opening clef only when the line has not yet drawn one, the
  // source is not reprinting that same clef, and no earlier confirmed music
  // already put the clef in force.
  const firstIsClef = firstShown && (firstShown.region.cls || "").startsWith("clef.");
  const shownHasSignature = shown.some((it) => readingOf(readings, it.pageId, it.region.id)?.role === "signature");
  const carriedSig: { letter: string; acc: string }[] = [];
  if (!shownHasSignature && !firstSigRepeat && !earlierConfirmed) {
    for (const [letter, acc] of Object.entries(carried.sig)) carriedSig.push({ letter, acc });
  }
  if (carried.clef && !firstIsClef && !firstClefRepeat && !earlierConfirmed) {
    marks.push({
      id: "carried-clef",
      pageId: firstShown?.pageId || "",
      cls: clefClass(carried.clef.shape),
      pos: carried.clef.pos,
      x,
      carried: true,
    });
    const nextAfterClef = carriedSig.length ? "accid.flat" : nextDrawnClass(shown, -1);
    x += sp * markAdvance(clefClass(carried.clef.shape), undefined, nextAfterClef) * stretch;
    drewClef = true;
  }
  if (carriedSig.length) {
    let firstCarried = true;
    for (const s of carriedSig) {
      const cls = accidClass(s.acc);
      if (!cls) continue;
      if (!firstCarried) x += sp * signatureGap(cls) * stretch;
      firstCarried = false;
      marks.push({
        id: `carried-sig-${s.letter}`,
        pageId: firstShown?.pageId || "",
        cls,
        pos: 4,
        x,
        carried: true,
      });
      drewSig = true;
    }
    const nextAfterSig = nextDrawnClass(shown, -1);
    x += sp * markAdvance(accidClass(carriedSig[carriedSig.length - 1].acc) || "accid.flat", "signature", nextAfterSig) * stretch;
  }

  // True while we are drawing the accidentals of a signature that did change.
  // Later accidentals of that same group must not be judged on their own.
  let drawingChangedSig = false;

  for (let i = 0; i < shown.length; i++) {
    const item = shown[i];
    const r = item.region;
    if (isEditorialAccidental(r) || omittedFromFairCopy(r.cls)) continue;
    const rd = readingOf(readings, item.pageId, r.id);
    if (rd?.role !== "signature") drawingChangedSig = false;

    // A clef is a repeat when it is the same letter on the same line as the
    // clef already in force. The opening clef has nothing in force yet, so
    // it is kept. A later staff that reprints that same clef is left out.
    if ((r.cls || "").startsWith("clef.")) {
      const next = clefOf(item, layouts, readings);
      if (sameClef(carried.clef, next)) {
        applyClefAndSig(item);
        continue;
      }
    }

    // A key signature is a repeat when the printed group alters the same
    // letters as the key already in force. The opening signature is kept.
    // A later group that adds, drops, or changes a letter is a real change
    // and is drawn in full.
    const run = drawingChangedSig ? null : signatureRun(shown, i, readings);
    if (run) {
      const opening = Object.keys(carried.sig).length === 0 && !drewSig;
      if (!opening && sameSignature(run.map, carried.sig)) {
        for (let k = i; k <= run.end; k++) applyClefAndSig(shown[k]);
        i = run.end;
        continue;
      }
      // A changed signature replaces the old key. Clear first so a dropped
      // flat does not linger in the map used for ficta.
      if (!opening) {
        for (const k of Object.keys(carried.sig)) delete carried.sig[k];
      }
      drawingChangedSig = true;
    }

    applyClefAndSig(item);
    if ((r.cls || "").startsWith("clef.")) drewClef = true;
    if (rd?.role === "signature") drewSig = true;
    const pos = storedStaffPos(r, layouts[item.pageId], rd) ?? (isBarLine(r.cls) ? 4 : null);
    if (pos == null) continue;
    let editorialAbove: string | null = null;
    if ((r.cls || "").startsWith("note.")) {
      editorialAbove = fictaAboveNote(rd, carried.sig);
    }
    const stemmed = hasFlippableStem(r.cls || "");
    const headY = typeof rd?.y === "number" ? rd.y : null;
    const corrected = typeof r.stem_up === "boolean"
      ? r.stem_up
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
      preview: r.status === "suggested",
      stemUp: stemmed ? printedStemUp(r, headY, corrected) : undefined,
      ligature: (r.cls || "").startsWith("note.") ? (r.ligature || null) : null,
    });
    const nextCls = nextDrawnClass(shown, i);
    const nextRd = i + 1 < shown.length ? readingOf(readings, shown[i + 1].pageId, shown[i + 1].region.id) : undefined;
    if (rd?.role === "signature" && nextRd?.role === "signature" && (nextCls || "").startsWith("accid.")) {
      x += sp * signatureGap(nextCls || r.cls || "accid.flat") * stretch;
    } else {
      x += sp * markAdvance(r.cls || "", rd?.role, nextCls) * stretch;
    }
  }

  markLigatureEnds(marks);
  return marks;
}

/**
 * The sounding accidental Fair copy should show above a note.
 *
 * A sign is drawn whenever the sounding pitch differs from the key signature,
 * unless this note's own printed accidental already states that same sounding
 * accidental. A printed sign belongs to its own note; a later repeat of the
 * same pitch gets the sounding accidental above it, because the print does
 * not write the sign again.
 */
function fictaAboveNote(
  rd: SymbolReading | undefined,
  sig: Record<string, string>,
): string | null {
  const letter = rd?.pname;
  const fromSig = signatureAlter(sig, letter);
  // The reading stores a natural as null. Keep that apart from "no reading yet".
  let sounding: string | null;
  if (rd && "accid_ges" in rd) sounding = soundingCode(rd.accid_ges) || "n";
  else if (rd?.accid) sounding = soundingFromPrinted(rd.accid, fromSig);
  else sounding = fromSig || "n";
  if (!soundingDiffers(sounding, fromSig)) return null;
  const printed = rd?.accid || null;
  // The note's own printed sign already says the sounding accidental: leave
  // that inline sign alone and do not repeat it above.
  if (printed && (soundingCode(printed) || "n") === (soundingCode(sounding) || "n")) return null;
  return sounding === "n" || sounding == null ? "n" : sounding;
}

function soundingCode(code: string | null | undefined): string | null {
  if (!code) return null;
  if (code === "x" || code === "ss") return "s";
  if (code === "ff") return "f";
  return code;
}

/** Width of one accidental, in staff spaces, used for the signature gap. */
function signatureGap(cls: string): number {
  const e = boxExtents(cls);
  return STAFF_SIG_GAP * (e.left + e.right);
}

/** In this period a sharp on a signature flat sounds natural, and the reverse. */
function soundingFromPrinted(printed: string, fromSig: string | null): string | null {
  if (printed === "n") return "n";
  if (printed === "s") return fromSig === "f" ? "n" : "s";
  if (printed === "f") return fromSig === "s" ? "n" : "f";
  return printed;
}

function markLigatureEnds(marks: StaffMark[]) {
  for (let i = 0; i < marks.length; i++) {
    const id = marks[i].ligature;
    if (!id) continue;
    const prev = i > 0 ? marks[i - 1].ligature : null;
    const next = i + 1 < marks.length ? marks[i + 1].ligature : null;
    marks[i].ligStart = prev !== id;
    marks[i].ligEnd = next !== id;
  }
}

/**
 * Sideways follow for Fair copy. The staff line is padded by half the pane
 * on each side, so setting the scroll to the symbol's place puts that symbol
 * in the middle of the pane. Stay still when it is already there.
 */
export function staffFollowScroll(scrollLeft: number, viewWidth: number, symbolX: number): number | null {
  if (!(viewWidth > 0) || !Number.isFinite(scrollLeft) || !Number.isFinite(symbolX)) return null;
  if (Math.abs(scrollLeft - symbolX) < 0.5) return null;
  return symbolX;
}

/**
 * Extra room above the staff, in staff spaces. The old drawing was 13 staff
 * spaces tall. Extra room is added only when a ficta sign, a stem or a ledger
 * line actually rises above that old top edge.
 */
export const STAFF_PANE_TOP_ROOM = 0;

/** How far each ficta sign reaches above the point it is drawn around. */
const FICTA_TOP_SP: Record<string, number> = {
  s: 0.44,
  f: 1.55,
  n: 1.38,
};

/**
 * Extra staff spaces needed above the old 13-space drawing, from the marks
 * now on the line. Zero when nothing rises above the old top.
 */
export function staffPaneTopRoom(marks: { cls: string; pos: number; stemUp?: boolean; editorialAbove?: string | null }[]): number {
  const oldAboveTop = 13 - 8.2;
  let highest = 0;
  for (const m of marks) {
    const aboveCentre = noteTopAboveCentre(m.cls, m.pos, m.stemUp);
    const aboveTopLine = aboveCentre - (8 - m.pos) / 2;
    if (aboveTopLine > highest) highest = aboveTopLine;
    if (m.pos >= 10) {
      const ledger = (m.pos - 8) / 2;
      if (ledger > highest) highest = ledger;
    }
    if (m.editorialAbove) {
      const lift = fictaLiftStaffSpaces(m);
      const top = (FICTA_TOP_SP[m.editorialAbove] ?? 0.75) * STAFF_FICTA_SCALE;
      const fictaTop = lift + top - (8 - m.pos) / 2;
      if (fictaTop > highest) highest = fictaTop;
    }
  }
  if (highest <= 0) return 0;
  const needed = highest + 0.5;
  return Math.max(0, needed - oldAboveTop);
}

/** Height of the staff drawing, including room above for editorial accidentals
 *  and below for a downward stem of the Fair copy length. */
export function staffPaneSvgHeight(topRoom = 0): number {
  const extra = typeof topRoom === "number" && Number.isFinite(topRoom) && topRoom > 0 ? topRoom : 0;
  return STAFF_PANE_SP * (13 + extra);
}

/** Y of a staff position: 0 is the bottom line, 8 is the top line. */
export function staffPaneY(pos: number, svgHeight = staffPaneSvgHeight()): number {
  const bottom = svgHeight - STAFF_PANE_SP * 4.2;
  return bottom - (pos * STAFF_PANE_SP) / 2;
}
