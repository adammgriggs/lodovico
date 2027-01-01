// The Palette tab: pick a symbol to add, or change the selected symbol's type.
//
// Pages and Project already share the left-hand group. This pane is the third
// tab in that group, so the facsimile can use the width that the old vertical
// strip used to take. The buttons still show notation drawings, highlight the
// current choice, and keep their tooltips. Keyboard shortcuts stay registered
// on the facsimile, which is always mounted.
import { PALETTE, VALUE_COLUMNS } from "./palette";
import { correctSymbol } from "./project";
import { getState, setState, useStore } from "./store";
import { PARMESAN } from "./glyphs/parmesan";
import { ShadowMark } from "./glyphs/draw";

/** Palette click: change the selected symbol's type, or choose what the Add tool puts down. */
export function pickPalette(cls: string) {
  const s = getState();
  const r = s.project?.regions.find((x) => x.id === s.regionId);
  if (cls.startsWith("mensur.") || cls.startsWith("proport.")) setState({ noteMens: cls });
  if (r && r.kind === "symbol" && s.tool !== "add") {
    if (r.cls !== cls) correctSymbol(r, { cls }, "change symbol type");
    return;
  }
  setState({ paletteCls: cls, tool: "add" });
}

/** Staff space used by the small palette drawings, in SVG units. */
export const PALETTE_SP = 8;

function clefGlyphName(cls: string): string {
  return cls === "clef.G" ? "clefs.petrucci.g" : cls === "clef.F" ? "clefs.petrucci.f" : "";
}

/**
 * How far the palette drawing of a G or F clef is moved, in SVG units.
 * Positive is down. The shift centres the drawn outline in the button, so the
 * space above and below is equal. The score overlay and the Add-symbol shadow
 * do not use this.
 */
export function paletteClefNudge(cls: string): number {
  const g = PARMESAN[clefGlyphName(cls)];
  if (!g) return 0;
  const box = paletteGlyphViewBox(cls).split(" ").map(Number);
  const boxCentre = box[1] + box[3] / 2;
  const glyphCentre = (g.y + g.h / 2) * PALETTE_SP;
  return Math.round((boxCentre - glyphCentre) * 1000) / 1000;
}

/**
 * True when this palette drawing reaches well below the middle of the button:
 * a clef, a bar line, or another tall sign. Those keep the taller square so
 * the drawing is not cut off.
 */
function paletteGlyphIsTall(cls: string): boolean {
  return cls.startsWith("clef.") || cls.startsWith("barLine") || cls === "repeat.sign" || cls.startsWith("ligature") || cls === "accid.natural";
}

/** The palette square for one symbol. F needs a little extra height so the glyph can sit with a margin. */
export function paletteGlyphViewBox(cls: string): string {
  if (cls === "clef.F") return "-18 -30 36 60";
  // Notes with upward stems, rests, dots and accidentals sit at or above the
  // middle. The old square left the whole lower half empty above the tag.
  // The Fair copy stem is longer now, so the top of the square is a little
  // higher and the drawing is not cut off.
  if (!paletteGlyphIsTall(cls)) return "-18 -32 36 44";
  return "-18 -28 36 56";
}

/** Pixel height of the palette drawing. A shorter square makes a shorter button. */
export function paletteGlyphSvgHeight(cls: string): number {
  const boxH = Number(paletteGlyphViewBox(cls).split(" ")[3]);
  return Math.round((boxH / 56) * 36);
}

/** Space above and below the palette drawing of this clef, in SVG units. */
export function paletteClefGaps(cls: string): { above: number; below: number } | null {
  const g = PARMESAN[clefGlyphName(cls)];
  if (!g) return null;
  const top = g.y * PALETTE_SP + paletteClefNudge(cls);
  const bottom = (g.y + g.h) * PALETTE_SP + paletteClefNudge(cls);
  const box = paletteGlyphViewBox(cls).split(" ").map(Number);
  return { above: top - box[1], below: box[1] + box[3] - bottom };
}

/** True when the palette drawing of this clef sits inside its button, with a small margin. */
export function paletteClefFits(cls: string, margin = 1.5): boolean {
  const gaps = paletteClefGaps(cls);
  return !!gaps && gaps.above >= margin && gaps.below >= margin;
}

/** True when the palette drawing of this clef has equal space above and below. */
export function paletteClefCentred(cls: string): boolean {
  const gaps = paletteClefGaps(cls);
  return !!gaps && Math.abs(gaps.above - gaps.below) < 0.01;
}

/** A small notation drawing for one palette button, so the eye can match the print. */
function PaletteGlyph({ cls }: { cls: string }) {
  const dy = paletteClefNudge(cls);
  return (
    <svg class="pglyph" viewBox={paletteGlyphViewBox(cls)} width="28" height={paletteGlyphSvgHeight(cls)} aria-hidden="true">
      <g transform={dy ? `translate(0,${dy})` : undefined}>
        {/* Palette drawings have no source stem to read, so the usual
            rule still chooses the direction: up on the middle line and
            below. The stem itself is drawn the Fair copy way: centred
            on the head and started at the corner it points from. */}
        <ShadowMark cls={cls} pos={4} sp={PALETTE_SP} sx={0} sy={0} free={true} ix={0} iy={0} stemCentered={true} />
      </g>
    </svg>
  );
}

function itemOf(cls: string) {
  return PALETTE.find((p) => p.cls === cls);
}

function PaletteButton({ cls, on }: { cls: string; on: boolean }) {
  const p = itemOf(cls);
  if (!p) return null;
  return (
    <button class={on ? "on" : ""} title={`${p.label} (${p.short})`} data-testid={`palette-${p.cls}`} onClick={() => pickPalette(p.cls)}>
      <PaletteGlyph cls={p.cls} />
      <span class="tag">{p.short}</span>
    </button>
  );
}

export function Palette() {
  const paletteCls = useStore((s) => s.paletteCls);
  const tool = useStore((s) => s.tool);
  const sel = useStore((s) => s.project?.regions.find((x) => x.id === s.regionId) || null);
  const editing = sel && sel.kind === "symbol" && tool !== "add";
  const chosen = (cls: string) => editing ? sel!.cls === cls : tool === "add" && paletteCls === cls;
  const groups = [...new Set(PALETTE.map((p) => p.group))].filter((g) => g !== "Notes" && g !== "Rests");
  return (
    <div class="palette" role="toolbar" aria-label="Symbol palette" data-testid="palette">
      <span class="ptitle">{editing ? "Change to:" : tool === "add" ? "Add:" : "Palette:"}</span>
      <span class="pgroup pvalues" title="Notes and rests">
        <small>Notes and rests</small>
        <span class="pvalue-grid">
          {VALUE_COLUMNS.map((col) => (
            <span class="pvalue-col" key={col.note}>
              <PaletteButton cls={col.note} on={chosen(col.note)} />
              {col.rests.map((cls) => <PaletteButton key={cls} cls={cls} on={chosen(cls)} />)}
            </span>
          ))}
        </span>
      </span>
      {groups.map((g) => (
        <span class="pgroup" title={g}>
          <small>{g}</small>
          {PALETTE.filter((p) => p.group === g).map((p) => (
            <PaletteButton key={p.cls} cls={p.cls} on={chosen(p.cls)} />
          ))}
        </span>
      ))}
    </div>
  );
}

export function PalettePanel() {
  return <Palette />;
}
