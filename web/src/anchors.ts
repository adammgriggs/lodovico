// Where each placeable symbol sits relative to the pointer.
//
// The drawing origin is the point the glyph is drawn from: a note-head
// centre, a clef's named line, a rest's hanging or standing line. The
// intuitive click is where a person aims: the same origin for most signs,
// and the visual centre of a rest, because that is the ink they see.
//
// clickDy is how far that click sits from the drawing origin, in staff
// spaces. Positive means the click is below the origin (SVG y grows down).
import { PALETTE } from "./palette";

export type SymbolAnchor = {
  cls: string;
  /** What the drawing origin is. */
  origin: string;
  /** Click point relative to the drawing origin, in staff spaces. */
  clickDy: number;
};

const REST_CLICK: Record<string, { origin: string; clickDy: number }> = {
  // A breve rest fills the space above its line; the eye aims at that space.
  "rest.brevis": { origin: "hanging line", clickDy: -0.50 },
  // A semibreve rest hangs below its line.
  "rest.semibrevis": { origin: "hanging line", clickDy: 0.31 },
  "rest.minima": { origin: "standing line", clickDy: -0.31 },
  "rest.semiminima": { origin: "standing line", clickDy: -0.34 },
  "rest.fusa": { origin: "standing line", clickDy: -0.34 },
  "rest.semifusa": { origin: "standing line", clickDy: -0.44 },
  "rest.longa": { origin: "centre line", clickDy: 0 },
  "rest.longa.perfecta": { origin: "centre line", clickDy: 0 },
  "rest.longa.imperfecta": { origin: "centre line", clickDy: 0 },
  // The maxima rest rises two spaces and drops one; the eye aims near the middle.
  "rest.maxima": { origin: "centre line", clickDy: -0.50 },
};

function originOf(cls: string): string {
  const base = cls.endsWith(".colored") ? cls.slice(0, -8) : cls;
  if (base.startsWith("note.")) return "head centre";
  if (base.startsWith("clef.G")) return "G-line curl";
  if (base.startsWith("clef.C")) return "named C line";
  if (base.startsWith("clef.F")) return "named F line";
  if (base.startsWith("rest.")) return REST_CLICK[base]?.origin || "rest line";
  if (base === "accid.flat") return "bowl";
  if (base.startsWith("accid.") || base === "custos" || base === "dot") return "staff step";
  if (base.startsWith("mensur.") || base.startsWith("proport.")) return "middle of the staff";
  if (base.startsWith("barLine") || base === "repeat.sign") return "staff middle";
  if (base.startsWith("ligature")) return "click";
  return "visual centre";
}

/** The anchor of one palette class, including a coloured note or rest. */
export function symbolAnchor(cls: string): SymbolAnchor {
  const base = (cls || "").endsWith(".colored") ? cls.slice(0, -8) : cls;
  const rest = REST_CLICK[base];
  return { cls, origin: originOf(cls), clickDy: rest ? rest.clickDy : 0 };
}

/** Every palette class, for the table-driven placement test. */
export function allSymbolAnchors(): SymbolAnchor[] {
  const extra = PALETTE.flatMap((p) => (p.cls.startsWith("note.") || p.cls.startsWith("rest.") ? [`${p.cls}.colored`] : []));
  return [...PALETTE.map((p) => p.cls), ...extra].map(symbolAnchor);
}

/**
 * Turn a click into the drawing-origin height the snap expects.
 * A rest click is the visual centre; the origin is the hanging line.
 */
export function clickToOriginY(cls: string, y: number, space: number): number {
  if (!Number.isFinite(y) || !(space > 0)) return y;
  return y - symbolAnchor(cls).clickDy * space;
}
