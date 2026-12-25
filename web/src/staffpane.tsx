// The bottom staff pane: one line of the current piece, every confirmed symbol.
//
// The pane sits under the facsimile. The dock tab already names it Fair copy,
// so the pane itself shows a heading only when the piece has a name.
// It draws with the glyph set chosen in glyphs/set.ts, which defaults to the
// same Parmesan marks as the score overlay. The line shows the whole piece,
// including confirmed symbols after the one now selected. The selected symbol
// stays in the middle of the pane. A click on a mark selects that symbol and
// pans the facsimile so the same symbol sits in the middle of the page view.
// Moving along the staff is by click, by the scrollbar, or by that follow.
// Dragging is never required.
import { useEffect, useRef, useState } from "preact/hooks";
import { api, type Layout, type PageReading } from "./api";
import { glyphOutlines, glyphSetName } from "./glyphs/set";
import { loadLayout } from "./project";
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
  staffPaneY,
  type StaffMemory,
} from "./staff";
import { ShadowMark } from "./viewer/overlays";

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

export function StaffPanel() {
  const project = useStore((s) => s.project);
  const pageId = useStore((s) => s.pageId);
  const regionId = useStore((s) => s.regionId);
  const reading = useStore((s) => s.reading);
  const layoutVersion = useStore((s) => s.layoutVersion);
  const [layouts, setLayouts] = useState<Record<string, Layout | null>>({});
  const [readings, setReadings] = useState<Record<string, PageReading | null>>({});
  const scroller = useRef<HTMLDivElement>(null);
  const followAnim = useRef<number>(0);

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
  });

  const currentMark = line.marks.find((m) => m.id === line.currentId);
  const currentX = currentMark ? currentMark.x : null;
  useEffect(() => {
    const el = scroller.current;
    if (!el || currentX == null) return;
    const next = staffFollowScroll(el.scrollLeft, el.clientWidth, currentX);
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
  }, [line.currentId, currentX, regionId]);

  const svgH = staffPaneSvgHeight();
  const svgW = Math.max(line.width, 160);
  const glyphs = glyphOutlines();

  return (
    <div class="staff-pane" data-testid="staff-pane">
      {line.pieceName ? (
        <div class="staff-pane-head">
          <span class="staff-pane-piece">{line.pieceName}</span>
        </div>
      ) : null}
      <div class="staff-pane-scroll" ref={scroller} data-testid="staff-pane-scroll">
        <div class="staff-pane-pad">
        <svg class="staff-pane-svg" width={svgW} height={svgH} viewBox={`0 0 ${svgW} ${svgH}`} role="img" aria-label={STAFF_PANE_TITLE} data-glyph-set={glyphSetName()}>
          {[0, 2, 4, 6, 8].map((pos) => (
            <line key={pos} class="staff-pane-line" x1={8} x2={svgW - 8} y1={staffPaneY(pos, svgH)} y2={staffPaneY(pos, svgH)} />
          ))}
          {line.marks.map((m) => {
            const y = staffPaneY(m.pos, svgH);
            return (
              <g
                key={m.id}
                class={`staff-pane-mark${m.current ? " current" : ""}${m.carried ? " carried" : ""}`}
                data-region={m.carried ? undefined : m.id}
                data-pos={String(m.pos)}
                data-cls={m.cls}
                data-editorial={m.editorialAbove || undefined}
                data-stem-up={m.stemUp == null ? undefined : m.stemUp ? "1" : "0"}
                onClick={m.carried ? undefined : () => {
                  // Select the symbol, switch page if needed, and ask the
                  // facsimile to centre on it once that page is open.
                  setState({ regionId: m.id, pageId: m.pageId, centerOnSymbol: true });
                }}
              >
                <ShadowMark cls={m.cls} pos={m.pos} sp={STAFF_PANE_SP} sx={m.x} sy={y} free={false} ix={m.x} iy={y} glyphs={glyphs} stemUp={m.stemUp} stemCentered={true} />
                {m.editorialAbove && (
                  // The ficta sign stays centred above its note, a little
                  // higher than a tight lift so it clears an upward stem,
                  // and still lower than the old place high above the staff.
                  <g class="staff-pane-editorial" data-testid="editorial-accidental" transform={fictaAccidentalTransform(STAFF_PANE_SP)}>
                    <ShadowMark
                      cls={m.editorialAbove === "f" ? "accid.flat" : m.editorialAbove === "s" ? "accid.sharp" : m.editorialAbove === "n" ? "accid.natural" : m.editorialAbove === "ss" || m.editorialAbove === "x" ? "accid.dblsharp" : "accid.dblflat"}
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
