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
// fermata, signum, ligatures, bar lines, and proportion figures). The natural
// is an engraved outline from a period print; the figures use numeral
// outlines drawn from Josefin Sans. The other missing signs keep simple shapes.
import type { Layout, Region, SymbolReading, UnderlaySyllable } from "../api";
import { KIND_COLOURS } from "../project";
import { spell, spellLetter } from "../notenames";
import { showSymbol } from "../review";
import { staffAt, yForPos } from "../snap";
import { getState } from "../store";
import { HANDLES, largestFirst, type Box, type Carry, type Drag, type UnderlayLink } from "./interaction";
import type { Xf } from "./viewport";
import { OVERLAY_STEM_REACH_SP, OVERLAY_STEM_WIDTH_SP, ShadowMark, printedStemUp } from "../glyphs/draw";

export {
  FAIR_COPY_STEM,
  OVERLAY_STEM_REACH_SP,
  OVERLAY_STEM_WIDTH_SP,
  STEM_HEAD_TUCK_SP,
  ShadowMark,
  noteStemOriginY,
  noteStemTipY,
  noteStemX,
  printedStemUp,
} from "../glyphs/draw";

export type OverlayContext = {
  xf: Xf;
  page: { width: number; height: number };
  regions: Region[];
  regionId: string | null;
  regionIds?: string[];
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

type DrawnShape = { r: Region; box: Box; rot: number };

// Sorted boxes and label offsets stay the same while the page is only panned
// or the pointer moves. They are rebuilt when the boxes, zoom or captions change.
let shapeCache: {
  regions: Region[];
  drag: Drag | null;
  carry: Carry | null;
  regionId: string | null;
  regionIds: string[] | undefined;
  reviewShow: string;
  reviewClass: string;
  shapes: DrawnShape[];
} | null = null;

let labelCache: {
  shapes: DrawnShape[];
  scale: number;
  reading: OverlayContext["reading"];
  language: string;
  off: Map<string, number>;
} | null = null;

function visibleShapes(ctx: OverlayContext): DrawnShape[] {
  if (
    shapeCache
    && shapeCache.regions === ctx.regions
    && shapeCache.drag === ctx.drag
    && shapeCache.carry === ctx.carry
    && shapeCache.regionId === ctx.regionId
    && shapeCache.regionIds === ctx.regionIds
    && shapeCache.reviewShow === ctx.reviewShow
    && shapeCache.reviewClass === ctx.reviewClass
  ) {
    return shapeCache.shapes;
  }
  const shapes = ctx.regions.map((r) => {
    const live = liveBox(r, ctx.drag, ctx.carry);
    return { r, box: live.box, rot: live.rot };
  }).filter(({ r }) => r.id === ctx.regionId || (ctx.regionIds || []).includes(r.id) || showSymbol(r, ctx.reviewShow as any, ctx.reviewClass))
    .sort(largestFirst);
  shapeCache = {
    regions: ctx.regions, drag: ctx.drag, carry: ctx.carry, regionId: ctx.regionId,
    regionIds: ctx.regionIds, reviewShow: ctx.reviewShow, reviewClass: ctx.reviewClass, shapes,
  };
  return shapes;
}

function captionOf(r: Region, rot: number, ctx: OverlayContext): string {
  const note = symbolNote(r, ctx.reading?.page === r.page_id ? ctx.reading.symbols[r.id] : undefined);
  const suggested = r.status === "suggested";
  return `${r.label || (r.kind === "symbol" && r.cls ? r.cls.replace(/^note\./, "") : r.kind)}${note}${rot ? ` ↻${Math.round(rot)}°` : ""}${suggested ? ` ? ${Math.round((r.confidence ?? 0) * 100)}%` : ""}`;
}

/** Label offsets from each box top, in screen pixels. Pan does not change them. */
function labelOffsets(shapes: DrawnShape[], ctx: OverlayContext): Map<string, number> {
  const language = getState().noteLanguage;
  if (labelCache && labelCache.shapes === shapes && labelCache.scale === ctx.xf.s && labelCache.reading === ctx.reading && labelCache.language === language) {
    return labelCache.off;
  }
  const placed: { x: number; y: number; w: number; h: number }[] = [];
  const off = new Map<string, number>();
  const s = ctx.xf.s;
  for (const { r, box, rot } of shapes) {
    const caption = captionOf(r, rot, ctx);
    // Place labels as if the page origin were at 0,0. Only zoom changes the gaps.
    const x = box.x * s, y = box.y * s;
    const top = labelTop(x, y, caption, placed);
    off.set(r.id, top - y);
  }
  labelCache = { shapes, scale: s, reading: ctx.reading, language, off };
  return off;
}

/** Boxes, labels, resize handles. Handles stay visible in Add Symbol mode. */
export const boxesLayer: OverlayLayer = {
  id: "boxes",
  draw(ctx) {
    if (!ctx.showOverlay) return null;
    const { xf } = ctx;
    const S = (b: Box) => ({ x: xf.ox + b.x * xf.s, y: xf.oy + b.y * xf.s, w: b.w * xf.s, h: b.h * xf.s });
    const shapes = visibleShapes(ctx);
    const labels = labelOffsets(shapes, ctx);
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
        {shapes.map(({ r, box, rot }) => {
          const s = S(box);
          const colour = KIND_COLOURS[r.kind] || "#333";
          const selected = r.id === ctx.regionId || (ctx.regionIds || []).includes(r.id);
          const suggested = r.status === "suggested";
          const cx = s.x + s.w / 2, cy = s.y + s.h / 2;
          const rad = (rot * Math.PI) / 180;
          const R = Math.max(16, Math.min(s.w, s.h) / 2 - 8);
          const tx = cx + Math.cos(rad) * R, ty = cy + Math.sin(rad) * R;
          const caption = captionOf(r, rot, ctx);
          const labelY = s.y + (labels.get(r.id) ?? -8);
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
function livePlacePos(r: Region, ctx: OverlayContext): number | null | undefined {
  if (ctx.carry && ctx.carry.region.id === r.id && ctx.carry.placePos !== undefined) return ctx.carry.placePos;
  if (ctx.drag && (ctx.drag.mode === "move" || ctx.drag.mode === "resize") && ctx.drag.region.id === r.id && ctx.drag.placePos !== undefined) return ctx.drag.placePos;
  return r.pos;
}

function symbolSpot(r: Region, ctx: OverlayContext): { x: number; y: number; pos: number; sp: number; free: boolean } {
  const live = liveBox(r, ctx.drag, ctx.carry);
  const cx = live.box.x + live.box.w / 2, cy = live.box.y + live.box.h / 2;
  const rd = ctx.reading?.page === r.page_id ? ctx.reading.symbols[r.id] : undefined;
  const st = staffAt(ctx.layout, cx, cy);
  const stored = livePlacePos(r, ctx);
  const pos = (stored ?? rd?.pos ?? st?.pos ?? 4);
  if (st) {
    return { x: cx, y: yForPos(st, pos), pos, sp: st.space, free: false };
  }
  return { x: cx, y: cy, pos, sp: Math.max(6, Math.min(live.box.w, live.box.h)), free: true };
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
              {/* The score overlay uses the same stem drawing as Fair copy:
                  the stem sits on the middle of the head and starts at the
                  corner it points from. The printed stem still chooses the
                  direction. The overlay stem is a little shorter than Fair
                  copy, so it sits closer to the printed notes. */}
              <ShadowMark cls={r.cls || "other"} pos={spot.pos} sp={sp} sx={sx} sy={sy} free={spot.free} ix={spot.x} iy={spot.y} stemUp={stemGoesUp(r, ctx)} stemCentered={true} stemWidth={Math.max(1.2, sp * OVERLAY_STEM_WIDTH_SP)} stemReach={OVERLAY_STEM_REACH_SP} fitClefToBox={true} />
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
