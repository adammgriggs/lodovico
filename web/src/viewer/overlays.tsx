// Overlay layers drawn on top of the page image.
//
// Each layer is a plug-in: the coordinator asks every registered layer to
// draw itself. Week 1 ships the boxes layer and the Add-Symbol hover shadow.
// Week 4 can add a persistent semi-transparent score overlay and an underlay
// layer by registering them here, without rewriting the viewer.
import type { Layout, Region, SymbolReading } from "../api";
import { KIND_COLOURS } from "../project";
import { spell } from "../notenames";
import { showSymbol } from "../review";
import { ledgerPositions } from "../snap";
import { getState } from "../store";
import { HANDLES, largestFirst, type Box, type Carry, type Drag } from "./interaction";
import type { Xf } from "./viewport";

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
  drag: Drag | null;
  carry: Carry | null;
  hover: { x: number; y: number } | null;
  paletteCls: string;
  alt: boolean;
  noteInput: boolean;
  noteCursor: { x: number; top: number; bottom: number } | null;
  newKind: string;
  onStartEdit: (e: PointerEvent, region: Region, handle: string) => void;
};

export type OverlayLayer = {
  id: string;
  draw: (ctx: OverlayContext) => any;
};

function NoteGlyph({ cls, pos, sp }: { cls: string; pos: number; sp: number }) {
  const base = cls.endsWith(".colored") ? cls.slice(0, -8) : cls;
  const stemmed = base === "note.minima" || base === "note.semiminima" || base === "note.fusa" || base === "note.semifusa";
  const diamond = base === "note.semibrevis" || stemmed;
  const hw = sp * (base === "note.maxima" ? 0.95 : base === "note.longa" ? 0.75 : 0.55);
  const hh = sp * (diamond ? 0.4 : 0.42);
  const up = pos <= 4;
  const nFlags = base === "note.fusa" ? 1 : base === "note.semifusa" ? 2 : 0;
  const xStem = up ? hw * 0.82 : -hw * 0.82;
  const yTip = up ? -sp * 2.3 : sp * 2.3;
  const dir = up ? 1 : -1;
  return (
    <g>
      {diamond
        ? <polygon class="shadow-head" points={`0,${-hh} ${hw},0 0,${hh} ${-hw},0`} />
        : <rect class="shadow-head" x={-hw} y={-hh} width={hw * 2} height={hh * 2} />}
      {stemmed && <line class="shadow-ink" x1={xStem} y1={0} x2={xStem} y2={yTip} />}
      {stemmed && Array.from({ length: nFlags }, (_, i) => {
        const y = yTip + dir * i * sp * 0.32;
        return <path key={i} class="shadow-ink" d={`M ${xStem} ${y} c ${sp * 0.2} ${dir * sp * 0.12}, ${sp * 0.7} ${dir * sp * 0.4}, ${sp * 0.22} ${dir * sp * 0.75}`} />;
      })}
    </g>
  );
}

function RestGlyph({ cls, sp }: { cls: string; sp: number }) {
  const w = sp * 0.42;
  if (cls.startsWith("rest.longa.perfecta")) return <rect class="shadow-head" x={-w} y={-sp * 1.5} width={w * 2} height={sp * 3} />;
  if (cls.startsWith("rest.longa")) return <rect class="shadow-head" x={-w} y={-sp} width={w * 2} height={sp * 2} />;
  if (cls.startsWith("rest.brevis")) return <rect class="shadow-head" x={-w} y={-sp * 0.5} width={w * 2} height={sp} />;
  if (cls.startsWith("rest.semibrevis")) return <rect class="shadow-head" x={-w} y={-sp * 0.5} width={w * 2} height={sp * 0.72} />;
  if (cls.startsWith("rest.maxima")) return <rect class="shadow-head" x={-w * 1.3} y={-sp * 0.5} width={w * 2.6} height={sp} />;
  const top = -sp * 0.55, foot = sp * 0.5, left = cls.startsWith("rest.fusa");
  const s = left ? -1 : 1;
  const flagged = cls.startsWith("rest.semiminima") || cls.startsWith("rest.fusa");
  return (
    <g>
      <line class="shadow-ink" x1={0} y1={foot} x2={0} y2={top} />
      {flagged && <path class="shadow-ink" d={`M 0 ${top} c ${s * sp * 0.15} ${sp * 0.2}, ${s * sp * 0.55} ${sp * 0.45}, ${s * sp * 0.1} ${sp * 0.7}`} />}
    </g>
  );
}

function TimeGlyph({ cls, sp }: { cls: string; sp: number }) {
  const cut = cls.includes("slash");
  const dot = cls.endsWith(".dot");
  const reversed = cls.includes("reversed");
  const circle = cls.startsWith("mensur.O");
  const figure = cls.startsWith("proport.") ? (cls === "proport.3_2" ? "3/2" : cls.endsWith("2") ? "2" : "3")
    : cls.endsWith(".3") ? "3" : cls.endsWith("_2") ? "3/2" : cls.endsWith(".2") ? "2" : "";
  const flip = reversed ? -1 : 1;
  return (
    <g>
      {cls.startsWith("mensur.") && (circle
        ? <circle class="shadow-ink" cx="0" cy="0" r={sp * 0.55} />
        : <path class="shadow-ink" d={`M ${flip * sp * 0.35} ${-sp * 0.7} c ${flip * -sp * 0.95} ${sp * 0.15}, ${flip * -sp * 0.95} ${sp * 1.25}, 0 ${sp * 1.4}`} />)}
      {cut && <line class="shadow-ink" x1="0" y1={-sp * 0.85} x2="0" y2={sp * 0.85} />}
      {dot && <circle class="shadow-head" cx="0" cy="0" r={sp * 0.08} />}
      {figure && <text class="shadow-ink" x={cls.startsWith("mensur.") ? sp * 0.7 : 0} y={sp * 0.28} text-anchor="middle" font-size={sp * 0.9}>{figure}</text>}
    </g>
  );
}

function SignGlyph({ cls, sp }: { cls: string; sp: number }) {
  if (cls === "accid.flat") {
    return (
      <g>
        <line class="shadow-ink" x1={-sp * 0.12} y1={-sp * 0.95} x2={-sp * 0.12} y2={sp * 0.55} />
        <path class="shadow-ink" d={`M ${-sp * 0.12} ${sp * 0.05} c ${sp * 0.55} ${-sp * 0.05}, ${sp * 0.55} ${sp * 0.55}, 0 ${sp * 0.45}`} />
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
  if (cls === "dot") return <circle class="shadow-head" cx="0" cy="0" r={sp * 0.16} />;
  if (cls === "custos") {
    return <path class="shadow-ink" d={`M ${-sp * 0.35} ${sp * 0.15} l ${sp * 0.55} ${-sp * 0.35} l ${sp * 0.15} ${sp * 0.45} l ${-sp * 0.35} ${-sp * 0.05} z`} />;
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
    return (
      <g>
        <rect class="shadow-head" x={-sp * 0.28} y={-sp * 0.95} width={sp * 0.5} height={sp * 0.7} />
        <rect class="shadow-head" x={-sp * 0.28} y={sp * 0.25} width={sp * 0.5} height={sp * 0.7} />
      </g>
    );
  }
  if (cls === "clef.F") {
    return (
      <g>
        <path class="shadow-ink" d={`M ${sp * 0.15} ${-sp * 0.7} c ${-sp * 0.9} ${sp * 0.15}, ${-sp * 0.2} ${sp * 1.3}, ${sp * 0.15} ${sp * 0.85}`} />
        <circle class="shadow-head" cx={sp * 0.32} cy={-sp * 0.18} r={sp * 0.08} />
        <circle class="shadow-head" cx={sp * 0.32} cy={sp * 0.18} r={sp * 0.08} />
      </g>
    );
  }
  if (cls === "clef.G") {
    return (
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
  if (cls.startsWith("mensur.") || cls.startsWith("proport.")) return <TimeGlyph cls={cls} sp={sp} />;
  return <circle class="shadow-head" cx="0" cy="0" r={sp * 0.28} />;
}

export function ShadowMark({ cls, pos, sp, sx, sy, free, ix, iy }: { cls: string; pos: number; sp: number; sx: number; sy: number; free: boolean; ix: number; iy: number }) {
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
      {cls.startsWith("rest.") ? <RestGlyph cls={cls} sp={sp} /> : cls.startsWith("note.") ? <NoteGlyph cls={cls} pos={pos} sp={sp} /> : <SignGlyph cls={cls} sp={sp} />}
    </g>
  );
}

function symbolNote(r: Region, rd?: SymbolReading): string {
  if (r.kind !== "symbol") return "";
  let t = "";
  if ((r.cls || "").startsWith("note.") && rd?.pname) {
    t += ` ${spell(rd.pname, rd.oct, rd.accid_ges, getState().noteLanguage)}${rd.how === "user" ? "*" : ""}`;
  } else if (rd?.pitch && (r.cls || "").startsWith("note.")) t += ` ${rd.pitch}${rd.how === "user" ? "*" : ""}`;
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

/** Empty slots for Week 4. Register a real layer with the same shape when that work begins. */
export const scoreOverlayLayer: OverlayLayer = { id: "score-overlay", draw: () => null };
export const underlayLayer: OverlayLayer = { id: "underlay", draw: () => null };

const registry: OverlayLayer[] = [underlayLayer, boxesLayer, hoverShadowLayer, scoreOverlayLayer];

export function overlayLayers(): OverlayLayer[] {
  return registry.slice();
}

export function registerOverlayLayer(layer: OverlayLayer, beforeId?: string) {
  const i = beforeId ? registry.findIndex((l) => l.id === beforeId) : -1;
  if (i >= 0) registry.splice(i, 0, layer);
  else registry.push(layer);
}
