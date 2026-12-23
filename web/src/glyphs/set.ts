// Which set of notation outlines the bottom staff pane draws.
//
// The facsimile overlay and the Palette tab keep using the Parmesan drawings
// directly, so their look does not change. The staff pane asks here, so a
// later modern set can be plugged in by changing this one choice. There is
// no menu or setting for it: the Petrucci-style Parmesan set is the default,
// and it is the only set shipped now.
import { PARMESAN, type ParmesanGlyph } from "./parmesan";

/** The only glyph set shipped with Lodovico today. */
export const DEFAULT_GLYPH_SET = "parmesan";

/**
 * Internal choice of glyph set. Leave this as "parmesan" until a modern
 * music font is added. The staff pane reads this value; nothing on screen
 * offers a switch.
 */
export const GLYPH_SET: string = DEFAULT_GLYPH_SET;

export type GlyphOutline = ParmesanGlyph;

/** Outlines for the set named by GLYPH_SET. Unknown names fall back to Parmesan. */
export function glyphOutlines(): Record<string, GlyphOutline> {
  if (GLYPH_SET === "parmesan") return PARMESAN;
  return PARMESAN;
}

/** True when the staff pane should draw with the same Parmesan marks as the overlay. */
export function usesParmesanGlyphs(): boolean {
  return GLYPH_SET === "parmesan" || !GLYPH_SET;
}
