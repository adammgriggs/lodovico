// The bottom staff pane: one line of the current piece, every confirmed symbol.
//
// The pane sits under the facsimile. The dock tab already names it Fair copy,
// so the pane itself shows a heading only when the piece has a name.
// It draws with the glyph set chosen in glyphs/set.ts, which defaults to the
// same Parmesan marks as the score overlay. The line shows the whole piece,
// including confirmed symbols after the one now selected. The selected symbol
// stays in the middle of the pane. A click on a mark selects that symbol and
// pans the facsimile so the same symbol sits in the middle of the page view.
// Moving along the staff is by click, by the scrollbar, by that follow, or
// by click-and-drag panning. A plain click without movement still selects.
//
// A small menu in the top-right corner lets the reader enlarge Fair copy and
// stretch or tighten the gaps between symbols. Those two choices are kept
// with the other screen settings.
import { useEffect, useLayoutEffect, useRef, useState } from "preact/hooks";
import { api, type Layout, type PageReading } from "./api";
import { glyphOutlines, glyphSetName } from "./glyphs/set";
import { loadLayout } from "./project";
import { getSettings, updateSettings } from "./settings";
import { getState, setState, useStore } from "./store";
import {
  collectStaffLine,
  fictaAccidentalTransform,
  FOLLOW_SECONDS,
  STAFF_PANE_SP,
  STAFF_PANE_TITLE,
  staffFollowScroll,
  staffIndexOf,
  staffPaneSvgHeight,
  staffPaneTopRoom,
  staffPaneY,
  type StaffMemory,
} from "./staff";
import { ShadowMark } from "./glyphs/draw";

let lastStaff: StaffMemory = null;

function handleOf(): string | null {
  return getState().project?.handle || null;
}

async function loadReading(pageId: string): Promise<PageReading | null> {
  const h = handleOf();
  if (!h) return null;
  try {
    return await api<PageReading>("GET", `/api/p/${h}/pages/${pageId}/reading`);
  } catch {
    return null;
  }
}

/** Keep a Fair copy scale between 1 and 2. A missing value stays at 1. */
function clampFairCopyScale(value: unknown): number {
  const n = typeof value === "number" ? value : Number(value);
  if (!Number.isFinite(n)) return 1;
  return Math.min(2, Math.max(1, n));
}

/** Keep Fair copy spacing between 0.8 and 2. A missing value stays at 1. */
function clampFairCopySpacing(value: unknown): number {
  const n = typeof value === "number" ? value : Number(value);
  if (!Number.isFinite(n)) return 1;
  return Math.min(2, Math.max(0.8, n));
}

function savedFairCopyScale(): number {
  const v = getSettings().fairCopyScale;
  return typeof v === "number" ? clampFairCopyScale(v) : 1;
}

function savedFairCopySpacing(): number {
  const v = getSettings().fairCopySpacing;
  return typeof v === "number" ? clampFairCopySpacing(v) : 1;
}

export function StaffPanel() {
  const project = useStore((s) => s.project);
  const pageId = useStore((s) => s.pageId);
  const regionId = useStore((s) => s.regionId);
  const reading = useStore((s) => s.reading);
  const layoutVersion = useStore((s) => s.layoutVersion);
  const [layouts, setLayouts] = useState<Record<string, Layout | null>>({});
  const [readings, setReadings] = useState<Record<string, PageReading | null>>({});
  const [scale, setScale] = useState(savedFairCopyScale);
  const [spacing, setSpacing] = useState(savedFairCopySpacing);
  const [scaleText, setScaleText] = useState(() => String(savedFairCopyScale()));
  const [spacingText, setSpacingText] = useState(() => String(savedFairCopySpacing()));
  const [menuOpen, setMenuOpen] = useState(false);
  const scroller = useRef<HTMLDivElement>(null);
  const followAnim = useRef<number>(0);
  const menuWrap = useRef<HTMLDivElement>(null);
  const pan = useRef<{ x: number; scroll: number; moved: boolean } | null>(null);
  const skipClick = useRef(false);

  const pages = project?.pages || [];
  const regions = project?.regions || [];
  const pieces = project?.pieces;

  useEffect(() => {
    if (!project || !pageId) return;
    const selected = regionId ? regions.find((r) => r.id === regionId) : undefined;
    const ids = new Set<string>([pageId]);
    if (selected) ids.add(selected.page_id);
    const piece = (pieces || []).find((p) => p.pages.includes(pageId) || (selected && p.pages.includes(selected.page_id)));
    if (piece) for (const id of piece.pages) ids.add(id);
    let cancelled = false;
    (async () => {
      const nextLayouts: Record<string, Layout | null> = {};
      const nextReadings: Record<string, PageReading | null> = {};
      for (const id of ids) {
        const pg = pages.find((p) => p.id === id);
        if (!pg) continue;
        nextLayouts[id] = await loadLayout(pg).catch(() => null);
        nextReadings[id] = id === pageId && reading?.page === id ? reading : await loadReading(id);
      }
      if (!cancelled) {
        setLayouts((prev) => ({ ...prev, ...nextLayouts }));
        setReadings((prev) => ({ ...prev, ...nextReadings }));
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [project?.handle, pageId, regionId, layoutVersion, reading, pages.length, regions.length]);

  useEffect(() => {
    if (!regionId || !project) return;
    const r = project.regions.find((x) => x.id === regionId);
    if (!r || r.kind !== "symbol") return;
    const rd = (r.page_id === pageId ? reading : readings[r.page_id])?.symbols[r.id];
    const idx = staffIndexOf(r, layouts[r.page_id], rd);
    if (idx != null) lastStaff = { pageId: r.page_id, staff: idx };
  }, [regionId, project, pageId, reading, layouts, readings]);

  useEffect(() => {
    if (!menuOpen) return;
    const onPointer = (e: PointerEvent) => {
      const root = menuWrap.current;
      if (root && e.target instanceof Node && root.contains(e.target)) return;
      setMenuOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setMenuOpen(false);
    };
    document.addEventListener("pointerdown", onPointer);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", onPointer);
      document.removeEventListener("keydown", onKey);
    };
  }, [menuOpen]);

  // When Scale or Horizontal spacing changes, keep the music that sits in the
  // middle of the visible Fair copy view in the middle. Record that content
  // place in unscaled units before the drawing changes, then scroll back to it.
  const pendingCentre = useRef<number | null>(null);
  const rememberCentre = () => {
    const el = scroller.current;
    if (!el || !(scale > 0)) return;
    pendingCentre.current = (el.scrollLeft + el.clientWidth / 2) / scale;
  };

  const applyScale = (next: number) => {
    const v = clampFairCopyScale(next);
    rememberCentre();
    setScale(v);
    setScaleText(String(v));
    updateSettings((s) => {
      s.fairCopyScale = v;
    });
  };

  const applySpacing = (next: number) => {
    const v = clampFairCopySpacing(next);
    rememberCentre();
    setSpacing(v);
    setSpacingText(String(v));
    updateSettings((s) => {
      s.fairCopySpacing = v;
    });
  };

  useLayoutEffect(() => {
    const el = scroller.current;
    const contentX = pendingCentre.current;
    if (!el || contentX == null) return;
    pendingCentre.current = null;
    const apply = () => {
      el.scrollLeft = Math.max(0, contentX * scale - el.clientWidth / 2);
    };
    apply();
    const id = requestAnimationFrame(apply);
    return () => cancelAnimationFrame(id);
  }, [scale, spacing]);

  const mergedReadings: Record<string, PageReading | null> = { ...readings };
  if (pageId && reading?.page === pageId) mergedReadings[pageId] = reading;

  const line = collectStaffLine({
    pieces,
    pageIds: pages.map((p) => p.id),
    pageId,
    regionId,
    lastStaff,
    regions,
    layouts,
    readings: mergedReadings,
    spacing,
  });

  const currentMark = line.marks.find((m) => m.id === line.currentId);
  const currentX = currentMark ? currentMark.x : null;
  useEffect(() => {
    const el = scroller.current;
    if (!el || currentX == null) return;
    // Clearing the selection must not move Fair copy. Only a new selection
    // may recentre the line.
    if (!regionId) return;
    // The drawing is magnified as a whole, so the follow has to use the
    // on-screen place of the symbol, not the unscaled staff coordinate.
    const next = staffFollowScroll(el.scrollLeft, el.clientWidth, currentX * scale);
    if (next == null) return;
    const start = el.scrollLeft;
    const target = Math.max(0, next);
    const t0 = performance.now();
    const dur = FOLLOW_SECONDS * 1000;
    cancelAnimationFrame(followAnim.current);
    const step = (now: number) => {
      const t = Math.min(1, (now - t0) / dur);
      el.scrollLeft = start + (target - start) * t;
      if (t < 1) followAnim.current = requestAnimationFrame(step);
    };
    followAnim.current = requestAnimationFrame(step);
    return () => cancelAnimationFrame(followAnim.current);
  }, [line.currentId, currentX, regionId, scale]);

  const topRoom = staffPaneTopRoom(line.marks);
  const svgH = staffPaneSvgHeight(topRoom);
  const svgW = Math.max(line.width, 160);
  const glyphs = glyphOutlines();

  return (
    <div class="staff-pane" data-testid="staff-pane">
      <div class="staff-pane-menu" ref={menuWrap}>
        <button
          type="button"
          class="staff-pane-menu-btn"
          data-testid="fair-copy-menu"
          aria-label="Fair copy display options"
          aria-expanded={menuOpen ? "true" : "false"}
          onClick={() => setMenuOpen((open) => !open)}
        >
          …
        </button>
        {menuOpen ? (
          <div class="staff-pane-menu-pop" role="dialog" aria-label="Fair copy display options">
            <div class="staff-pane-menu-row">
              <span>Scale</span>
              <input
                type="range"
                min="1"
                max="2"
                step="0.05"
                value={scale}
                data-testid="fair-copy-scale-slider"
                onInput={(e) => applyScale(Number((e.target as HTMLInputElement).value))}
              />
              <input
                type="text"
                inputMode="decimal"
                value={scaleText}
                data-testid="fair-copy-scale-input"
                onInput={(e) => setScaleText((e.target as HTMLInputElement).value)}
                onBlur={() => applyScale(Number(scaleText))}
                onKeyDown={(e) => {
                  if (e.key === "Enter") applyScale(Number(scaleText));
                }}
              />
            </div>
            <div class="staff-pane-menu-row">
              <span>Horizontal spacing</span>
              <input
                type="range"
                min="0.8"
                max="2"
                step="0.05"
                value={spacing}
                data-testid="fair-copy-spacing-slider"
                onInput={(e) => applySpacing(Number((e.target as HTMLInputElement).value))}
              />
              <input
                type="text"
                inputMode="decimal"
                value={spacingText}
                data-testid="fair-copy-spacing-input"
                onInput={(e) => setSpacingText((e.target as HTMLInputElement).value)}
                onBlur={() => applySpacing(Number(spacingText))}
                onKeyDown={(e) => {
                  if (e.key === "Enter") applySpacing(Number(spacingText));
                }}
              />
            </div>
          </div>
        ) : null}
      </div>
      {line.pieceName ? (
        <div class="staff-pane-head">
          <span class="staff-pane-piece">{line.pieceName}</span>
        </div>
      ) : null}
      <div
        class="staff-pane-scroll"
        ref={scroller}
        data-testid="staff-pane-scroll"
        onPointerDown={(e) => {
          if (e.button !== 0) return;
          const el = scroller.current;
          if (!el) return;
          pan.current = { x: e.clientX, scroll: el.scrollLeft, moved: false };
        }}
        onPointerMove={(e) => {
          const drag = pan.current;
          const el = scroller.current;
          if (!drag || !el) return;
          const dx = e.clientX - drag.x;
          if (!drag.moved && Math.abs(dx) < 4) return;
          drag.moved = true;
          skipClick.current = true;
          el.scrollLeft = drag.scroll - dx;
        }}
        onPointerUp={() => {
          pan.current = null;
        }}
        onPointerCancel={() => {
          pan.current = null;
        }}
      >
        <div class="staff-pane-pad">
        <svg class="staff-pane-svg" width={svgW * scale} height={svgH * scale} viewBox={`0 0 ${svgW} ${svgH}`} role="img" aria-label={STAFF_PANE_TITLE} data-glyph-set={glyphSetName()}>
          {[0, 2, 4, 6, 8].map((pos) => (
            <line key={pos} class="staff-pane-line" x1={8} x2={svgW - 8} y1={staffPaneY(pos, svgH)} y2={staffPaneY(pos, svgH)} />
          ))}
          {line.marks.map((m, mi) => {
            const y = staffPaneY(m.pos, svgH);
            const topY = staffPaneY(8, svgH);
            const botY = staffPaneY(0, svgH);
            return (
              <g
                key={m.id}
                class={`staff-pane-mark${m.current ? " current" : ""}${m.carried ? " carried" : ""}${m.preview ? " preview" : ""}`}
                data-region={m.carried ? undefined : m.id}
                data-pos={String(m.pos)}
                data-cls={m.cls}
                data-editorial={m.editorialAbove || undefined}
                data-stem-up={m.stemUp == null ? undefined : m.stemUp ? "1" : "0"}
                onClick={m.carried ? undefined : () => {
                  if (skipClick.current) {
                    skipClick.current = false;
                    return;
                  }
                  // Select the symbol, switch page if needed, and ask the
                  // facsimile to centre on it once that page is open.
                  setState({ regionId: m.id, pageId: m.pageId, follow: "click" });
                }}
              >
                {m.cls === "barLine" || m.cls === "barLine.double" || m.cls === "repeat.sign" ? (
                  m.cls === "repeat.sign" ? (
                    <>
                      <line class="staff-pane-bar" data-testid="fair-copy-bar" x1={m.x - 0.12 * STAFF_PANE_SP} x2={m.x - 0.12 * STAFF_PANE_SP} y1={topY} y2={botY} />
                      <line class="staff-pane-bar" x1={m.x + 0.12 * STAFF_PANE_SP} x2={m.x + 0.12 * STAFF_PANE_SP} y1={topY} y2={botY} />
                      <circle class="staff-pane-bar" cx={m.x - 0.32 * STAFF_PANE_SP} cy={(topY + botY) / 2 - STAFF_PANE_SP} r={0.12 * STAFF_PANE_SP} />
                      <circle class="staff-pane-bar" cx={m.x - 0.32 * STAFF_PANE_SP} cy={(topY + botY) / 2 + STAFF_PANE_SP} r={0.12 * STAFF_PANE_SP} />
                      <circle class="staff-pane-bar" cx={m.x + 0.32 * STAFF_PANE_SP} cy={(topY + botY) / 2 - STAFF_PANE_SP} r={0.12 * STAFF_PANE_SP} />
                      <circle class="staff-pane-bar" cx={m.x + 0.32 * STAFF_PANE_SP} cy={(topY + botY) / 2 + STAFF_PANE_SP} r={0.12 * STAFF_PANE_SP} />
                    </>
                  ) : m.cls === "barLine.double" ? (
                    <>
                      <line class="staff-pane-bar" data-testid="fair-copy-bar" x1={m.x - 0.15 * STAFF_PANE_SP} x2={m.x - 0.15 * STAFF_PANE_SP} y1={topY} y2={botY} />
                      <line class="staff-pane-bar" x1={m.x + 0.15 * STAFF_PANE_SP} x2={m.x + 0.15 * STAFF_PANE_SP} y1={topY} y2={botY} />
                    </>
                  ) : (
                    <line class="staff-pane-bar" data-testid="fair-copy-bar" x1={m.x} x2={m.x} y1={topY} y2={botY} />
                  )
                ) : (
                  <ShadowMark cls={m.cls} pos={m.pos} sp={STAFF_PANE_SP} sx={m.x} sy={y} free={false} ix={m.x} iy={y} glyphs={glyphs} stemUp={m.stemUp} stemCentered={true} />
                )}
                {m.ligature && m.ligStart ? (
                  <path
                    class="staff-pane-ligature"
                    data-testid="fair-copy-ligature"
                    d={ligatureBracketPath(m, line.marks, mi, svgH)}
                  />
                ) : null}
                {m.editorialAbove && (
                  // The ficta sign stays centred above its note. Its bottom
                  // edge sits a fixed small gap above whatever is highest
                  // beneath it: the top staff line, the note head, or an
                  // upward stem.
                  <g class="staff-pane-editorial" data-testid="editorial-accidental" transform={fictaAccidentalTransform(STAFF_PANE_SP, m)}>
                    <ShadowMark
                      cls={m.editorialAbove === "f" ? "accid.flat" : m.editorialAbove === "n" ? "accid.natural" : "accid.sharp"}
                      pos={m.pos}
                      sp={STAFF_PANE_SP * 0.85}
                      sx={m.x}
                      sy={y}
                      free={true}
                      ix={m.x}
                      iy={y}
                      glyphs={glyphs}
                    />
                  </g>
                )}
              </g>
            );
          })}
        </svg>
        </div>
      </div>
    </div>
  );
}

/** A modern-edition ligature bracket above a run of notes: ⌐...¬ */
function ligatureBracketPath(start: { x: number; ligature?: string | null }, marks: { x: number; ligature?: string | null }[], index: number, svgH: number): string {
  let endX = start.x;
  for (let i = index; i < marks.length; i++) {
    if (marks[i].ligature !== start.ligature) break;
    endX = marks[i].x;
  }
  const y = staffPaneY(8, svgH) - STAFF_PANE_SP * 1.1;
  const hook = STAFF_PANE_SP * 0.5;
  const x0 = start.x - STAFF_PANE_SP * 0.4;
  const x1 = endX + STAFF_PANE_SP * 0.4;
  return `M ${x0} ${y + hook} L ${x0} ${y} L ${x1} ${y} L ${x1} ${y + hook}`;
}
