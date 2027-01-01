// Parmesan and Petrucci drawings used on the facsimile, Fair copy, and Palette.
//
// Notes, rests and most signs are drawn from Parmesan outlines (LilyPond's
// ancient-notation glyphs). A few signs have no Parmesan drawing (natural,
// double sharp, double flat, fermata, signum, ligatures, bar lines, and
// proportion figures). The natural is a clean engraved outline from a
// period print. The figures 2 and 3 are numeral outlines drawn from
// Josefin Sans (SIL OFL 1.1). The other missing signs keep simple shapes.
//
// Glyph credits: Parmesan outlines from LilyPond's Emmentaler; numeral 3
// outline drawn from Josefin Sans (SIL OFL 1.1); natural drawn from a
// period print.
import { boxExtents } from "../palette";
import { ledgerPositions } from "../snap";
import { FIGURES } from "./figures";
import { NATURAL_PATH } from "./natural";
import { PARMESAN, type ParmesanGlyph } from "./parmesan";

type GlyphMap = Record<string, ParmesanGlyph>;

/**
 * Draw one outline from the given glyph set, scaled to the staff space.
 * The path is already in staff spaces. The score overlay and the Add-symbol
 * shadow fill this shape and do not stroke it, because a stroke on a scaled
 * path grows with the glyph.
 */
export function ParmesanPath({ name, sp, dx = 0, dy = 0, centerX = false, glyphs = PARMESAN }: { name: string; sp: number; dx?: number; dy?: number; centerX?: boolean; glyphs?: GlyphMap }) {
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

/** Where the stem meets the head. A centred stem sits on the middle of the head. A side stem sits to one side. */
export function noteStemX(up: boolean, headW: number, centered: boolean): number {
  if (centered) return 0;
  return up ? headW * 0.42 : -headW * 0.42;
}

/**
 * How far a Fair copy stem runs, in staff spaces, measured from the outer
 * tip of the note head. The Canzon print has a median total height of about
 * 4.32 staff spaces, of which the head is about 1.11, so the stem is about
 * 3.05 staff spaces.
 */
export const FAIR_COPY_STEM = 3.05;

/**
 * How far a stem on the facsimile score overlay runs, in staff spaces.
 * Half a staff space shorter than the Fair copy stem, so the overlay sits
 * closer to the printed notes without changing Fair copy or the Palette.
 */
export const OVERLAY_STEM_REACH_SP = 2.55;

/**
 * How far a centred stem starts inside the diamond tip, in staff spaces.
 * The thicker overlay stem has square corners that would otherwise stick
 * out past the point of the head. This tuck buries that end in the solid
 * bevel of the diamond, without reaching the hollow middle of a minim.
 */
export const STEM_HEAD_TUCK_SP = 0.15;

/**
 * Stem thickness on the facsimile score overlay, in staff spaces.
 * Measured from the Canzon print: median stem about 5px over an 18.68px
 * staff space is 0.268, and the lower quarter is 0.214. Rounded down a
 * little so the overlay stem stays close to the print without looking heavy.
 */
export const OVERLAY_STEM_WIDTH_SP = 0.20;

/** Stroke width for a score-overlay stem. Other drawings keep the stylesheet width. */
function overlayStemStroke(stemWidth?: number): { strokeWidth?: number; style?: { strokeWidth: number } } {
  if (stemWidth == null || !Number.isFinite(stemWidth) || !(stemWidth > 0)) return {};
  // The stylesheet sets a fixed overlay stroke. An inline width is needed so
  // the stem can grow with the staff when the facsimile is zoomed in.
  return { strokeWidth: stemWidth, style: { strokeWidth: stemWidth } };
}

/**
 * Where the stem starts, measured from the centre of the note. A side stem
 * starts at the centre. A centred stem starts a little inside the top corner
 * when it goes up, and a little inside the bottom corner when it goes down,
 * so the square end of the stem sits in the diamond instead of hanging off
 * the point. The start never crosses the centre of the head.
 */
export function noteStemOriginY(up: boolean, halfH: number, centered: boolean, sp = 0): number {
  if (!centered) return 0;
  const inset = Math.max(0, halfH - sp * STEM_HEAD_TUCK_SP);
  return up ? -inset : inset;
}

/**
 * Where the stem ends. A side stem keeps the old tip from the centre. A
 * centred stem still measures the stem length from the outer tip of the
 * head, so tucking the start does not shorten the visible stem. The flag
 * hangs from that tip. Fair copy and the Palette keep the Fair copy length.
 * The facsimile score overlay can pass a shorter reach.
 */
export function noteStemTipY(up: boolean, sp: number, originY: number, centered: boolean, halfH?: number, stemReach?: number): number {
  const reachSp = stemReach != null && Number.isFinite(stemReach) && stemReach > 0 ? stemReach : FAIR_COPY_STEM;
  const reach = sp * reachSp;
  if (!centered) return up ? -reach : reach;
  const outer = halfH != null && halfH > 0 ? halfH : Math.abs(originY) + sp * STEM_HEAD_TUCK_SP;
  return up ? -(outer + reach) : outer + reach;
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

export function NoteGlyph({ cls, pos, sp, stemUp, glyphs = PARMESAN, stemCentered = false, stemWidth, stemReach }: { cls: string; pos: number; sp: number; stemUp?: boolean; glyphs?: GlyphMap; stemCentered?: boolean; stemWidth?: number; stemReach?: number }) {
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
    // below the centre. A centred stem starts at that corner.
    const halfH = (head.h / 2) * sp;
    const yOrigin = noteStemOriginY(up, halfH, stemCentered, sp);
    const yTip = noteStemTipY(up, sp, yOrigin, stemCentered, halfH, stemReach);
    const flag = nFlags === 2 ? (up ? "flags.mensuralu24" : "flags.mensurald24")
      : nFlags === 1 ? (up ? "flags.mensuralu23" : "flags.mensurald23") : null;
    // Longa and maxima heads already include their stem. Shorter stemmed notes
    // use the Petrucci head, a plain stem, and Parmesan mensural flags.
    const longaOrMaxima = base === "note.longa" || base === "note.maxima";
    return (
      <g>
        <ParmesanPath name={glyph} sp={sp} centerX={true} glyphs={glyphs} />
        {stemmed && !longaOrMaxima && <line class="shadow-ink" x1={xStem} y1={yOrigin} x2={xStem} y2={yTip} {...overlayStemStroke(stemWidth)} />}
        {flag && <ParmesanPath name={flag} sp={sp} dx={xStem / sp} dy={yTip / sp} glyphs={glyphs} />}
      </g>
    );
  }
  const xStem = stemCentered ? 0 : (up ? hw * 0.82 : -hw * 0.82);
  const yOrigin = noteStemOriginY(up, hh, stemCentered, sp);
  const yTip = noteStemTipY(up, sp, yOrigin, stemCentered, hh, stemReach);
  const dir = up ? 1 : -1;
  return (
    <g>
      {diamond
        ? <polygon class="shadow-head" points={`0,${-hh} ${hw},0 0,${hh} ${-hw},0`} />
        : <rect class="shadow-head" x={-hw} y={-hh} width={hw * 2} height={hh * 2} />}
      {stemmed && <line class="shadow-ink" x1={xStem} y1={yOrigin} x2={xStem} y2={yTip} {...overlayStemStroke(stemWidth)} />}
      {stemmed && Array.from({ length: nFlags }, (_, i) => {
        const y = yTip + dir * i * sp * 0.32;
        return <path key={i} class="shadow-ink" d={`M ${xStem} ${y} c ${sp * 0.2} ${dir * sp * 0.12}, ${sp * 0.7} ${dir * sp * 0.4}, ${sp * 0.22} ${dir * sp * 0.75}`} {...overlayStemStroke(stemWidth)} />;
      })}
    </g>
  );
}

function restGlyphName(cls: string): string | null {
  if (cls.startsWith("rest.maxima")) return "rests.M3mensural";
  // Perfect and imperfect longa rests look the same in print: a stroke across
  // two staff spaces. They remain different symbols with different durations.
  if (cls.startsWith("rest.longa")) return "rests.M2mensural";
  if (cls.startsWith("rest.brevis")) return "rests.M1mensural";
  if (cls.startsWith("rest.semibrevis")) return "rests.0mensural";
  if (cls.startsWith("rest.minima")) return "rests.1mensural";
  if (cls.startsWith("rest.semiminima")) return "rests.2mensural";
  if (cls.startsWith("rest.semifusa")) return "rests.4mensural";
  if (cls.startsWith("rest.fusa")) return "rests.3mensural";
  return null;
}

export function RestGlyph({ cls, sp, glyphs = PARMESAN }: { cls: string; sp: number; glyphs?: GlyphMap }) {
  const name = restGlyphName(cls);
  if (name && glyphs[name]) return <ParmesanPath name={name} sp={sp} centerX={true} glyphs={glyphs} />;
  const w = sp * 0.42;
  if (cls.startsWith("rest.longa")) return <rect class="shadow-head" x={-w} y={-sp} width={w * 2} height={sp * 2} />;
  // The breve rest fills the space above its line, the same way the Parmesan drawing does.
  if (cls.startsWith("rest.brevis")) return <rect class="shadow-head" x={-w} y={-sp} width={w * 2} height={sp} />;
  if (cls.startsWith("rest.semibrevis")) return <rect class="shadow-head" x={-w} y={0} width={w * 2} height={sp * 0.72} />;
  if (cls.startsWith("rest.maxima")) return <rect class="shadow-head" x={-w * 1.3} y={-sp * 2} width={w * 2.6} height={sp * 3} />;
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

/** Draw a proportion figure from the fixed 2 and 3 outlines. "3/2" stacks the two digits. */
function FigureMark({ figure, sp, dx }: { figure: string; sp: number; dx: number }) {
  const two = FIGURES["2"], three = FIGURES["3"];
  if (figure === "3/2" && two && three) {
    const s = sp * 0.62;
    return (
      <g transform={`translate(${dx * sp},0)`}>
        <path class="shadow-head" transform={`translate(0,${-sp * 0.38}) scale(${s})`} d={three.d} />
        <line class="shadow-ink" x1={-sp * 0.28} y1={0} x2={sp * 0.28} y2={0} />
        <path class="shadow-head" transform={`translate(0,${sp * 0.42}) scale(${s})`} d={two.d} />
      </g>
    );
  }
  const g = figure === "2" ? two : three;
  if (!g) return null;
  return <path class="shadow-head" transform={`translate(${dx * sp},0) scale(${sp})`} d={g.d} />;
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

function TimeGlyph({ cls, sp, glyphs = PARMESAN }: { cls: string; sp: number; glyphs?: GlyphMap }) {
  const cut = cls.includes("slash");
  const dot = cls.endsWith(".dot");
  const reversed = cls.includes("reversed");
  const circle = cls.startsWith("mensur.O");
  const figure = cls.startsWith("proport.") ? (cls === "proport.3_2" ? "3/2" : cls.endsWith("2") ? "2" : "3")
    : cls.endsWith(".3") ? "3" : cls.endsWith("_2") ? "3/2" : cls.endsWith(".2") ? "2" : "";
  const flip = reversed ? -1 : 1;
  const mens = mensurGlyphName(cls);
  const drawn = mens && glyphs[mens];
  return (
    <g>
      {drawn ? <ParmesanPath name={mens!} sp={sp} centerX={true} glyphs={glyphs} />
        : cls.startsWith("mensur.") && (circle
        ? <circle class="shadow-ink" cx="0" cy="0" r={sp * 0.55} />
        : <path class="shadow-ink" d={`M ${flip * sp * 0.35} ${-sp * 0.7} c ${flip * -sp * 0.95} ${sp * 0.15}, ${flip * -sp * 0.95} ${sp * 1.25}, 0 ${sp * 1.4}`} />)}
      {!drawn && cut && <line class="shadow-ink" x1="0" y1={-sp * 0.85} x2="0" y2={sp * 0.85} />}
      {!drawn && dot && <circle class="shadow-head" cx="0" cy="0" r={sp * 0.08} />}
      {figure && <FigureMark figure={figure} sp={sp} dx={cls.startsWith("mensur.") ? 0.85 : 0} />}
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

const CLEF_BBOX = new Map<string, { x: number; y: number; w: number; h: number }>();

/** Glyph bounding box in the path's own units. Cached per glyph name. */
export function glyphBBox(name: string, glyphs: GlyphMap = PARMESAN): { x: number; y: number; w: number; h: number } | null {
  const hit = CLEF_BBOX.get(name);
  if (hit) return hit;
  const g = glyphs[name];
  if (!g) return null;
  let box: { x: number; y: number; w: number; h: number } | null = null;
  if (g.w > 0 && g.h > 0 && Number.isFinite(g.x) && Number.isFinite(g.y)) {
    box = { x: g.x, y: g.y, w: g.w, h: g.h };
  } else {
    box = pathBBox(g.d);
  }
  if (box) CLEF_BBOX.set(name, box);
  return box;
}

function pathBBox(d: string): { x: number; y: number; w: number; h: number } | null {
  const nums = d.match(/-?\d*\.?\d+(?:e[-+]?\d+)?/gi);
  if (!nums || nums.length < 2) return null;
  let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
  for (let i = 0; i + 1 < nums.length; i += 2) {
    const x = Number(nums[i]), y = Number(nums[i + 1]);
    if (!Number.isFinite(x) || !Number.isFinite(y)) continue;
    if (x < minX) minX = x;
    if (y < minY) minY = y;
    if (x > maxX) maxX = x;
    if (y > maxY) maxY = y;
  }
  if (!(maxX > minX) || !(maxY > minY)) return null;
  return { x: minX, y: minY, w: maxX - minX, h: maxY - minY };
}

export type FittedClef = { x: number; y: number; w: number; h: number; scale: number; tx: number; ty: number };

/**
 * Scale and place a clef so its outline sits inside the class box.
 * Height matches the box; width uses the smaller scale if the glyph is wide.
 * The outline is centred sideways on the anchor. Up and down, the glyph's
 * own origin stays on the anchor: that origin is the line the clef names
 * (the G clef's curl, the C clef's middle, the F clef's line). Pinning the
 * top of the outline to the box instead used to slide the G curl off that line.
 */
export function fittedClefBox(cls: string, name: string, sp: number, glyphs: GlyphMap = PARMESAN): FittedClef | null {
  const box = glyphBBox(name, glyphs);
  if (!box || !(sp > 0) || !(box.w > 0) || !(box.h > 0)) return null;
  const e = boxExtents(cls);
  const boxW = (e.left + e.right) * sp;
  const boxH = (e.above + e.below) * sp;
  if (!(boxW > 0) || !(boxH > 0)) return null;
  const scale = Math.min(boxH / box.h, boxW / box.w);
  const w = box.w * scale;
  const h = box.h * scale;
  const x = -w / 2;
  // After this shift the font origin (0, 0) lands on the drawing anchor.
  const tx = x - box.x * scale;
  const ty = 0;
  const y = box.y * scale;
  return { x, y, w, h, scale, tx, ty };
}

function FittedClefGlyph({ cls, name, sp, glyphs }: { cls: string; name: string; sp: number; glyphs: GlyphMap }) {
  const g = glyphs[name];
  const fit = fittedClefBox(cls, name, sp, glyphs);
  if (!g || !fit) return null;
  return <path class="shadow-head" transform={`translate(${fit.tx},${fit.ty}) scale(${fit.scale})`} d={g.d} />;
}

export function SignGlyph({ cls, sp, pos, glyphs = PARMESAN, fitClefToBox = false }: { cls: string; sp: number; pos: number; glyphs?: GlyphMap; fitClefToBox?: boolean }) {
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
  if (cls === "accid.natural") {
    return <path class="shadow-head" transform={`scale(${sp})`} d={NATURAL_PATH} />;
  }
  if (cls === "accid.sharp") {
    return (
      <g>
        <line class="shadow-ink" x1={-sp * 0.18} y1={-sp * 0.7} x2={-sp * 0.18} y2={sp * 0.7} />
        <line class="shadow-ink" x1={sp * 0.18} y1={-sp * 0.7} x2={sp * 0.18} y2={sp * 0.7} />
        <line class="shadow-ink" x1={-sp * 0.42} y1={-sp * 0.12} x2={sp * 0.42} y2={sp * 0.18} />
        <line class="shadow-ink" x1={-sp * 0.42} y1={sp * 0.22} x2={sp * 0.42} y2={-sp * 0.08} />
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
  if (cls === "repeat.sign") {
    // Two thin lines with dots in the 2nd and 3rd spaces on both sides,
    // matching the training glyph.
    return (
      <g>
        <line class="shadow-ink" x1={-sp * 0.12} y1={-sp * 2} x2={-sp * 0.12} y2={sp * 2} />
        <line class="shadow-ink" x1={sp * 0.12} y1={-sp * 2} x2={sp * 0.12} y2={sp * 2} />
        <circle class="shadow-head" cx={-sp * 0.32} cy={-sp} r={sp * 0.12} />
        <circle class="shadow-head" cx={-sp * 0.32} cy={sp} r={sp * 0.12} />
        <circle class="shadow-head" cx={sp * 0.32} cy={-sp} r={sp * 0.12} />
        <circle class="shadow-head" cx={sp * 0.32} cy={sp} r={sp * 0.12} />
      </g>
    );
  }
  if (cls === "clef.C" || (fitClefToBox && cls.startsWith("clef.C"))) {
    const name = cClefGlyph(pos);
    if (fitClefToBox && glyphs[name]) return <FittedClefGlyph cls={cls} name={name} sp={sp} glyphs={glyphs} />;
    return glyphs[name] ? <ParmesanPath name={name} sp={sp} centerX={true} glyphs={glyphs} /> : (
      <g>
        <rect class="shadow-head" x={-sp * 0.28} y={-sp * 0.95} width={sp * 0.5} height={sp * 0.7} />
        <rect class="shadow-head" x={-sp * 0.28} y={sp * 0.25} width={sp * 0.5} height={sp * 0.7} />
      </g>
    );
  }
  if (cls === "clef.F" || (fitClefToBox && cls.startsWith("clef.F"))) {
    if (fitClefToBox && glyphs["clefs.petrucci.f"]) return <FittedClefGlyph cls={cls} name="clefs.petrucci.f" sp={sp} glyphs={glyphs} />;
    return glyphs["clefs.petrucci.f"] ? <ParmesanPath name="clefs.petrucci.f" sp={sp} centerX={true} glyphs={glyphs} /> : (
      <g>
        <path class="shadow-ink" d={`M ${sp * 0.15} ${-sp * 0.7} c ${-sp * 0.9} ${sp * 0.15}, ${-sp * 0.2} ${sp * 1.3}, ${sp * 0.15} ${sp * 0.85}`} />
        <circle class="shadow-head" cx={sp * 0.32} cy={-sp * 0.18} r={sp * 0.08} />
        <circle class="shadow-head" cx={sp * 0.32} cy={sp * 0.18} r={sp * 0.08} />
      </g>
    );
  }
  if (cls === "clef.G" || (fitClefToBox && cls.startsWith("clef.G"))) {
    if (fitClefToBox && glyphs["clefs.petrucci.g"]) return <FittedClefGlyph cls={cls} name="clefs.petrucci.g" sp={sp} glyphs={glyphs} />;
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

export function ShadowMark({ cls, pos, sp, sx, sy, free, ix, iy, stemUp, glyphs = PARMESAN, stemCentered = false, stemWidth, stemReach, fitClefToBox = false }: { cls: string; pos: number; sp: number; sx: number; sy: number; free: boolean; ix: number; iy: number; stemUp?: boolean; glyphs?: GlyphMap; stemCentered?: boolean; stemWidth?: number; stemReach?: number; fitClefToBox?: boolean }) {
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
      {cls.startsWith("rest.") ? <RestGlyph cls={cls} sp={sp} glyphs={glyphs} /> : cls.startsWith("note.") ? <NoteGlyph cls={cls} pos={pos} sp={sp} stemUp={stemUp} glyphs={glyphs} stemCentered={stemCentered} stemWidth={stemWidth} stemReach={stemReach} /> : <SignGlyph cls={cls} sp={sp} pos={pos} glyphs={glyphs} fitClefToBox={fitClefToBox} />}
    </g>
  );
}
