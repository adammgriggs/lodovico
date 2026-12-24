// Which set of notation outlines the bottom staff pane draws.
//
// The facsimile overlay and the Palette tab keep using the Parmesan drawings
// directly, so their look does not change. The staff pane asks this lookup.
// A later modern set can be added by registering its outlines and changing
// the one internal choice below. There is no menu or setting for it.
// The Petrucci-style Parmesan set is the default, and it is the only set
// shipped now.
import { PARMESAN, type ParmesanGlyph } from "./parmesan";

/** The only glyph set shipped with Lodovico today. */
export const DEFAULT_GLYPH_SET = "parmesan";

export type GlyphOutline = ParmesanGlyph;
export type GlyphOutlines = Record<string, GlyphOutline>;

const SETS: Record<string, GlyphOutlines> = {
  parmesan: PARMESAN,
};

/** Internal choice of glyph set. Nothing on screen offers a switch. */
let chosen = DEFAULT_GLYPH_SET;

/** The name of the set the staff pane draws with now. */
export function glyphSetName(): string {
  return chosen;
}

/**
 * Change the internal glyph-set choice. Used when a later set is plugged in,
 * and by the staff-pane tests. There is no control on the screens for this.
 */
export function chooseGlyphSet(name: string): void {
  chosen = name || DEFAULT_GLYPH_SET;
}

/** Add or replace a named set of outlines. Parmesan is registered already. */
export function registerGlyphSet(name: string, outlines: GlyphOutlines): void {
  if (!name) return;
  SETS[name] = outlines;
}

/**
 * Outlines the staff pane draws with. The chosen set is used when it has
 * been registered. An unknown name falls back to Parmesan.
 */
export function glyphOutlines(): GlyphOutlines {
  return SETS[chosen] || PARMESAN;
}

/** True when the staff pane is drawing with the shipped Parmesan set. */
export function usesParmesanGlyphs(): boolean {
  return glyphSetName() === "parmesan" || !SETS[chosen];
}
