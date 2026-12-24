// Overlay layers drawn on top of the page image.
//
// Each layer is a plug-in: the coordinator asks every registered layer to
// draw itself. The boxes layer and the Add-Symbol hover shadow sit beside
// two later layers: a persistent semi-transparent score overlay, and the
// lyric underlay with dashed links from each syllable to its note.
//
// Notes, rests and most signs are drawn from Parmesan outlines (LilyPond's
// ancient-notation glyphs). The same drawings are used for the score overlay,
// the Add-symbol shadow, and the Palette tab, so the three stay in step.
// Confirmed symbols stay darker ink; suggestions stay softer and dashed.
// A few signs have no Parmesan drawing (natural, double sharp, double flat,
// fermata, signum, ligatures, bar lines, and proportion figures). Those keep
// simple shapes of their own. Proportion figures are filled mensural numerals,
// large enough to read on the staff.
import type { Layout, Region, SymbolReading, UnderlaySyllable } from "../api";
import { KIND_COLOURS } from "../project";
import { spell, spellLetter } from "../notenames";
import { showSymbol } from "../review";
import { ledgerPositions, staffAt, yForPos } from "../snap";
import { getState } from "../store";
import { HANDLES, largestFirst, type Box, type Carry, type Drag, type UnderlayLink } from "./interaction";
import type { Xf } from "./viewport";
import { PARMESAN, type ParmesanGlyph } from "../glyphs/parmesan";

type GlyphMap = Record<string, ParmesanGlyph>;

export type OverlayContext = {
  xf: Xf;
  page: { width: number; height: number };
  regions: Region[];
  regionId: string | null;
  tool: string;
  layout: Layout | null;
  reading: { page?: string; symbols: Record<string, SymbolReading> } | null;
  reviewShow: string;
  reviewClass: string;
  showStaves: boolean;
  showOverlay: boolean;
  showScoreOverlay: boolean;
  showUnderlay: boolean;
  underlay: UnderlaySyllable[];
  syllableId: string | null;
  underlayLink: UnderlayLink | null;
  drag: Drag | null;
  carry: Carry | null;
  hover: { x: number; y: number } | null;
  paletteCls: string;
  alt: boolean;
  noteInput: boolean;
  noteCursor: { x: number; top: number; bottom: number } | null;
  newKind: string;
  onStartEdit: (e: PointerEvent, region: Region, handle: string) => void;
  onPickSyllable?: (e: PointerEvent, syl: UnderlaySyllable) => void;
  onPickNote?: (e: PointerEvent, region: Region) => void;
};

export type OverlayLayer = {
  id: string;
  draw: (ctx: OverlayContext) => any;
};

/**
 * Draw one outline from the given glyph set, scaled to the staff space.
 * The path is already in staff spaces. The score overlay and the Add-symbol
 * shadow fill this shape and do not stroke it, because a stroke on a scaled
 * path grows with the glyph.
 */
function ParmesanPath({ name, sp, dx = 0, dy = 0, centerX = false, glyphs = PARMESAN }: { name: string; sp: number; dx?: number; dy?: number; centerX?: boolean; glyphs?: GlyphMap }) {
  const g = glyphs[name];
  if (!g) return null;
  const x = (centerX ? -g.width / 2 : 0) + dx;
  return <path class="shadow-head" transform={`translate(${x * sp},${dy * sp}) scale(${sp})`} d={g.d} />;
}

function headGlyph(base: string, coloured: boolean, up: boolean): string | null {
  // LilyPond's Petrucci style: diamond heads for the semibreve and shorter,
  // mensural heads for breve, longa and maxima, because Parmesan has no
  // separate Petrucci drawings of those longer values.
  if (base === "note.maxima") {
    if (coloured) return up ? "noteheads.uM3blackmensural" : "noteheads.dM3blackmensural";
    return up ? "noteheads.uM3mensural" : "noteheads.dM3mensural";
  }
  if (base === "note.longa") {
    if (coloured) return up ? "noteheads.uM2blackmensural" : "noteheads.dM2blackmensural";
    return up ? "noteheads.uM2mensural" : "noteheads.dM2mensural";
  }
  if (base === "note.brevis") return coloured ? "noteheads.sM1blackmensural" : "noteheads.sM1mensural";
  if (base === "note.semibrevis") return coloured ? "noteheads.s0blackpetrucci" : "noteheads.s0petrucci";
  if (base === "note.minima") return coloured ? "noteheads.s1blackpetrucci" : "noteheads.s1petrucci";
  if (base === "note.semiminima" || base === "note.fusa" || base === "note.semifusa") {
    return coloured ? "noteheads.s2blackpetrucci" : "noteheads.s2petrucci";
  }
  return null;
}

/** Where the stem meets the head. Modern drawing puts it to one side. Fair copy centres it. */
export function noteStemX(up: boolean, headW: number, centered: boolean): number {
  if (centered) return 0;
  return up ? headW * 0.42 : -headW * 0.42;
}

/**
 * How far a Fair copy stem runs, in staff spaces. The old drawing used this
 * length from the centre of the head. Fair copy now measures the same length
 * from the corner, so the stem outside the head is not shorter than before.
 */
export const FAIR_COPY_STEM = 2.3;

/**
 * Where the stem starts, measured from the centre of the note. Overlay and
 * Palette still start at the centre. Fair copy starts at the top corner when
 * the stem goes up, and at the bottom corner when it goes down, so the line
 * does not run through the hollow middle of the head.
 */
export function noteStemOriginY(up: boolean, halfH: number, centered: boolean): number {
  if (!centered) return 0;
  return up ? -halfH : halfH;
}

/**
 * Where the stem ends. Overlay and Palette keep the old tip. Fair copy keeps
 * the same stem length, now counted from the corner, and the flag hangs from
 * that tip.
 */
export function noteStemTipY(up: boolean, sp: number, originY: number, centered: boolean): number {
  const reach = sp * FAIR_COPY_STEM;
  if (!centered) return up ? -reach : reach;
  return up ? originY - reach : originY + reach;
}

/**
 * The stem direction printed in the source. The box of a stemmed note reaches
 * farther on the side of the stem. A correction by the person wins when one
 * is stored. Undefined means the direction cannot be told.
 */
export function printedStemUp(
  r: { y: number; h: number; stem_up?: boolean | null },
  headY: number | null | undefined,
  corrected?: boolean | null,
): boolean | undefined {
  if (typeof corrected === "boolean") return corrected;
  if (typeof r.stem_up === "boolean") return r.stem_up;
  if (headY == null || !(r.h > 0) || !Number.isFinite(headY)) return undefined;
  const above = headY - r.y;
  const below = r.y + r.h - headY;
  if (above > below + 2) return true;
  if (below > above + 2) return false;
  return undefined;
}

function NoteGlyph({ cls, pos, sp, stemUp, glyphs = PARMESAN, stemCentered = false }: { cls: string; pos: number; sp: number; stemUp?: boolean; glyphs?: GlyphMap; stemCentered?: boolean }) {
  const coloured = cls.endsWith(".colored");
  const base = coloured ? cls.slice(0, -8) : cls;
  const stemmed = base === "note.minima" || base === "note.semiminima" || base === "note.fusa" || base === "note.semifusa";
  const diamond = base === "note.semibrevis" || stemmed;
  const hw = sp * (base === "note.maxima" ? 0.95 : base === "note.longa" ? 0.75 : 0.55);
  const hh = sp * (diamond ? 0.4 : 0.42);
  // Follow the stem that was found. When the direction is unknown, notes on the
  // middle line and below usually have the stem up.
  const up = stemUp ?? pos <= 4;
  const nFlags = base === "note.fusa" ? 1 : base === "note.semifusa" ? 2 : 0;
  const glyph = headGlyph(base, coloured, up);
  const head = glyph ? glyphs[glyph] : null;
  if (head && glyph) {
    const headW = head.width * sp;
    const xStem = noteStemX(up, headW, stemCentered);
    // The Parmesan Petrucci heads reach half their stored height above and
    // below the centre. Fair copy starts the stem at that corner.
    const halfH = (head.h / 2) * sp;
    const yOrigin = noteStemOriginY(up, halfH, stemCentered);
    const yTip = noteStemTipY(up, sp, yOrigin, stemCentered);
    const flag = nFlags === 2 ? (up ? "flags.mensuralu24" : "flags.mensurald24")
      : nFlags === 1 ? (up ? "flags.mensuralu23" : "flags.mensurald23") : null;
    // Longa and maxima heads already include their stem. Shorter stemmed notes
    // use the Petrucci head, a plain stem, and Parmesan mensural flags.
    const longaOrMaxima = base === "note.longa" || base === "note.maxima";
    return (
      <g>
        <ParmesanPath name={glyph} sp={sp} centerX={true} glyphs={glyphs} />
        {stemmed && !longaOrMaxima && <line class="shadow-ink" x1={xStem} y1={yOrigin} x2={xStem} y2={yTip} />}
        {flag && <ParmesanPath name={flag} sp={sp} dx={xStem / sp} dy={yTip / sp} glyphs={glyphs} />}
      </g>
    );
  }
  const xStem = stemCentered ? 0 : (up ? hw * 0.82 : -hw * 0.82);
  const yOrigin = noteStemOriginY(up, hh, stemCentered);
  const yTip = noteStemTipY(up, sp, yOrigin, stemCentered);
  const dir = up ? 1 : -1;
  return (
    <g>
      {diamond
        ? <polygon class="shadow-head" points={`0,${-hh} ${hw},0 0,${hh} ${-hw},0`} />
        : <rect class="shadow-head" x={-hw} y={-hh} width={hw * 2} height={hh * 2} />}
      {stemmed && <line class="shadow-ink" x1={xStem} y1={yOrigin} x2={xStem} y2={yTip} />}
      {stemmed && Array.from({ length: nFlags }, (_, i) => {
        const y = yTip + dir * i * sp * 0.32;
        return <path key={i} class="shadow-ink" d={`M ${xStem} ${y} c ${sp * 0.2} ${dir * sp * 0.12}, ${sp * 0.7} ${dir * sp * 0.4}, ${sp * 0.22} ${dir * sp * 0.75}`} />;
      })}
    </g>
  );
}

function restGlyphName(cls: string): string | null {
  if (cls.startsWith("rest.maxima") || cls.startsWith("rest.longa.perfecta")) return "rests.M3mensural";
  if (cls.startsWith("rest.longa")) return "rests.M2mensural";
  if (cls.startsWith("rest.brevis")) return "rests.M1mensural";
  if (cls.startsWith("rest.semibrevis")) return "rests.0mensural";
  if (cls.startsWith("rest.minima")) return "rests.1mensural";
  if (cls.startsWith("rest.semiminima")) return "rests.2mensural";
  if (cls.startsWith("rest.semifusa")) return "rests.4mensural";
  if (cls.startsWith("rest.fusa")) return "rests.3mensural";
  return null;
}

function RestGlyph({ cls, sp, glyphs = PARMESAN }: { cls: string; sp: number; glyphs?: GlyphMap }) {
  const name = restGlyphName(cls);
  if (name && glyphs[name]) return <ParmesanPath name={name} sp={sp} centerX={true} glyphs={glyphs} />;
  const w = sp * 0.42;
  if (cls.startsWith("rest.longa.perfecta")) return <rect class="shadow-head" x={-w} y={-sp * 1.5} width={w * 2} height={sp * 3} />;
  if (cls.startsWith("rest.longa")) return <rect class="shadow-head" x={-w} y={-sp} width={w * 2} height={sp * 2} />;
  if (cls.startsWith("rest.brevis")) return <rect class="shadow-head" x={-w} y={-sp * 0.5} width={w * 2} height={sp} />;
  if (cls.startsWith("rest.semibrevis")) return <rect class="shadow-head" x={-w} y={-sp * 0.5} width={w * 2} height={sp * 0.72} />;
  if (cls.startsWith("rest.maxima")) return <rect class="shadow-head" x={-w * 1.3} y={-sp * 0.5} width={w * 2.6} height={sp} />;
  const top = -sp * 0.55, foot = sp * 0.5, left = cls.startsWith("rest.fusa") || cls.startsWith("rest.semifusa");
  const s = left ? -1 : 1;
  const flagged = cls.startsWith("rest.semiminima") || cls.startsWith("rest.fusa") || cls.startsWith("rest.semifusa");
  return (
    <g>
      <line class="shadow-ink" x1={0} y1={foot} x2={0} y2={top} />
      {flagged && <path class="shadow-ink" d={`M 0 ${top} c ${s * sp * 0.15} ${sp * 0.2}, ${s * sp * 0.55} ${sp * 0.45}, ${s * sp * 0.1} ${sp * 0.7}`} />}
      {cls.startsWith("rest.semifusa") && <path class="shadow-ink" d={`M 0 ${top + sp * 0.28} c ${s * sp * 0.15} ${sp * 0.2}, ${s * sp * 0.55} ${sp * 0.45}, ${s * sp * 0.1} ${sp * 0.7}`} />}
    </g>
  );
}

function mensurGlyphName(cls: string): string | null {
  if (!cls.startsWith("mensur.")) return null;
  const reversed = cls.includes("reversed");
  const cut = cls.includes("slash");
  const dotted = cls.includes(".dot");
  const circle = cls.startsWith("mensur.O");
  if (reversed && cut) return "timesig.mensural24";
  if (reversed) return "timesig.mensural48";
  if (circle && dotted) return "timesig.mensural94";
  if (circle && cut) return "timesig.mensural34";
  if (circle) return "timesig.mensural32";
  if (dotted) return "timesig.mensural64";
  if (cut) return "timesig.mensural22";
  return "timesig.mensural44";
}

/**
 * Height of a drawn proportion figure, in staff spaces. The printed sign is a
 * little under one staff space tall. Fair copy draws it at 1.8 so the numeral
 * stays easy to read, still inside the 1.6 to 2 staff-space range.
 */
export const PROPORTION_FIGURE_HEIGHT = 1.8;

/** Which proportion figure this class prints, or an empty string when it prints none. */
export function timeSignFigure(cls: string): "" | "2" | "3" | "3/2" {
  if (cls.startsWith("proport.")) {
    if (cls === "proport.3_2") return "3/2";
    if (cls.endsWith("2")) return "2";
    return "3";
  }
  if (cls.endsWith(".3")) return "3";
  if (cls.endsWith("_2")) return "3/2";
  if (cls.endsWith(".2")) return "2";
  return "";
}

/** How wide the drawn figure is, in staff spaces, so a neighbour can leave room. */
export function proportionFigureWidth(figure: "" | "2" | "3" | "3/2"): number {
  if (figure === "3/2") return 2.55;
  if (figure === "2" || figure === "3") return 1.16;
  return 0;
}

function scalePath(sp: number, parts: (string | number)[]): string {
  return parts.map((p) => (typeof p === "number" ? String(Math.round(p * sp * 1000) / 1000) : p)).join(" ");
}

/**
 * A filled 16th-century 3: a fairly flat top stroke, then the two curved bowls
 * of a mensural numeral, open on the left. The path is centred on the origin
 * and is PROPORTION_FIGURE_HEIGHT staff spaces tall.
 */
export function mensuralThreePath(sp: number): string {
  return scalePath(sp, [
    "M", -0.52, -0.90,
    "L", 0.30, -0.90,
    "C", 0.52, -0.90, 0.58, -0.76, 0.58, -0.56,
    "C", 0.58, -0.32, 0.42, -0.14, 0.14, -0.08,
    "C", 0.44, -0.02, 0.62, 0.18, 0.62, 0.42,
    "C", 0.62, 0.70, 0.36, 0.90, 0.00, 0.90,
    "C", -0.30, 0.90, -0.48, 0.74, -0.48, 0.50,
    "L", -0.30, 0.50,
    "C", -0.30, 0.64, -0.16, 0.74, 0.00, 0.74,
    "C", 0.20, 0.74, 0.40, 0.60, 0.40, 0.42,
    "C", 0.40, 0.24, 0.24, 0.12, 0.02, 0.10,
    "L", -0.04, -0.08,
    "C", 0.18, -0.12, 0.38, -0.28, 0.38, -0.52,
    "C", 0.38, -0.66, 0.26, -0.74, 0.08, -0.74,
    "L", -0.52, -0.74,
    "Z",
  ]);
}

/**
 * A filled 16th-century 2: a curved top, a diagonal down to the left, and a
 * flat foot. Same height as the mensural 3, so the two figures match.
 */
export function mensuralTwoPath(sp: number): string {
  return scalePath(sp, [
    "M", -0.40, -0.40,
    "C", -0.40, -0.78, -0.16, -0.90, 0.08, -0.90,
    "C", 0.40, -0.90, 0.54, -0.70, 0.54, -0.48,
    "C", 0.54, -0.26, 0.38, -0.12, 0.16, -0.04,
    "L", -0.26, 0.72,
    "L", 0.50, 0.72,
    "L", 0.50, 0.90,
    "L", -0.52, 0.90,
    "L", -0.52, 0.70,
    "L", 0.20, -0.02,
    "C", 0.34, -0.10, 0.36, -0.28, 0.36, -0.46,
    "C", 0.36, -0.62, 0.24, -0.74, 0.08, -0.74,
    "C", -0.08, -0.74, -0.22, -0.64, -0.22, -0.40,
    "Z",
  ]);
}

/** A short filled slash between the 3 and the 2 of a 3/2 figure. */
function mensuralSlashPath(sp: number): string {
  return scalePath(sp, [
    "M", -0.10, 0.78,
    "L", 0.02, 0.78,
    "L", 0.14, -0.78,
    "L", 0.02, -0.78,
    "Z",
  ]);
}

/**
 * Draw one proportion figure as filled mensural numerals. A lone 3 or 2 sits
 * on the origin. A 3/2 places the 3, a slash, and the 2 side by side.
 */
function ProportionFigure({ figure, sp }: { figure: "2" | "3" | "3/2"; sp: number }) {
  if (figure === "3/2") {
    return (
      <g data-proportion="3/2" data-figure-height={String(PROPORTION_FIGURE_HEIGHT)}>
        <path class="shadow-head" transform={`translate(${-0.72 * sp},0)`} d={mensuralThreePath(sp)} />
        <path class="shadow-head" d={mensuralSlashPath(sp)} />
        <path class="shadow-head" transform={`translate(${0.78 * sp},0)`} d={mensuralTwoPath(sp)} />
      </g>
    );
  }
  return (
    <g data-proportion={figure} data-figure-height={String(PROPORTION_FIGURE_HEIGHT)}>
      <path class="shadow-head" d={figure === "2" ? mensuralTwoPath(sp) : mensuralThreePath(sp)} />
    </g>
  );
}

/**
 * Where a figure sits when it is printed beside a mensuration sign. The sign
 * is centred on the origin, so the figure starts just to its right and is
 * itself centred in the space it needs.
 */
function figureBesideSignX(figure: "2" | "3" | "3/2", sp: number): number {
  const signHalf = 0.85;
  const gap = 0.2;
  return sp * (signHalf + gap + proportionFigureWidth(figure) / 2);
}

function TimeGlyph({ cls, sp, glyphs = PARMESAN }: { cls: string; sp: number; glyphs?: GlyphMap }) {
  const cut = cls.includes("slash");
  const dot = cls.endsWith(".dot");
  const reversed = cls.includes("reversed");
  const circle = cls.startsWith("mensur.O");
  const figure = timeSignFigure(cls);
  const flip = reversed ? -1 : 1;
  const mens = mensurGlyphName(cls);
  const drawn = mens && glyphs[mens];
  const figureX = figure && cls.startsWith("mensur.") ? figureBesideSignX(figure, sp) : 0;
  return (
    <g>
      {drawn ? <ParmesanPath name={mens!} sp={sp} centerX={true} glyphs={glyphs} />
        : cls.startsWith("mensur.") && (circle
        ? <circle class="shadow-ink" cx="0" cy="0" r={sp * 0.55} />
        : <path class="shadow-ink" d={`M ${flip * sp * 0.35} ${-sp * 0.7} c ${flip * -sp * 0.95} ${sp * 0.15}, ${flip * -sp * 0.95} ${sp * 1.25}, 0 ${sp * 1.4}`} />)}
      {!drawn && cut && <line class="shadow-ink" x1="0" y1={-sp * 0.85} x2="0" y2={sp * 0.85} />}
      {!drawn && dot && <circle class="shadow-head" cx="0" cy="0" r={sp * 0.08} />}
      {figure && (
        <g transform={`translate(${figureX},0)`}>
          <ProportionFigure figure={figure} sp={sp} />
        </g>
      )}
    </g>
  );
}

function cClefGlyph(pos: number): string {
  if (pos <= 0) return "clefs.petrucci.c1";
  if (pos <= 2) return "clefs.petrucci.c2";
  if (pos <= 4) return "clefs.petrucci.c3";
  if (pos <= 6) return "clefs.petrucci.c4";
  return "clefs.petrucci.c5";
}

function SignGlyph({ cls, sp, pos, glyphs = PARMESAN }: { cls: string; sp: number; pos: number; glyphs?: GlyphMap }) {
  if (cls === "accid.flat" && glyphs["accidentals.mensuralM1"]) {
    return <ParmesanPath name="accidentals.mensuralM1" sp={sp} centerX={true} glyphs={glyphs} />;
  }
  if (cls === "accid.sharp" && glyphs["accidentals.mensural1"]) {
    return <ParmesanPath name="accidentals.mensural1" sp={sp} centerX={true} glyphs={glyphs} />;
  }
  if (cls === "accid.flat") {
    return (
      <g>
        <line class="shadow-ink" x1={-sp * 0.12} y1={-sp * 0.95} x2={-sp * 0.12} y2={sp * 0.55} />
        <path class="shadow-ink" d={`M ${-sp * 0.12} ${sp * 0.05} c ${sp * 0.55} ${-sp * 0.05}, ${sp * 0.55} ${sp * 0.55}, 0 ${sp * 0.45}`} />
      </g>
    );
  }
  if (cls === "accid.dblflat") {
    return (
      <g>
        <line class="shadow-ink" x1={-sp * 0.28} y1={-sp * 0.95} x2={-sp * 0.28} y2={sp * 0.55} />
        <path class="shadow-ink" d={`M ${-sp * 0.28} ${sp * 0.05} c ${sp * 0.4} ${-sp * 0.05}, ${sp * 0.4} ${sp * 0.55}, 0 ${sp * 0.45}`} />
        <line class="shadow-ink" x1={sp * 0.02} y1={-sp * 0.95} x2={sp * 0.02} y2={sp * 0.55} />
        <path class="shadow-ink" d={`M ${sp * 0.02} ${sp * 0.05} c ${sp * 0.4} ${-sp * 0.05}, ${sp * 0.4} ${sp * 0.55}, 0 ${sp * 0.45}`} />
      </g>
    );
  }
  if (cls === "accid.dblsharp") {
    return (
      <g>
        <line class="shadow-ink" x1={-sp * 0.28} y1={-sp * 0.28} x2={sp * 0.28} y2={sp * 0.28} />
        <line class="shadow-ink" x1={-sp * 0.28} y1={sp * 0.28} x2={sp * 0.28} y2={-sp * 0.28} />
      </g>
    );
  }
  if (cls === "accid.sharp" || cls === "accid.natural") {
    const s = cls === "accid.natural" ? 0.55 : 1;
    return (
      <g>
        <line class="shadow-ink" x1={-sp * 0.18} y1={-sp * 0.7} x2={-sp * 0.18} y2={sp * 0.7} />
        <line class="shadow-ink" x1={sp * 0.18} y1={-sp * 0.7} x2={sp * 0.18} y2={sp * 0.7} />
        <line class="shadow-ink" x1={-sp * 0.42} y1={-sp * 0.12 * s} x2={sp * 0.42} y2={sp * 0.18 * s} />
        <line class="shadow-ink" x1={-sp * 0.42} y1={sp * 0.22 * s} x2={sp * 0.42} y2={-sp * 0.08 * s} />
      </g>
    );
  }
  if (cls === "dot") {
    return glyphs["dots.dotvaticana"]
      ? <ParmesanPath name="dots.dotvaticana" sp={sp} centerX={true} glyphs={glyphs} />
      : <circle class="shadow-head" cx="0" cy="0" r={sp * 0.16} />;
  }
  if (cls === "custos") {
    const name = pos <= 4 ? "custodes.mensural.u2" : "custodes.mensural.d2";
    return glyphs[name]
      ? <ParmesanPath name={name} sp={sp} centerX={true} glyphs={glyphs} />
      : <path class="shadow-ink" d={`M ${-sp * 0.35} ${sp * 0.15} l ${sp * 0.55} ${-sp * 0.35} l ${sp * 0.15} ${sp * 0.45} l ${-sp * 0.35} ${-sp * 0.05} z`} />;
  }
  if (cls === "barLine" || cls === "barLine.double") {
    return (
      <g>
        <line class="shadow-ink" x1="0" y1={-sp * 2} x2="0" y2={sp * 2} />
        {cls === "barLine.double" && <line class="shadow-ink" x1={sp * 0.25} y1={-sp * 2} x2={sp * 0.25} y2={sp * 2} />}
      </g>
    );
  }
  if (cls === "clef.C") {
    const name = cClefGlyph(pos);
    return glyphs[name] ? <ParmesanPath name={name} sp={sp} centerX={true} glyphs={glyphs} /> : (
      <g>
        <rect class="shadow-head" x={-sp * 0.28} y={-sp * 0.95} width={sp * 0.5} height={sp * 0.7} />
        <rect class="shadow-head" x={-sp * 0.28} y={sp * 0.25} width={sp * 0.5} height={sp * 0.7} />
      </g>
    );
  }
  if (cls === "clef.F") {
    return glyphs["clefs.petrucci.f"] ? <ParmesanPath name="clefs.petrucci.f" sp={sp} centerX={true} glyphs={glyphs} /> : (
      <g>
        <path class="shadow-ink" d={`M ${sp * 0.15} ${-sp * 0.7} c ${-sp * 0.9} ${sp * 0.15}, ${-sp * 0.2} ${sp * 1.3}, ${sp * 0.15} ${sp * 0.85}`} />
        <circle class="shadow-head" cx={sp * 0.32} cy={-sp * 0.18} r={sp * 0.08} />
        <circle class="shadow-head" cx={sp * 0.32} cy={sp * 0.18} r={sp * 0.08} />
      </g>
    );
  }
  if (cls === "clef.G") {
    return glyphs["clefs.petrucci.g"] ? <ParmesanPath name="clefs.petrucci.g" sp={sp} centerX={true} glyphs={glyphs} /> : (
      <path class="shadow-ink" d={
        `M ${sp * 0.02} ${sp * 0.05}
         C ${sp * 0.48} ${sp * 0.28}, ${sp * 0.5} ${-sp * 0.48}, 0 ${-sp * 0.5}
         C ${-sp * 0.5} ${-sp * 0.52}, ${-sp * 0.52} ${sp * 0.32}, ${sp * 0.04} ${sp * 0.22}
         C ${sp * 0.32} ${sp * 0.16}, ${sp * 0.24} ${-sp * 1.15}, ${-sp * 0.02} ${-sp * 1.28}`
      } />
    );
  }
  if (cls === "fermata") {
    return (
      <g>
        <path class="shadow-ink" d={`M ${-sp * 0.55} ${sp * 0.05} q ${sp * 0.55} ${-sp * 0.7} ${sp * 1.1} 0`} />
        <circle class="shadow-head" cx="0" cy={sp * 0.22} r={sp * 0.1} />
      </g>
    );
  }
  if (cls === "signum.congruentiae") {
    return (
      <g>
        <circle class="shadow-ink" cx="0" cy={-sp * 0.15} r={sp * 0.28} />
        <line class="shadow-ink" x1="0" y1={sp * 0.12} x2="0" y2={sp * 0.55} />
      </g>
    );
  }
  if (cls.startsWith("mensur.") || cls.startsWith("proport.")) return <TimeGlyph cls={cls} sp={sp} glyphs={glyphs} />;
  return <circle class="shadow-head" cx="0" cy="0" r={sp * 0.28} />;
}

export function ShadowMark({ cls, pos, sp, sx, sy, free, ix, iy, stemUp, glyphs = PARMESAN, stemCentered = false }: { cls: string; pos: number; sp: number; sx: number; sy: number; free: boolean; ix: number; iy: number; stemUp?: boolean; glyphs?: GlyphMap; stemCentered?: boolean }) {
  const ledgers = free ? [] : ledgerPositions(pos);
  const half = sp * 1.25;
  const ixText = Number.isFinite(ix) ? String(Math.round(ix * 100) / 100) : "";
  const iyText = Number.isFinite(iy) ? String(Math.round(iy * 100) / 100) : "";
  return (
    <g class="shadow" data-testid="shadow-note" data-pos={free ? "" : String(pos)} data-cls={cls} data-free={free ? "1" : "0"} data-ix={ixText} data-iy={iyText} transform={`translate(${sx},${sy})`}>
      <circle data-testid="shadow-head" cx="0" cy="0" r="2" fill="none" />
      {ledgers.map((p) => (
        <line key={p} class="shadow-ledger" data-testid="shadow-ledger" x1={-half} x2={half} y1={((pos - p) * sp) / 2} y2={((pos - p) * sp) / 2} />
      ))}
      {cls.startsWith("rest.") ? <RestGlyph cls={cls} sp={sp} glyphs={glyphs} /> : cls.startsWith("note.") ? <NoteGlyph cls={cls} pos={pos} sp={sp} stemUp={stemUp} glyphs={glyphs} stemCentered={stemCentered} /> : <SignGlyph cls={cls} sp={sp} pos={pos} glyphs={glyphs} />}
    </g>
  );
}

/** Extra words on a facsimile label: a note's spelled pitch, or an accidental's letter. */
function symbolNote(r: Region, rd?: SymbolReading): string {
  if (r.kind !== "symbol") return "";
  let t = "";
  if ((r.cls || "").startsWith("note.") && rd?.pname) {
    t += ` ${spell(rd.pname, rd.oct, rd.accid_ges, getState().noteLanguage)}${rd.how === "user" ? "*" : ""}`;
  } else if (rd?.pitch && (r.cls || "").startsWith("note.")) t += ` ${rd.pitch}${rd.how === "user" ? "*" : ""}`;
  // An accidental is tagged with the letter of the staff step it sits on, without an octave.
  if ((r.cls || "").startsWith("accid.") && rd?.pname) {
    t += ` ${spellLetter(rd.pname, getState().noteLanguage)}${rd.how === "user" ? "*" : ""}`;
  }
  if ((r.cls || "").startsWith("accid.") && (r.heeded === false || rd?.heeded === false)) t += " unheeded";
  if (r.edited) t += " ✎";
  return t;
}

function labelTop(x: number, y: number, text: string, placed: { x: number; y: number; w: number; h: number }[]) {
  const w = Math.max(28, text.length * 8.6);
  const h = 18;
  let top = y - 8;
  for (let n = 0; n < 8; n++) {
    const hit = placed.some((p) => x < p.x + p.w + 6 && x + w > p.x - 6 && top > p.y - p.h - 2 && top - h < p.y + 2);
    if (!hit) break;
    top -= h;
  }
  placed.push({ x, y: top, w, h });
  return top;
}

function liveBox(r: Region, drag: Drag | null, carry: Carry | null): { box: Box; rot: number } {
  let box: Box = { x: r.x, y: r.y, w: r.w, h: r.h };
  let rot = r.rotate;
  if (carry && carry.region.id === r.id) box = carry.box;
  else if (drag && "region" in drag && drag.region.id === r.id) {
    if (drag.mode === "rotate") rot = drag.rotate;
    else box = drag.box;
  }
  return { box, rot };
}

/** Boxes, labels, resize handles. Handles stay visible in Add Symbol mode. */
export const boxesLayer: OverlayLayer = {
  id: "boxes",
  draw(ctx) {
    if (!ctx.showOverlay) return null;
    const { xf } = ctx;
    const S = (b: Box) => ({ x: xf.ox + b.x * xf.s, y: xf.oy + b.y * xf.s, w: b.w * xf.s, h: b.h * xf.s });
    const shapes = ctx.regions.map((r) => {
      const live = liveBox(r, ctx.drag, ctx.carry);
      return { r, box: live.box, rot: live.rot };
    });
    const placedLabels: { x: number; y: number; w: number; h: number }[] = [];
    const showHandles = ctx.tool === "select" || ctx.tool === "add";
    return (
      <g class="layer-boxes" data-layer="boxes">
        {ctx.showStaves && ctx.layout && ctx.layout.width === ctx.page.width && (
          <g class="stafflines" data-testid="stafflines">
            {ctx.layout.staves.map((st) => st.lines.map((ln) => (
              <polyline points={ln.map(([x, y]) => `${xf.ox + x * xf.s},${xf.oy + y * xf.s}`).join(" ")} />
            )))}
          </g>
        )}
        {shapes.filter(({ r }) => r.id === ctx.regionId || showSymbol(r, ctx.reviewShow as any, ctx.reviewClass)).sort(largestFirst).map(({ r, box, rot }) => {
          const s = S(box);
          const colour = KIND_COLOURS[r.kind] || "#333";
          const selected = r.id === ctx.regionId;
          const suggested = r.status === "suggested";
          const cx = s.x + s.w / 2, cy = s.y + s.h / 2;
          const rad = (rot * Math.PI) / 180;
          const R = Math.max(16, Math.min(s.w, s.h) / 2 - 8);
          const tx = cx + Math.cos(rad) * R, ty = cy + Math.sin(rad) * R;
          const note = symbolNote(r, ctx.reading?.page === r.page_id ? ctx.reading.symbols[r.id] : undefined);
          const caption = `${r.label || (r.kind === "symbol" && r.cls ? r.cls.replace(/^note\./, "") : r.kind)}${note}${rot ? ` ↻${Math.round(rot)}°` : ""}${suggested ? ` ? ${Math.round((r.confidence ?? 0) * 100)}%` : ""}`;
          const labelY = labelTop(s.x, s.y, caption, placedLabels);
          return (
            <g class={`region${selected ? " selected" : ""}${suggested ? " suggested" : ""}${r.edited ? " corrected" : ""}`} data-region={r.id} key={r.id}>
              {selected && <rect class="halo" x={s.x - 5} y={s.y - 5} width={Math.max(1, s.w) + 10} height={Math.max(1, s.h) + 10} />}
              <rect
                class="body"
                x={s.x}
                y={s.y}
                width={Math.max(1, s.w)}
                height={Math.max(1, s.h)}
                style={{ stroke: selected ? "#e26a00" : colour, fill: selected ? "#e26a0033" : `${colour}0d` }}
                onPointerDown={(ctx.tool === "select" || ctx.tool === "add") ? ((e: PointerEvent) => ctx.onStartEdit(e, r, "body")) as any : undefined}
              />
              {(selected || rot !== 0) && s.w > 14 && s.h > 14 && (
                <g class="direction" style={{ stroke: colour }}>
                  <line x1={cx} y1={cy} x2={tx} y2={ty} />
                  <circle cx={tx} cy={ty} r={selected ? 6 : 3} style={{ fill: colour }} class={selected && ctx.tool === "select" ? "rot-handle" : ""}
                    onPointerDown={selected && ctx.tool === "select" ? ((e: PointerEvent) => ctx.onStartEdit(e, r, "rotate")) as any : undefined} data-testid={selected ? "rotate-handle" : undefined} />
                </g>
              )}
              {(r.kind !== "symbol" || selected || s.h >= 48) && <text x={s.x + 2} y={labelY} class={`label${selected ? " active" : ""}`} style={{ fill: selected ? "#9a3d00" : colour }}>
                {caption}
              </text>}
              {selected && showHandles &&
                HANDLES.map((hd) => {
                  const hx = s.x + (hd.includes("w") ? 0 : hd.includes("e") ? s.w : s.w / 2);
                  const hy = s.y + (hd.includes("n") ? 0 : hd.includes("s") ? s.h : s.h / 2);
                  return (
                    <rect class={`handle h-${hd}`} x={hx - 6} y={hy - 6} width="12" height="12" data-handle={hd}
                      onPointerDown={((e: PointerEvent) => ctx.onStartEdit(e, r, hd)) as any} />
                  );
                })}
            </g>
          );
        })}
      </g>
    );
  },
};

/** Hover shadow while adding a symbol. Snaps from the raw pointer, never from a previous snap. */
export const hoverShadowLayer: OverlayLayer = {
  id: "hover-shadow",
  draw(ctx) {
    if (!ctx.showOverlay || ctx.tool !== "add" || ctx.drag || ctx.carry || !ctx.hover) return null;
    return null; // the coordinator draws the snapped shadow; this layer is the plug-in slot
  },
};

/** True when the box reaches farther above the note head than below it. */
function stemGoesUp(r: Region, ctx: OverlayContext): boolean | undefined {
  const rd = ctx.reading?.page === r.page_id ? ctx.reading.symbols[r.id] : undefined;
  const head = typeof rd?.y === "number" ? rd.y : null;
  return printedStemUp(r, head);
}

/** Where a recognised symbol sits on the staff, in page pixels. */
function symbolSpot(r: Region, ctx: OverlayContext): { x: number; y: number; pos: number; sp: number; free: boolean } {
  const cx = r.x + r.w / 2, cy = r.y + r.h / 2;
  const rd = ctx.reading?.page === r.page_id ? ctx.reading.symbols[r.id] : undefined;
  const st = staffAt(ctx.layout, cx, cy);
  const pos = (r.pos ?? rd?.pos ?? st?.pos ?? 4);
  if (st) {
    return { x: cx, y: yForPos(st, pos), pos, sp: st.space, free: false };
  }
  return { x: cx, y: cy, pos, sp: Math.max(6, Math.min(r.w, r.h)), free: true };
}

/**
 * Persistent score overlay: every recognised or confirmed symbol is drawn as
 * its notation glyph at the snapped staff position, right on the facsimile.
 * Confirmed symbols are darker ink; suggestions are softer and dashed.
 * This layer has its own toggle, separate from the bounding boxes.
 */
export const scoreOverlayLayer: OverlayLayer = {
  id: "score-overlay",
  draw(ctx) {
    if (!ctx.showScoreOverlay) return null;
    const { xf } = ctx;
    const marks = ctx.regions.filter((r) => r.kind === "symbol" && r.cls);
    if (!marks.length) return null;
    return (
      <g class="layer-score" data-layer="score-overlay" data-testid="score-overlay">
        {marks.map((r) => {
          const spot = symbolSpot(r, ctx);
          const sp = spot.sp * xf.s;
          const sx = xf.ox + spot.x * xf.s, sy = xf.oy + spot.y * xf.s;
          if (!(sp > 0.5) || !Number.isFinite(sx) || !Number.isFinite(sy)) return null;
          const suggested = r.status === "suggested";
          return (
            <g key={r.id} class={`score-mark${suggested ? " suggested" : " confirmed"}`} data-region={r.id} data-status={r.status || "confirmed"}>
              <ShadowMark cls={r.cls || "other"} pos={spot.pos} sp={sp} sx={sx} sy={sy} free={spot.free} ix={spot.x} iy={spot.y} stemUp={stemGoesUp(r, ctx)} />
            </g>
          );
        })}
      </g>
    );
  },
};

/**
 * Lyric underlay: each syllable is drawn under its staff and joined to its
 * note by a dashed shadow line. Clicking a syllable (or the link) picks the
 * connection up; the next click on a note reassigns it.
 */
export const underlayLayer: OverlayLayer = {
  id: "underlay",
  draw(ctx) {
    if (!ctx.showUnderlay) return null;
    const { xf } = ctx;
    const syllables = (ctx.underlay || []).filter((s) => !ctx.page || true);
    if (!syllables.length && !ctx.underlayLink) return null;
    const notes = new Map(ctx.regions.filter((r) => r.kind === "symbol").map((r) => [r.id, r]));
    return (
      <g class="layer-underlay" data-layer="underlay" data-testid="underlay-layer">
        {syllables.map((syl) => {
          const note = syl.note_id ? notes.get(syl.note_id) : undefined;
          const sx = xf.ox + (syl.x + syl.w / 2) * xf.s;
          const sy = xf.oy + (syl.y + syl.h / 2) * xf.s;
          const nx = note ? xf.ox + (note.x + note.w / 2) * xf.s : sx;
          const ny = note ? xf.oy + (note.y + note.h / 2) * xf.s : sy;
          const selected = syl.id === ctx.syllableId || ctx.underlayLink?.syllableId === syl.id;
          const suggested = syl.status === "suggested";
          const label = `${syl.text || ""}${syl.hyphen_after ? "-" : ""}`;
          return (
            <g key={syl.id} class={`underlay-syl${selected ? " selected" : ""}${suggested ? " suggested" : ""}`} data-syllable={syl.id}>
              {note && <line class="underlay-link" data-testid="underlay-link" x1={sx} y1={sy} x2={nx} y2={ny} />}
              <circle class="underlay-anchor" cx={sx} cy={sy} r={5}
                onPointerDown={ctx.onPickSyllable ? ((e: PointerEvent) => ctx.onPickSyllable!(e, syl)) as any : undefined} />
              <text class="underlay-text" x={sx} y={sy + 14} text-anchor="middle"
                onPointerDown={ctx.onPickSyllable ? ((e: PointerEvent) => ctx.onPickSyllable!(e, syl)) as any : undefined}>
                {label}
              </text>
            </g>
          );
        })}
        {ctx.underlayLink && ctx.hover && (() => {
          const syl = syllables.find((s) => s.id === ctx.underlayLink!.syllableId);
          if (!syl) return null;
          const sx = xf.ox + (syl.x + syl.w / 2) * xf.s;
          const sy = xf.oy + (syl.y + syl.h / 2) * xf.s;
          const hx = xf.ox + ctx.hover.x * xf.s, hy = xf.oy + ctx.hover.y * xf.s;
          return <line class="underlay-link pending" x1={sx} y1={sy} x2={hx} y2={hy} />;
        })()}
      </g>
    );
  },
};

const registry: OverlayLayer[] = [underlayLayer, boxesLayer, hoverShadowLayer, scoreOverlayLayer];

export function overlayLayers(): OverlayLayer[] {
  return registry.slice();
}

export function registerOverlayLayer(layer: OverlayLayer, beforeId?: string) {
  const i = beforeId ? registry.findIndex((l) => l.id === beforeId) : -1;
  if (i >= 0) registry.splice(i, 0, layer);
  else registry.push(layer);
}
