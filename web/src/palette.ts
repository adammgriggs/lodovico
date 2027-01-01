// The symbol palette of the correction tools: what can be added, and the value ladders
// used by "longer" / "shorter".
import { PARMESAN } from "./glyphs/parmesan";
//
// Notes and rests are listed separately here, but the Palette tab draws them as
// one grid: each note sits above the rest of the same value. The longa is the
// exception, because it has both a perfect rest and an imperfect rest.
export type PaletteItem = { cls: string; short: string; label: string; group: string; keys?: string[] };

export const PALETTE: PaletteItem[] = [
  { cls: "note.maxima", short: "Mx", label: "Maxima", group: "Notes" },
  { cls: "note.longa", short: "L", label: "Longa", group: "Notes" },
  { cls: "note.brevis", short: "B", label: "Breve", group: "Notes" },
  { cls: "note.semibrevis", short: "sB", label: "Semibreve", group: "Notes" },
  { cls: "note.minima", short: "M", label: "Minim", group: "Notes" },
  { cls: "note.semiminima", short: "sM", label: "Semiminim", group: "Notes" },
  { cls: "note.fusa", short: "F", label: "Fusa", group: "Notes" },
  { cls: "note.semifusa", short: "sF", label: "Semifusa", group: "Notes" },
  { cls: "rest.maxima", short: "Mx", label: "Maxima rest", group: "Rests" },
  { cls: "rest.longa.perfecta", short: "L3", label: "Perfect longa rest", group: "Rests" },
  { cls: "rest.longa.imperfecta", short: "L2", label: "Imperfect longa rest", group: "Rests" },
  { cls: "rest.brevis", short: "B", label: "Breve rest", group: "Rests" },
  { cls: "rest.semibrevis", short: "sB", label: "Semibreve rest", group: "Rests" },
  { cls: "rest.minima", short: "M", label: "Minim rest", group: "Rests" },
  { cls: "rest.semiminima", short: "sM", label: "Semiminim rest", group: "Rests" },
  { cls: "rest.fusa", short: "F", label: "Fusa rest", group: "Rests" },
  { cls: "rest.semifusa", short: "sF", label: "Semifusa rest", group: "Rests" },
  { cls: "accid.flat", short: "♭", label: "Flat", group: "Signs" },
  { cls: "accid.sharp", short: "♯", label: "Sharp", group: "Signs" },
  { cls: "accid.natural", short: "♮", label: "Natural", group: "Signs" },
  { cls: "accid.dblsharp", short: "𝄪", label: "Double sharp", group: "Signs" },
  { cls: "accid.dblflat", short: "𝄫", label: "Double flat", group: "Signs" },
  { cls: "dot", short: "·", label: "Dot", group: "Signs" },
  { cls: "custos", short: "w", label: "Custos", group: "Signs" },
  { cls: "fermata", short: "Fe", label: "Fermata", group: "Signs" },
  { cls: "signum.congruentiae", short: "Sg", label: "Signum congruentiae", group: "Signs" },
  { cls: "mensur.C", short: "C", label: "C", group: "Time" },
  { cls: "mensur.C.slash", short: "₵", label: "Cut C", group: "Time" },
  { cls: "mensur.O", short: "O", label: "O", group: "Time" },
  { cls: "mensur.O.slash", short: "Ø", label: "Cut O", group: "Time" },
  { cls: "mensur.C.dot", short: "C·", label: "C with dot", group: "Time" },
  { cls: "mensur.O.dot", short: "O·", label: "O with dot", group: "Time" },
  { cls: "mensur.C.reversed", short: "Ɔ", label: "Reversed C", group: "Time" },
  { cls: "mensur.C.reversed.slash", short: "Ɔ|", label: "Cut reversed C", group: "Time" },
  { cls: "proport.3", short: "3", label: "3", group: "Time" },
  { cls: "proport.3_2", short: "3/2", label: "3/2", group: "Time" },
  { cls: "proport.2", short: "2", label: "2", group: "Time" },
  { cls: "mensur.C.3", short: "C3", label: "C3", group: "Time" },
  { cls: "mensur.C.slash.3", short: "₵3", label: "Cut C 3", group: "Time" },
  { cls: "mensur.C.3_2", short: "C3/2", label: "C 3/2", group: "Time" },
  { cls: "mensur.C.slash.3_2", short: "₵3/2", label: "Cut C 3/2", group: "Time" },
  { cls: "mensur.O.3", short: "O3", label: "O3", group: "Time" },
  { cls: "mensur.C.2", short: "C2", label: "C2", group: "Time" },
  { cls: "mensur.C.slash.2", short: "₵2", label: "Cut C 2", group: "Time" },
  { cls: "clef.C", short: "C", label: "C clef", group: "Clefs" },
  { cls: "clef.F", short: "F", label: "F clef", group: "Clefs" },
  { cls: "clef.G", short: "G", label: "G clef", group: "Clefs" },
  { cls: "ligature.recta", short: "⊓", label: "Ligature (square)", group: "Clefs" },
  { cls: "ligature.obliqua", short: "⟋", label: "Ligature (oblique)", group: "Clefs" },
  { cls: "barLine", short: "|", label: "Bar line", group: "Signs" },
  { cls: "barLine.double", short: "||", label: "Double bar / final", group: "Signs" },
  { cls: "repeat.sign", short: ":‖:", label: "Repeat sign", group: "Signs" },
];

export const NOTE_VALUES = ["note.maxima", "note.longa", "note.brevis", "note.semibrevis", "note.minima", "note.semiminima", "note.fusa", "note.semifusa"];
export const REST_VALUES = ["rest.maxima", "rest.longa.perfecta", "rest.longa.imperfecta", "rest.brevis", "rest.semibrevis", "rest.minima", "rest.semiminima", "rest.fusa", "rest.semifusa"];

/** One palette column: a note value, and the rest or rests of that same value. */
export const VALUE_COLUMNS: { note: string; rests: string[] }[] = [
  { note: "note.maxima", rests: ["rest.maxima"] },
  { note: "note.longa", rests: ["rest.longa.perfecta", "rest.longa.imperfecta"] },
  { note: "note.brevis", rests: ["rest.brevis"] },
  { note: "note.semibrevis", rests: ["rest.semibrevis"] },
  { note: "note.minima", rests: ["rest.minima"] },
  { note: "note.semiminima", rests: ["rest.semiminima"] },
  { note: "note.fusa", rests: ["rest.fusa"] },
  { note: "note.semifusa", rests: ["rest.semifusa"] },
];

/** The next longer (delta -1) or shorter (+1) value of a note or rest class, or null. */
export function stepValue(cls: string, delta: number): string | null {
  const coloured = cls.endsWith(".colored");
  const base = coloured ? cls.slice(0, -8) : cls;
  const ladder = base.startsWith("note.") ? NOTE_VALUES : base.startsWith("rest.") ? REST_VALUES : null;
  if (!ladder) return null;
  const i = ladder.indexOf(base);
  const j = i + delta;
  if (i < 0 || j < 0 || j >= ladder.length) return null;
  // Changing the written value keeps colouration (a blackened note stays blackened).
  return coloured ? `${ladder[j]}.colored` : ladder[j];
}

export const hasPosition = (cls: string) => cls.startsWith("note.") || cls.startsWith("accid.") || cls === "custos";

/** A minim, semiminim, fusa or semifusa, including a coloured one, has a stem the person may flip. */
export function isStemmedNote(cls: string): boolean {
  return /^(note\.(minima|semiminima|fusa|semifusa))(\.colored)?$/.test(cls);
}

/** A note whose stem the person can turn the other way: the stemmed notes plus longa and maxima. */
export function hasFlippableStem(cls: string): boolean {
  return isStemmedNote(cls) || /^note\.(longa|maxima)(\.colored)?$/.test(cls);
}

/** A mensuration sign or a proportion figure. It sits on the middle of the staff. */
export const isTimeSign = (cls: string) => cls.startsWith("mensur.") || cls.startsWith("proport.");

export const TIME_SIGNS = PALETTE.filter((p) => p.group === "Time").map((p) => p.cls);

/** A line or space may be stored for this symbol. A ligature is not one staff step. */
export { storesPlace } from "./snap";

export type BoxExtents = { left: number; right: number; above: number; below: number };

/**
 * How far a symbol reaches from its anchor, in staff spaces.
 * The anchor is the note-head centre, the clef line, or the rest's line.
 * Stemmed notes grow in the stem direction; the pitch stays on the head.
 */
export function boxExtents(cls: string, opts?: { stemUp?: boolean; pos?: number | null }): BoxExtents {
  const base = cls.endsWith(".colored") ? cls.slice(0, -8) : cls;
  const pos = opts?.pos;
  const stemUp = typeof opts?.stemUp === "boolean" ? opts.stemUp : (typeof pos === "number" ? pos <= 4 : true);
  if (base.startsWith("note.")) {
    // Every note box is centred on the head, so the overlay and the shadow
    // draw the head on the same point the click used.
    const flagged = base === "note.fusa" || base === "note.semifusa";
    const head = base === "note.maxima" || flagged ? 0.95 : 0.65;
    const headA = 0.55, headB = 0.55;
    const stemmed = base === "note.longa" || base === "note.minima" || base === "note.semiminima" || flagged || base === "note.maxima";
    // Printed stems sit about 3 staff spaces beyond the head edge. Flags add 0.4.
    const stem = flagged ? 3.4 : 3.0;
    let left = head, right = head, above = headA, below = headB;
    if (stemmed) {
      if (stemUp) above = headA + stem;
      else below = headB + stem;
    }
    return { left, right, above, below };
  }
  if (base === "clef.G" || base.startsWith("clef.G")) return gClefExtents();
  if (base === "clef.C" || base.startsWith("clef.C")) return { left: 0.7, right: 0.7, above: 1.6, below: 1.6 };
  if (base === "clef.F" || base.startsWith("clef.F")) return { left: 0.7, right: 0.8, above: 1.4, below: 1.8 };
  if (base === "accid.flat") return { left: 0.45, right: 0.45, above: 1.6, below: 0.5 };
  if (base === "accid.natural") return { left: 0.35, right: 0.35, above: 1.45, below: 2.05 };
  if (base.startsWith("accid.")) return { left: 0.45, right: 0.45, above: 1.3, below: 1.3 };
  if (base === "rest.semibrevis") return { left: 0.35, right: 0.35, above: 0.12, below: 0.75 };
  // A breve rest fills one staff space from its line up to the next line.
  // The old box was only a minim-rest tall and sat on the middle of that
  // space, so it missed the top of the drawn rest. The box is twice as
  // tall as before and shifted up to cover the drawing.
  if (base === "rest.brevis") return { left: 0.3, right: 0.3, above: 1.15, below: 0.85 };
  if (base === "rest.minima" || base === "rest.semiminima" || base === "rest.fusa" || base === "rest.semifusa") {
    const above = base === "rest.semifusa" ? 1.3 : base === "rest.fusa" ? 1.15 : 1.0;
    return { left: 0.4, right: 0.4, above, below: 0.15 };
  }
  if (base === "rest.maxima") return { left: 0.3, right: 0.3, above: 2.15, below: 1.15 };
  // Both kinds of longa rest are drawn across the same two staff spaces.
  if (base.startsWith("rest.longa")) return { left: 0.3, right: 0.3, above: 1.1, below: 1.1 };
  if (base === "custos") return { left: 0.5, right: 0.5, above: 0.8, below: 0.8 };
  if (base === "dot") return { left: 0.25, right: 0.25, above: 0.25, below: 0.25 };
  if (base === "fermata" || base === "signum.congruentiae") return { left: 0.7, right: 0.7, above: 0.6, below: 0.6 };
  if (base.startsWith("mensur.")) return { left: 0.85, right: 0.85, above: 1.3, below: 1.3 };
  if (base.startsWith("proport.")) return { left: 0.55, right: 0.55, above: 0.8, below: 0.8 };
  if (base.startsWith("ligature")) return { left: 1.5, right: 1.5, above: 1.0, below: 1.0 };
  if (base === "barLine" || base.startsWith("barLine.")) return { left: 0.2, right: 0.2, above: 2.2, below: 2.2 };
  if (base === "repeat.sign") return { left: 0.5, right: 0.5, above: 2.2, below: 2.2 };
  return { left: 0.65, right: 0.65, above: 0.55, below: 0.55 };
}

/**
 * How far the Petrucci G clef reaches above and below its own G line.
 * The font draws that line at the glyph origin, so the curl sits on the
 * line the clef names. The overall height stays the old 4.2 staff spaces,
 * and the leftover is shared in the same proportion as the real outline.
 */
function gClefExtents(): BoxExtents {
  const g = PARMESAN["clefs.petrucci.g"];
  const left = 0.7, right = 0.7, overall = 4.2;
  if (!g || !(g.h > 0)) return { left, right, above: 2.6, below: 1.6 };
  const aboveGlyph = -g.y;
  const belowGlyph = g.y + g.h;
  const span = aboveGlyph + belowGlyph;
  if (!(span > 0) || !(aboveGlyph > 0) || !(belowGlyph > 0)) {
    return { left, right, above: 2.6, below: 1.6 };
  }
  return { left, right, above: overall * aboveGlyph / span, below: overall * belowGlyph / span };
}

/** A box of about the symbol's size around a click (sizes in staff spaces). */
export function boxAround(cls: string, x: number, y: number, space: number, opts?: { stemUp?: boolean; pos?: number | null }): [number, number, number, number] {
  const e = boxExtents(cls, opts);
  const left = Math.max(1.5, e.left * space);
  const right = Math.max(1.5, e.right * space);
  const above = Math.max(1.5, e.above * space);
  const below = Math.max(1.5, e.below * space);
  const W = Math.max(3, left + right), H = Math.max(3, above + below);
  return [Math.round(x - left), Math.round(y - above), Math.round(W), Math.round(H)];
}
