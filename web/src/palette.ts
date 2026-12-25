// The symbol palette of the correction tools: what can be added, and the value ladders
// used by "longer" / "shorter".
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

/** A mensuration sign or a proportion figure. It sits on the middle of the staff. */
export const isTimeSign = (cls: string) => cls.startsWith("mensur.") || cls.startsWith("proport.");

export const TIME_SIGNS = PALETTE.filter((p) => p.group === "Time").map((p) => p.cls);

/** A line or space may be stored for this symbol. A ligature is not one staff step. */
export { storesPlace } from "./snap";

/** A box of about the symbol's size around a click (sizes in staff spaces). */
export function boxAround(cls: string, x: number, y: number, space: number): [number, number, number, number] {
  let w = 1.3, h = 1.1;
  if (cls.startsWith("accid.")) [w, h] = [0.9, 2.2];
  else if (cls.startsWith("clef.")) [w, h] = [1.3, 3];
  else if (cls === "custos") [w, h] = [1, 1.6];
  else if (cls === "dot") [w, h] = [0.5, 0.5];
  else if (cls === "fermata" || cls === "signum.congruentiae") [w, h] = [1.4, 1.2];
  else if (cls.startsWith("mensur.")) [w, h] = [1.7, 2.6];
  else if (cls.startsWith("proport.")) [w, h] = [1.1, 1.6];
  else if (cls.startsWith("rest.longa.perfecta") || cls.startsWith("rest.maxima")) [w, h] = [0.6, 3];
  else if (cls.startsWith("rest.longa")) [w, h] = [0.6, 2];
  else if (cls.startsWith("rest.semifusa")) [w, h] = [0.8, 1.2];
  else if (cls.startsWith("rest.")) [w, h] = [0.7, 1];
  else if (cls.startsWith("ligature")) [w, h] = [3, 2];
  const W = Math.max(3, w * space), H = Math.max(3, h * space);
  return [Math.round(x - W / 2), Math.round(y - H / 2), Math.round(W), Math.round(H)];
}
