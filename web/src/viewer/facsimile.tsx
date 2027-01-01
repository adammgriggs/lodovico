// The facsimile pane coordinator: deep-zoom page image with pluggable overlay
// layers. Viewport maths live in viewport.ts, pointer editing in interaction.ts,
// and drawing in overlays.tsx.
//
// Right-click is handled here as well. While a box is being carried, or a
// lyric syllable is being reattached, a right-click only cancels that
// gesture. Otherwise Lodovico opens its own menu (see contextmenu.tsx)
// instead of the browser's.
import OpenSeadragon from "openseadragon";
import { useEffect, useMemo, useRef, useState } from "preact/hooks";
import { api, type Layout, type Page, type Region, type SymbolReading, type UnderlaySyllable } from "../api";
import { onAction } from "../keymap";
import { spell } from "../notenames";
import { nextSymbol, readingOrder, showSymbol } from "../review";
import { acceptRegion, addSymbol, changeRegion, correctSymbol, createRegion, deleteRegion, detectLayout, detectSymbols, KIND_COLOURS, KINDS, loadLayout, loadReading, loadVocabulary, pageRegions, refresh, rejectRegion, stepPage, stepPitch, stepSymbolValue, toggleDot, toggleHeeded, turnPage, vocabulary } from "../project";
import { cycleEnharmonic, cycleMensuration, durationLabel, enterLetter, enterMensuration, enterRest, leaveNoteInput, octaveSelected, setDuration, setNoteLayout, stepSelected, toggleAccidental, toggleColourKey, toggleDotKey, toggleNoteInput, cursorSpot } from "../noteinput";
import { boxAround, boxExtents, hasPosition, isStemmedNote, PALETTE } from "../palette";
import { fitBlob, fitNotehead, lineYAt, noteFitWindow, stableNotehead, stemFromInk, type InkImage, type StableHead } from "../inkfit";
import { cropStoreInk, openInkStore, prefetchInk, type InkStore } from "../pageink";
import { pickPalette } from "../paletteui";
import { moveNoteBox, moveRestBox, placeAt, staffAt, staffBandY, storesPlace, validRestPositions, yForPos } from "../snap";
import { drawnRestPos } from "../project";
import { Workspaces } from "../workspace";
import { PageControl } from "../pagedialog";
import { getState, setState, showError, toast, useStore } from "../store";
import { redo, undo } from "../undo";
import { applyResize, clampBox, cycleStack, HANDLES, machineRead, MIN_SIZE, norm, nudgeBox, NUDGE, NUDGE_FAR, stackAtPoint, type Box, type Carry, type Drag, type UnderlayLink } from "./interaction";
import { boxesLayer, overlayLayers, ShadowMark } from "./overlays";
import { updateSettings } from "../settings";
import { centreOnPoint, clampZoom, clientPoint, FOLLOW_SECONDS, jumpFromInset, osdOptions, panByWheel, pointInElement, recenterHorizontal, staffVerticalTarget, wheelPixels, zoomAtPixel, type Xf } from "./viewport";

import { ContextMenu, emptyMenuEntries, symbolMenuEntries, type ContextMenuState } from "./contextmenu";
import { registerFacsimileKeys } from "./facsimileKeys";
import { ProgressButton } from "../progress";

function pageLabel(project: { holdings?: { id: string; name: string }[]; books?: { id: string; name: string; holding_id: string }[]; pieces?: { name: string; pages: string[] }[]; working?: string[] } | null, page: Page | null): string {
  if (!page) return "";
  const book = project?.books?.find((b) => b.id === page.book_id);
  const source = project?.holdings?.find((s) => s.id === book?.holding_id);
  const working = project?.working || [];
  const at = working.indexOf(page.id);
  const pieces = (project?.pieces || []).filter((pc) => pc.pages.includes(page.id)).map((pc) => pc.name);
  const place = [source?.name, book?.name, page.label].filter(Boolean).join(" · ");
  const set = at >= 0 ? `working set ${at + 1} of ${working.length}` : "not in the working set";
  return `${place} · ${page.width}×${page.height} · ${set}${pieces.length ? ` · ${pieces.join(", ")}` : ""}`;
}

/** A second click this close to the last one, in screen pixels, picks the next box underneath. */
const CYCLE_PX = 8;

export { Palette } from "../paletteui";
export { staffAt };


export function FacsimilePanel() {
  const host = useRef<HTMLDivElement>(null);
  const wrapRef = useRef<HTMLDivElement>(null);
  const viewerRef = useRef<any>(null);
  const [xf, setXf] = useState<Xf | null>(null);
  const [status, setStatus] = useState<{ text: string; job?: string; error?: boolean } | null>(null);
  const [drag, setDrag] = useState<Drag | null>(null);
  const [carry, setCarry] = useState<Carry | null>(null);
  const [hover, setHover] = useState<{ x: number; y: number } | null>(null);
  const [menu, setMenu] = useState<ContextMenuState | null>(null);
  const menuRef = useRef<ContextMenuState | null>(null);
  menuRef.current = menu;
  const dragRef = useRef<Drag | null>(null);
  dragRef.current = drag;
  const carryRef = useRef<Carry | null>(null);
  carryRef.current = carry;
  const hoverRaw = useRef<{ x: number; y: number } | null>(null);
  const project = useStore((s) => s.project);
  const pageId = useStore((s) => s.pageId);
  const regionId = useStore((s) => s.regionId);
  const regionIds = useStore((s) => s.regionIds);
  const tool = useStore((s) => s.tool);
  const jobs = useStore((s) => s.jobs);
  const newKind = useStore((s) => s.newKind);
  const undoLabel = useStore((s) => s.undoLabel);
  const redoLabel = useStore((s) => s.redoLabel);
  const page = project?.pages.find((p) => p.id === pageId) || null;
  const regions = useMemo(() => pageRegions(pageId), [project, pageId]);
  const openKey = useRef<string | null>(null);
  const openedPageId = useRef<string | null>(null);
  const [openTick, setOpenTick] = useState(0);
  const [retry, setRetry] = useState(0);
  const centerOnSymbol = useStore((s) => s.centerOnSymbol);
  const newCls = useStore((s) => s.newCls);
  const showStaves = useStore((s) => s.showStaves);
  const showOverlay = useStore((s) => s.showOverlay);
  const showScoreOverlay = useStore((s) => s.showScoreOverlay);
  const showUnderlay = useStore((s) => s.showUnderlay);
  const syllableId = useStore((s) => s.syllableId);
  const underlay = useMemo(() => (project?.underlay || []).filter((s) => s.page_id === pageId), [project, pageId]);
  const [underlayLink, setUnderlayLink] = useState<UnderlayLink | null>(null);
  const underlayLinkRef = useRef<UnderlayLink | null>(null);
  underlayLinkRef.current = underlayLink;
  const reviewShow = useStore((s) => s.reviewShow);
  const reviewClass = useStore((s) => s.reviewClass);
  const noteLanguage = useStore((s) => s.noteLanguage);
  const layoutVersion = useStore((s) => s.layoutVersion);
  const [layout, setLayout] = useState<Layout | null>(null);
  const layoutRef = useRef<Layout | null>(null);
  layoutRef.current = layout;
  const regionsRef = useRef(regions);
  regionsRef.current = regions;
  const altRef = useRef(false);
  const [alt, setAlt] = useState(false);
  const hoverFitRef = useRef<{ x: number; y: number; alt: boolean; place: ReturnType<typeof placeAt>; stemUp?: boolean } | null>(null);
  const lastHeadRef = useRef<StableHead | null>(null);
  const pageInkRef = useRef<InkStore | null>(null);
  const pageInkLoad = useRef(0);
  const hoverFitRaf = useRef(0);
  const refreshHoverShadow = () => {
    const raw = hoverRaw.current;
    if (raw) setHover({ x: raw.x, y: raw.y });
  };
  const paletteCls = useStore((s) => s.paletteCls);
  const reading = useStore((s) => s.reading);
  const noteInput = useStore((s) => s.noteInput);
  const noteDur = useStore((s) => s.noteDur);
  const noteMens = useStore((s) => s.noteMens);
  const noteDot = useStore((s) => s.noteDot);
  const noteAcc = useStore((s) => s.noteAcc);
  setNoteLayout(layout);
  // what the reader reads now (after every change on this page)
  useEffect(() => {
    if (getState().reading?.page !== pageId) setState({ reading: null });
    loadReading(pageId);
  }, [project, pageId]);
  const [, setVocabReady] = useState(0);
  useEffect(() => void loadVocabulary().then(() => setVocabReady(1)).catch(() => undefined), []);
  useEffect(() => {
    let alive = true;
    setLayout(null);
    if (page && page.hasLayout) {
      loadLayout(page).then((l) => alive && setLayout(l)).catch(() => undefined);
    }
    return () => void (alive = false);
  }, [page?.id, page?.image_sha256, page?.hasLayout, layoutVersion]);

  // Create the viewer once.
  useEffect(() => {
    const v = OpenSeadragon(osdOptions(host.current!) as any);
    viewerRef.current = v;
    let raf = 0;
    const update = () => {
      cancelAnimationFrame(raf);
      raf = requestAnimationFrame(() => {
        const item = v.world.getItemAt(0);
        if (!item) return setXf(null);
        const a = item.imageToViewerElementCoordinates(new OpenSeadragon.Point(0, 0));
        const b = item.imageToViewerElementCoordinates(new OpenSeadragon.Point(1000, 0));
        const next = { ox: a.x, oy: a.y, s: (b.x - a.x) / 1000 };
        // A pan or zoom that did not change the view should not redraw the overlays.
        setXf((prev) => (prev && prev.ox === next.ox && prev.oy === next.oy && prev.s === next.s ? prev : next));
      });
    };
    ["animation", "update-viewport", "zoom", "pan", "resize", "open", "rotate", "flip"].forEach((ev) => v.addHandler(ev as any, update));
    let failed = 0;
    v.addHandler("tile-load-failed" as any, () => {
      failed++;
      if (failed === 3) setStatus({ text: "Some parts of the page image could not be loaded. Try reopening the page.", error: true });
    });
    v.addHandler("open" as any, () => {
      failed = 0;
      // Remember which page finished opening, so a Fair copy click can pan
      // only after this page's tiles are ready.
      openedPageId.current = getState().pageId;
      setOpenTick((n) => n + 1);
    });
    // The overlay assumes an unrotated, unflipped view: switch off the viewer's own R (rotate) and F (flip) keys.
    v.addHandler("canvas-key" as any, (e: any) => {
      const code = e.originalEvent?.keyCode;
      if (code === 82 || code === 70) e.preventDefaultAction = true;
    });
    v.addHandler("canvas-click" as any, (e: any) => {
      const oe = e.originalEvent as MouseEvent | undefined;
      if (oe && pointInElement(v.navigator?.element, oe.clientX, oe.clientY)) return;
      if (e.quick && getState().tool === "select") setState({ regionId: null, regionIds: [] });
    });
    // A click on the inset jumps the main view. Press-and-drag pans it continuously.
    const stopInsetNav = (e: any) => { e.preventDefaultAction = true; };
    v.addHandler("navigator-click" as any, stopInsetNav);
    v.addHandler("navigator-drag" as any, stopInsetNav);
    const wrap = wrapRef.current;
    let insetDown: { x: number; y: number } | null = null;
    let insetDragged = false;
    const onInsetPointer = (e: Event) => {
      const p = clientPoint(e);
      const nav = viewerRef.current?.navigator?.element as HTMLElement | undefined;
      if (e.type === "pointermove" || e.type === "mousemove") {
        if (!insetDown || !p) return;
        const moved = Math.hypot(p.x - insetDown.x, p.y - insetDown.y);
        if (moved >= 6) insetDragged = true;
        if (insetDragged) {
          e.preventDefault();
          e.stopPropagation();
          jumpFromInset(viewerRef.current, p.x, p.y);
        }
        return;
      }
      if (e.type === "pointerup" || e.type === "mouseup" || e.type === "pointercancel") {
        if (!insetDown) return;
        const start = insetDown;
        insetDown = null;
        if (nav && "releasePointerCapture" in nav) {
          try { (nav as HTMLElement).releasePointerCapture((e as PointerEvent).pointerId); } catch { /* already released */ }
        }
        if (!insetDragged && p) jumpFromInset(viewerRef.current, start.x, start.y);
        insetDragged = false;
        return;
      }
      if (!p || !pointInElement(nav, p.x, p.y)) return;
      e.preventDefault();
      e.stopPropagation();
      if ((e.type === "pointerdown" || e.type === "mousedown") && wrap && document.activeElement !== wrap && !wrap.contains(document.activeElement)) {
        wrap.focus({ preventScroll: true });
      }
      if (e.type === "pointerdown" || e.type === "mousedown") {
        insetDown = { x: p.x, y: p.y };
        insetDragged = false;
        if (nav && e.type === "pointerdown") {
          try { nav.setPointerCapture((e as PointerEvent).pointerId); } catch { /* capture is optional */ }
        }
      }
    };
    const insetEvents = ["pointerdown", "mousedown", "pointermove", "mousemove", "pointerup", "mouseup", "pointercancel", "touchstart", "click", "dblclick", "contextmenu", "auxclick"];
    const onViewerWheel = (e: WheelEvent) => {
      // Non-passive, and on the wrap, so this also sees the draw-mode capture rect.
      e.preventDefault();
      e.stopPropagation();
      // Wheel over the overview inset stays on the inset. It must not pan or zoom the page.
      if (pointInElement(viewerRef.current?.navigator?.element, e.clientX, e.clientY)) return;
      const view = viewerRef.current;
      if (!view?.element) return;
      try {
        const rect = (view.element as HTMLElement).getBoundingClientRect();
        const px = e.clientX - rect.left, py = e.clientY - rect.top;
        if (e.ctrlKey || e.metaKey) {
          const d = wheelPixels(e);
          zoomAtPixel(view, px, py, Math.abs(d.y) >= Math.abs(d.x) ? d.y : d.x);
        } else {
          let { x, y } = wheelPixels(e);
          if (e.shiftKey) {
            if (Math.abs(y) >= Math.abs(x)) x = y;
            y = 0;
          }
          panByWheel(view, x, y);
        }
      } catch (err) {
        console.error(err);
      }
    };
    const onViewerKey = (e: KeyboardEvent) => {
      // Bare Alt is handled on window in the capture phase. Do not swallow it here.
      if (e.key === "Alt") return;
      if (!(e.ctrlKey || e.metaKey) || e.altKey) return;
      const view = viewerRef.current;
      if (!view?.viewport) return;
      const k = e.key;
      // "+" is Shift+= on many keyboards. Other shifted keys are left alone.
      if (e.shiftKey && k !== "+" && k !== "=") return;
      try {
        if (k === "+" || k === "=" || k === "Add") {
          e.preventDefault();
          e.stopPropagation();
          view.viewport.zoomTo(clampZoom(view.viewport, view.viewport.getZoom(false) * 1.5));
          view.viewport.applyConstraints();
        } else if (k === "-" || k === "_" || k === "Subtract") {
          e.preventDefault();
          e.stopPropagation();
          view.viewport.zoomTo(clampZoom(view.viewport, view.viewport.getZoom(false) / 1.5));
          view.viewport.applyConstraints();
        } else if (k === "0") {
          e.preventDefault();
          e.stopPropagation();
          view.viewport.goHome();
        }
      } catch (err) {
        console.error(err);
      }
    };
    wrap?.addEventListener("wheel", onViewerWheel, { passive: false, capture: true });
    wrap?.addEventListener("keydown", onViewerKey, true);
    for (const type of insetEvents) wrap?.addEventListener(type, onInsetPointer, true);
    return () => {
      wrap?.removeEventListener("wheel", onViewerWheel, true);
      wrap?.removeEventListener("keydown", onViewerKey, true);
      for (const type of insetEvents) wrap?.removeEventListener(type, onInsetPointer, true);
      cancelAnimationFrame(raf);
      v.destroy();
      viewerRef.current = null;
    };
  }, []);

  // Open the current page's tiles (asking the service to prepare them if needed).
  useEffect(() => {
    const v = viewerRef.current;
    if (!v) return;
    if (!project || !page) {
      openKey.current = null;
      openedPageId.current = null;
      v.close();
      setStatus({ text: project ? "This project has no pages yet. Import some from the Project pane." : "Open or create a project to begin." });
      return;
    }
    const key = `${project.handle}/${page.tileKey}`;
    if (openKey.current === key) return;
    let cancelled = false;
    (async () => {
      try {
        const info = await api<any>("GET", `/api/p/${project.handle}/pages/${page.id}/tiles`);
        if (cancelled) return;
        if (info.status !== "ready") {
          openKey.current = null;
          openedPageId.current = null;
          v.close();
          setStatus({ text: "Preparing this page for zooming…", job: info.job?.id });
          return;
        }
        openKey.current = key;
        setStatus(null);
        const h = project.handle;
        v.open({
          width: info.width,
          height: info.height,
          tileSize: info.tileSize,
          tileOverlap: info.overlap,
          minLevel: 0,
          maxLevel: info.maxLevel,
          getTileUrl: (l: number, x: number, y: number) => `/api/p/${h}/tiles/${info.key}/${l}/${x}_${y}.jpg`,
        } as any);
        ++pageInkLoad.current;
        lastHeadRef.current = null;
        // Keep the tile details only. Full-size tiles are fetched later, around each snap.
        pageInkRef.current = openInkStore(page.id, h, info);
      } catch (e) {
        if (!cancelled) setStatus({ text: (e as any).message || "The page could not be shown.", error: true });
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [project?.handle, page?.id, page?.tileKey, retry, status?.job ? jobs[status.job]?.status : null]);

  const job = status?.job ? jobs[status.job] : undefined;
  useEffect(() => {
    if (job?.status === "failed") setStatus({ text: job.error?.message || "The page could not be prepared.", error: true });
    if (job?.status === "done") openKey.current = null;
  }, [job?.status]);

  // Keyboard actions for this pane.
  useEffect(() => registerFacsimileKeys({
    viewerRef, layoutRef, menuRef, underlayLinkRef, carryRef, dragRef,
    setMenu, setUnderlayLink, setCarry, setDrag,
  }), []);

  const lastStaff = useRef<number | null>(null);
  const lastPage = useRef<string | null>(null);
  const carryHold = useRef(false);
  // Horizontal: keep the 60% centring band. Vertical: follow the staff, not pitch leaps.
  useEffect(() => {
    const carrying = !!carry;
    const justCarried = carryHold.current && !carrying;
    carryHold.current = carrying;
    // Do not pan while a box is carried, or on the frame the carry starts or ends,
    // unless a later explicit follow request arrives after the box is down.
    if (carrying || justCarried) return;
    if (!getState().followSymbol) return;
    const v = viewerRef.current;
    const id = regionId || getState().noteAfter;
    const r = getState().project?.regions.find((x) => x.id === id);
    // A box being carried stays where the pointer is. Follow once it is put down.
    if (!v || !r || !page || dragRef.current || carryRef.current) return;
    setState({ followSymbol: false });
    try {
      const vp = v.viewport;
      if (!vp || !v.world?.getItemAt(0)) return;
      const cx = r.x + r.w / 2, cy = r.y + r.h / 2;
      const p = vp.imageToViewportCoordinates(cx, cy);
      const bounds = vp.getBounds(false);
      const center = vp.getCenter(false);
      const xTarget = recenterHorizontal(bounds, center, p);
      const st = staffAt(layoutRef.current, cx, cy);
      let yTarget: number | null = null;
      // A new page is a new set of staves, even when the staff numbers match.
      if (page.id !== lastPage.current) {
        lastStaff.current = null;
        lastPage.current = page.id;
      }
      if (st && lastStaff.current !== st.index) {
        // Use the five-line staff, not the snapped height of this one symbol.
        const band = staffBandY(st);
        const top = vp.imageToViewportCoordinates(cx, band.top);
        const bot = vp.imageToViewportCoordinates(cx, band.bottom);
        yTarget = staffVerticalTarget(bounds, center, top.y, bot.y);
        lastStaff.current = st.index;
      }
      if (xTarget == null && yTarget == null) return;
      const sx = vp.centerSpringX;
      const sy = vp.centerSpringY;
      const ax = sx?.animationTime;
      const ay = sy?.animationTime;
      if (sx) sx.animationTime = FOLLOW_SECONDS;
      if (sy) sy.animationTime = FOLLOW_SECONDS;
      vp.panTo(new OpenSeadragon.Point(xTarget ?? center.x, yTarget ?? center.y), false);
      if (sx && ax != null) sx.animationTime = ax;
      if (sy && ay != null) sy.animationTime = ay;
    } catch {
      /* the page image is not open yet */
    }
  }, [regionId, page?.id, carry]);

  // Fair copy click: centre on the symbol itself, even when it is already
  // on screen. Keyboard stepping still uses the middle-band follow above.
  useEffect(() => {
    if (!centerOnSymbol) return;
    if (carry || carryRef.current || dragRef.current) return;
    const v = viewerRef.current;
    const r = getState().project?.regions.find((x) => x.id === regionId);
    if (!v || !r || !page || dragRef.current || carryRef.current) return;
    // Another page of the piece may still be opening. Wait until that page
    // is the one on screen.
    if (r.page_id !== page.id || openedPageId.current !== page.id) return;
    try {
      const vp = v.viewport;
      if (!vp || !v.world?.getItemAt(0)) return;
      const cx = r.x + r.w / 2, cy = r.y + r.h / 2;
      const p = vp.imageToViewportCoordinates(cx, cy);
      const target = centreOnPoint({ x: p.x, y: p.y });
      if (!target) {
        setState({ centerOnSymbol: false });
        return;
      }
      const sx = vp.centerSpringX;
      const sy = vp.centerSpringY;
      const ax = sx?.animationTime;
      const ay = sy?.animationTime;
      if (sx) sx.animationTime = FOLLOW_SECONDS;
      if (sy) sy.animationTime = FOLLOW_SECONDS;
      vp.panTo(new OpenSeadragon.Point(target.x, target.y), false);
      if (sx && ax != null) sx.animationTime = ax;
      if (sy && ay != null) sy.animationTime = ay;
      setState({ centerOnSymbol: false });
    } catch {
      /* the page image is not open yet */
    }
  }, [centerOnSymbol, regionId, page?.id, carry, openTick]);

  // ------------------------------------------------------------ pointer work
  const svgRef = useRef<SVGSVGElement>(null);
  const xfRef = useRef<Xf | null>(null);
  xfRef.current = xf;
  const pageRef = useRef(page);
  pageRef.current = page;
  const toImage = (e: { clientX: number; clientY: number }) => {
    const r = svgRef.current!.getBoundingClientRect();
    const t = xfRef.current!;
    return { x: (e.clientX - r.left - t.ox) / t.s, y: (e.clientY - r.top - t.oy) / t.s };
  };

  const closeMenu = () => setMenu(null);

  const toggleScore = () => setState((s) => {
    const next = !s.showScoreOverlay;
    updateSettings((st) => { st.showScoreOverlay = next; });
    return { showScoreOverlay: next };
  });
  const toggleBoxes = () => setState((s) => ({ showOverlay: !s.showOverlay }));
  const toggleUnderlay = () => setState((s) => {
    const next = !s.showUnderlay;
    updateSettings((st) => { st.showUnderlay = next; });
    return { showUnderlay: next };
  });

  /** Read a patch of the native page image around a click, as darkness from 0 to 1. */
  const sampleInk = (imgX: number, imgY: number, radius: number): { img: InkImage; ox: number; oy: number } | null => {
    const ink = pageInkRef.current;
    const pg = pageRef.current;
    if (!ink || !pg || ink.pageId !== pg.id) return null;
    const sampled = cropStoreInk(ink, imgX, imgY, radius);
    if (sampled) return sampled;
    // The nearby tiles are not in yet. Fetch them, then snap again if they arrived.
    const loadId = pageInkLoad.current;
    void prefetchInk(ink, imgX, imgY, radius).then(() => {
      if (loadId !== pageInkLoad.current || pageInkRef.current !== ink) return;
      if (hoverRaw.current && cropStoreInk(ink, imgX, imgY, radius)) scheduleHoverFit();
    });
    return null;
  };

  const staffLineYs = (layoutNow: Layout | null, staffIndex: number | undefined, x: number, oy: number): number[] => {
    if (!layoutNow || staffIndex == null) return [];
    const st = layoutNow.staves[staffIndex];
    if (!st || !Array.isArray(st.lines)) return [];
    const ys: number[] = [];
    for (const ln of st.lines) {
      const y = lineYAt(ln, x);
      if (y != null) ys.push(y - oy);
    }
    return ys;
  };

  /** Snap to the staff, then slide onto nearby ink unless Alt is held. */
  const placeWithInk = (cls: string, x: number, y: number, alt: boolean, hover = false) => {
    const layoutNow = layoutRef.current;
    const regionsNow = regionsRef.current;
    let px = x, py = y;
    let stemUp: boolean | undefined;
    if (!alt) {
      const st0 = staffAt(layoutNow, x, y);
      const space = st0?.space ?? 20;
      const sampled = sampleInk(x, y, Math.max(12, space * 4));
      if (sampled) {
        const lx = x - sampled.ox, ly = y - sampled.oy;
        if (cls.startsWith("note.")) {
          const rawFit = fitNotehead(sampled.img, lx, ly, space, { lineYs: staffLineYs(layoutNow, st0?.index, x, sampled.oy), ...noteFitWindow(cls) });
          const pageFit = rawFit.found
            ? { ...rawFit, x: rawFit.x + sampled.ox, y: rawFit.y + sampled.oy }
            : rawFit;
          const fit = hover ? stableNotehead(lastHeadRef.current, pageFit, x, y, space) : pageFit;
          if (hover) {
            lastHeadRef.current = fit.found
              ? { x: fit.x, y: fit.y, score: fit.score ?? 0, clickX: x, clickY: y, found: true }
              : null;
          }
          if (fit.found) {
            px = fit.x;
            py = fit.y;
            if (isStemmedNote(cls)) stemUp = stemFromInk(sampled.img, fit.x - sampled.ox, fit.y - sampled.oy, space);
          }
        } else {
          const e = boxExtents(cls, { pos: st0?.pos });
          const fit = fitBlob(sampled.img, lx, ly, e.left * space, e.right * space, e.above * space, e.below * space);
          if (fit.found) {
            px = fit.x + sampled.ox;
            py = fit.y + sampled.oy;
          }
        }
      }
    } else if (hover) {
      lastHeadRef.current = null;
    }
    const place = placeAt(cls, px, py, layoutNow, regionsNow, { alt });
    return { place, stemUp };
  };

  const runHoverFit = () => {
    const raw = hoverRaw.current;
    if (!raw) {
      hoverFitRef.current = null;
      lastHeadRef.current = null;
      return;
    }
    const useAlt = altRef.current;
    const { place, stemUp } = placeWithInk(getState().paletteCls, raw.x, raw.y, useAlt, true);
    hoverFitRef.current = { x: raw.x, y: raw.y, alt: useAlt, place, stemUp };
  };
  const scheduleHoverFit = () => {
    if (hoverFitRaf.current) return;
    hoverFitRaf.current = requestAnimationFrame(() => {
      hoverFitRaf.current = 0;
      runHoverFit();
      refreshHoverShadow();
    });
  };

  useEffect(() => {
    const bareAlt = (e: KeyboardEvent) => e.key === "Alt" && !e.ctrlKey && !e.metaKey && !e.shiftKey;
    const viewerBusy = () => {
      const wrap = wrapRef.current;
      const focused = !!(wrap && (document.activeElement === wrap || wrap.contains(document.activeElement)));
      return focused || getState().tool === "add";
    };
    const down = (e: KeyboardEvent) => {
      if (!bareAlt(e) || e.repeat) return;
      if (viewerBusy()) e.preventDefault();
      altRef.current = true;
      setAlt(true);
      runHoverFit();
      refreshHoverShadow();
    };
    const up = (e: KeyboardEvent) => {
      if (!bareAlt(e)) return;
      if (viewerBusy()) e.preventDefault();
      altRef.current = false;
      setAlt(false);
      runHoverFit();
      refreshHoverShadow();
    };
    const blur = () => {
      altRef.current = false;
      setAlt(false);
      runHoverFit();
      refreshHoverShadow();
    };
    window.addEventListener("keydown", down, true);
    window.addEventListener("keyup", up, true);
    window.addEventListener("blur", blur);
    return () => {
      window.removeEventListener("keydown", down, true);
      window.removeEventListener("keyup", up, true);
      window.removeEventListener("blur", blur);
      cancelAnimationFrame(hoverFitRaf.current);
    };
  }, []);

  /** Put a missed rest or a clef change on the staff under the click. */
  const insertAtClick = (cls: string, x: number, y: number, posOverride: number | null, clefChange: boolean) => {
    const pg = pageRef.current;
    if (!pg) return;
    const layoutNow = layoutRef.current;
    const regionsNow = regionsRef.current;
    if (posOverride != null && cls.startsWith("clef.")) {
      const st = staffAt(layoutNow, x, y);
      if (!st) {
        toast("Click on or near a staff that was found (Find staves first).", "", "info");
        return;
      }
      const { place } = placeWithInk(cls, x, y, false);
      const yy = yForPos(st, posOverride);
      const space = st.space;
      const [bx, by, bw, bh] = boxAround(cls, place.snapped ? place.x : x, yy, space, { pos: posOverride });
      const c = clampBox({ x: bx, y: by, w: bw, h: bh }, pg);
      void addSymbol(pg.id, [c.x, c.y, c.w, c.h], cls, posOverride, "user-click", true, clefChange);
      return;
    }
    const { place, stemUp } = placeWithInk(cls, x, y, false);
    if (!place.st && storesPlace(cls)) {
      toast("Click on or near a staff that was found (Find staves first), or drag a box around the symbol.", "", "info");
      return;
    }
    const space = place.st?.space ?? 20;
    const [bx, by, bw, bh] = boxAround(cls, place.x, place.y, space, { pos: place.pos, stemUp });
    const c = clampBox({ x: bx, y: by, w: bw, h: bh }, pg);
    void addSymbol(pg.id, [c.x, c.y, c.w, c.h], cls, place.pos, "user-click", true, false, "reading", stemUp);
  };

  const openContextMenu = (e: MouseEvent) => {
    e.preventDefault();
    e.stopPropagation();
    if (overNavigator(e.clientX, e.clientY)) return;
    // Carry and underlay-reconnect keep their old right-click meaning: cancel,
    // and do not open the menu.
    if (underlayLinkRef.current) { setUnderlayLink(null); return; }
    if (carryRef.current) { setCarry(null); return; }
    const t = xfRef.current;
    const pg = pageRef.current;
    if (!t || !pg || !svgRef.current) return;
    let p: { x: number; y: number };
    try {
      p = toImage(e);
    } catch {
      return;
    }
    if (!Number.isFinite(p.x) || !Number.isFinite(p.y)) return;
    const s = getState();
    const hits = stackAtPoint(regionsRef.current, p.x, p.y, (r) => r.id === s.regionId || r.kind !== "symbol" || showSymbol(r, s.reviewShow, s.reviewClass));
    const hit = hits[0] || null;
    const overlays = {
      showScore: s.showScoreOverlay,
      showBoxes: s.showOverlay,
      showUnderlay: s.showUnderlay,
      onScore: toggleScore,
      onBoxes: toggleBoxes,
      onUnderlay: toggleUnderlay,
    };
    if (hit) {
      setState({ regionId: hit.id });
      setMenu({
        x: e.clientX,
        y: e.clientY,
        entries: symbolMenuEntries(hit, {
          ...overlays,
          onAccept: () => { void acceptRegion(hit); },
          onReject: () => { void rejectRegion(hit); },
          onDelete: () => { void deleteRegion(hit); },
          onChangeClass: (cls) => { if (hit.cls !== cls) void correctSymbol(hit, { cls }, "change symbol type"); },
          onToggleClefChange: () => { void correctSymbol(hit, { clef_change: !hit.clef_change }, hit.clef_change ? "link this clef" : "mark clef change"); },
          onIntentReading: () => { void correctSymbol(hit, { intent: "reading" }, "Lodovico misread this"); },
          onIntentEmendation: () => { void correctSymbol(hit, { intent: "emendation" }, "the source is wrong"); },
        }),
      });
      return;
    }
    const nearStaff = !!staffAt(layoutRef.current, p.x, p.y);
    setMenu({
      x: e.clientX,
      y: e.clientY,
      entries: emptyMenuEntries({
        ...overlays,
        canInsert: nearStaff,
        onInsertRest: (cls) => insertAtClick(cls, p.x, p.y, null, false),
        onInsertClef: (cls, pos) => insertAtClick(cls, p.x, p.y, pos, true),
      }),
    });
  };

  const overNavigator = (x: number, y: number) => pointInElement(viewerRef.current?.navigator?.element, x, y);
  const pickRef = useRef<{ x: number; y: number } | null>(null);
  const releaseCarryCapture = () => {
    const svg = svgRef.current;
    const id = lastPointerId.current;
    if (!svg || id == null) return;
    try {
      if (svg.hasPointerCapture?.(id)) svg.releasePointerCapture(id);
    } catch {
      /* already released */
    }
  };
  const placeCarry = () => {
    if (placingCarry.current) return;
    const c = carryRef.current;
    if (!c) return;
    placingCarry.current = true;
    carryPointer.current = null;
    if (carryRaf.current) {
      cancelAnimationFrame(carryRaf.current);
      carryRaf.current = 0;
    }
    carryRef.current = null;
    setCarry(null);
    releaseCarryCapture();
    placingCarry.current = false;
    if (!page) return;
    const b = c.box;
    if (c.handle === "body" && c.setPos && c.region.kind === "symbol") {
      correctSymbol(c.region, { box: [b.x, b.y, b.w, b.h], pos: c.placePos ?? null }, "move region");
    } else if (c.region.kind === "symbol" && validRestPositions(c.region.cls || "").length) {
      // Putting down or resizing a rest also corrects an older position that
      // is no longer allowed for that rest.
      const moved = moveRestBox(c.region.cls || "", c.origin, drawnRestPos(c.region, layoutRef.current), b.x - c.origin.x, b.y - c.origin.y, layoutRef.current);
      if (c.handle === "body" && moved) {
        const snapped = clampBox(moved.box, page);
        correctSymbol(c.region, { box: [snapped.x, snapped.y, snapped.w, snapped.h], pos: moved.pos }, "move region");
      } else {
        correctSymbol(c.region, { box: [b.x, b.y, b.w, b.h] }, c.handle === "body" ? "move region" : "resize region");
      }
    } else if (c.region.kind === "symbol" && (c.region.cls || "").startsWith("clef.")) {
      // A clef resize or a move that did not snap still has to copy the opening clef.
      correctSymbol(c.region, { box: [b.x, b.y, b.w, b.h], pos: c.placePos ?? c.region.pos ?? null }, c.handle === "body" ? "move region" : "resize region");
    } else {
      changeRegion(c.region, { box: [b.x, b.y, b.w, b.h] }, c.handle === "body" ? "move region" : "resize region");
    }
  };
  const startDraw = (e: PointerEvent) => {
    if (!xf || !page) return;
    if (e.button === 2) {
      if (carryRef.current) { setCarry(null); e.preventDefault(); }
      return;
    }
    if (e.button !== 0) return;
    if (overNavigator(e.clientX, e.clientY)) {
      e.preventDefault();
      e.stopPropagation();
      return;
    }
    if (carryRef.current) {
      placeCarry();
      e.preventDefault();
      return;
    }
    const p = toImage(e);
    (e.currentTarget as Element).setPointerCapture(e.pointerId);
    setDrag({ mode: getState().tool === "add" ? "add" : "draw", x0: p.x, y0: p.y, box: { x: p.x, y: p.y, w: 0, h: 0 }, alt: e.altKey || altRef.current });
    e.preventDefault();
  };
  const startEdit = (e: PointerEvent, region: Region, handle: string) => {
    if (!xf) return;
    if (e.button === 2) {
      if (carryRef.current) { setCarry(null); e.preventDefault(); e.stopPropagation(); }
      return;
    }
    if (e.button !== 0) return;
    if (carryRef.current) {
      placeCarry();
      e.stopPropagation();
      e.preventDefault();
      return;
    }
    if (overNavigator(e.clientX, e.clientY)) {
      e.preventDefault();
      e.stopPropagation();
      return;
    }
    e.stopPropagation();
    e.preventDefault();
    let target = region;
    if (handle === "body") {
      const p = toImage(e);
      const s = getState();
      const hits = stackAtPoint(regionsRef.current, p.x, p.y, (r) => r.id === s.regionId || showSymbol(r, s.reviewShow, s.reviewClass));
      const prev = pickRef.current;
      const same = !!prev && Math.hypot(e.clientX - prev.x, e.clientY - prev.y) <= CYCLE_PX;
      const chosen = cycleStack(hits, s.regionId, same);
      if (chosen) target = chosen;
      pickRef.current = { x: e.clientX, y: e.clientY };
    }
    const already = getState().regionId === target.id;
    if (e.shiftKey) {
      // Shift+click adds or removes this box from the selection and does not pick it up.
      const ids = getState().regionIds;
      const next = ids.includes(target.id) ? ids.filter((id) => id !== target.id) : [...ids, target.id];
      setState({ regionId: target.id, regionIds: next });
      return;
    }
    setState({ regionId: target.id, regionIds: [target.id] });
    // The first click only selects. A second click on that same box picks it up.
    if (!already) return;
    svgRef.current!.setPointerCapture(e.pointerId);
    const p = toImage(e);
    if (handle === "rotate") setDrag({ mode: "rotate", region: target, rotate: target.rotate });
    else setDrag({ mode: handle === "body" ? "move" : "resize", region: target, handle, px: p.x, py: p.y, box: { x: target.x, y: target.y, w: target.w, h: target.h }, moved: false });
  };
  const carryPointer = useRef<{ clientX: number; clientY: number; altKey: boolean } | null>(null);
  const carryRaf = useRef(0);
  const lastPointerId = useRef<number | null>(null);
  const placingCarry = useRef(false);
  const applyCarryMove = (e: { clientX: number; clientY: number; altKey: boolean }) => {
    const c = carryRef.current;
    const pg = pageRef.current;
    if (!c || !xfRef.current || !pg) return;
    const p = toImage(e);
    const dx = p.x - c.grabX, dy = p.y - c.grabY;
    if (c.handle === "body") {
      const cls = c.region.kind === "symbol" ? (c.region.cls || "") : "";
      let x = c.origin.x + dx, y = c.origin.y + dy;
      let setPos = false;
      let placePos: number | null = null;
      if (storesPlace(cls)) {
        const cx = c.origin.x + c.origin.w / 2 + dx;
        const cy = c.origin.y + c.origin.h / 2 + dy;
        const free = e.altKey || altRef.current;
        // Alt keeps a carried rest free, the same way it keeps a carried note free.
        const restMove = !free && cls.startsWith("rest.") ? moveRestBox(cls, c.origin, drawnRestPos(c.region, layoutRef.current), dx, dy, layoutRef.current) : null;
        const noteMove = !restMove && !free && cls.startsWith("note.")
          ? moveNoteBox(c.origin, c.region.pos ?? null, dx, dy, layoutRef.current)
          : null;
        if (restMove) {
          // A carried rest jumps to the nearest allowed line for its type.
          x = restMove.box.x;
          y = restMove.box.y;
          setPos = true;
          placePos = restMove.pos;
        } else if (noteMove) {
          // Snap the note head, then keep the box at the same distance from that head.
          x = noteMove.box.x;
          y = noteMove.box.y;
          setPos = true;
          placePos = noteMove.pos;
        } else if (free) {
          x = cx - c.origin.w / 2;
          y = cy - c.origin.h / 2;
          setPos = true;
        } else {
          const place = placeAt(cls, cx, cy, layoutRef.current, regionsRef.current, { excludeId: c.region.id });
          if (place.snapped && place.st) {
            x = place.x - c.origin.w / 2;
            y = place.y - c.origin.h / 2;
            setPos = true;
            placePos = place.pos;
          } else {
            x = cx - c.origin.w / 2;
            y = cy - c.origin.h / 2;
          }
        }
      }
      setCarry({ ...c, box: clampBox({ x, y, w: c.origin.w, h: c.origin.h }, pg), setPos, placePos });
    } else {
      // A resize follows the pointer. No ink fit and no staff snap move this edge.
      setCarry({ ...c, box: applyResize(c.origin, c.handle, dx, dy, pg) });
    }
  };
  const followCarry = (e: PointerEvent) => {
    lastPointerId.current = e.pointerId;
    carryPointer.current = { clientX: e.clientX, clientY: e.clientY, altKey: e.altKey };
    if (carryRaf.current) return;
    carryRaf.current = requestAnimationFrame(() => {
      carryRaf.current = 0;
      const latest = carryPointer.current;
      if (latest) applyCarryMove(latest);
    });
  };
  const onMove = (e: PointerEvent) => {
    if (carryRef.current) {
      followCarry(e);
      return;
    }
    const d = dragRef.current;
    if (!d || !xf || !page) return;
    const p = toImage(e);
    if (d.mode === "draw" || d.mode === "add") {
      const x = Math.max(0, Math.min(d.x0, p.x)), y = Math.max(0, Math.min(d.y0, p.y));
      const x1 = Math.min(page.width, Math.max(d.x0, p.x)), y1 = Math.min(page.height, Math.max(d.y0, p.y));
      setDrag({ ...d, box: { x, y, w: x1 - x, h: y1 - y } });
    } else if (d.mode === "rotate") {
      const cx = d.region.x + d.region.w / 2, cy = d.region.y + d.region.h / 2;
      let deg = (Math.atan2(p.y - cy, p.x - cx) * 180) / Math.PI;
      deg = e.altKey ? Math.round(deg) : Math.round(deg / 90) * 90;
      setDrag({ ...d, rotate: norm(deg) });
    } else {
      const dx = p.x - d.px, dy = p.y - d.py;
      const r = d.region;
      let { x, y, w, h } = { x: r.x, y: r.y, w: r.w, h: r.h };
      let setPos = false;
      let placePos: number | null = null;
      if (d.mode === "move") {
        const cls = r.kind === "symbol" ? (r.cls || "") : "";
        if (storesPlace(cls)) {
          const cx = r.x + r.w / 2 + dx;
          const cy = r.y + r.h / 2 + dy;
          const free = e.altKey || altRef.current;
          const restMove = !free && cls.startsWith("rest.") ? moveRestBox(cls, { x: r.x, y: r.y, w: r.w, h: r.h }, drawnRestPos(r, layoutRef.current), dx, dy, layoutRef.current) : null;
          const noteMove = !restMove && !free && cls.startsWith("note.")
            ? moveNoteBox({ x: r.x, y: r.y, w: r.w, h: r.h }, r.pos ?? null, dx, dy, layoutRef.current)
            : null;
          if (restMove) {
            // Moving a rest uses the same allowed lines as picking it up and putting it down.
            x = restMove.box.x;
            y = restMove.box.y;
            setPos = true;
            placePos = restMove.pos;
          } else if (noteMove) {
            x = noteMove.box.x;
            y = noteMove.box.y;
            setPos = true;
            placePos = noteMove.pos;
          } else if (free) {
            x = cx - r.w / 2;
            y = cy - r.h / 2;
            setPos = true;
            placePos = null;
          } else {
            const place = placeAt(cls, cx, cy, layoutRef.current, regionsRef.current, { excludeId: r.id });
            if (place.snapped && place.st) {
              x = place.x - r.w / 2;
              y = place.y - r.h / 2;
              setPos = true;
              placePos = place.pos;
            } else {
              x = cx - r.w / 2;
              y = cy - r.h / 2;
            }
          }
        } else {
          x += dx;
          y += dy;
        }
      } else {
        const hd = d.handle;
        if (hd.includes("w")) {
          const nx = Math.min(x + w - MIN_SIZE, Math.max(0, x + dx));
          w += x - nx;
          x = nx;
        }
        if (hd.includes("e")) w = Math.max(MIN_SIZE, Math.min(page.width - x, w + dx));
        if (hd.includes("n")) {
          const ny = Math.min(y + h - MIN_SIZE, Math.max(0, y + dy));
          h += y - ny;
          y = ny;
        }
        if (hd.includes("s")) h = Math.max(MIN_SIZE, Math.min(page.height - y, h + dy));
      }
      setDrag({ ...d, box: clampBox({ x, y, w, h }, page), moved: d.moved || Math.abs(dx) * xf.s > 2 || Math.abs(dy) * xf.s > 2, setPos, placePos });
    }
  };
  const onUp = () => {
    const d = dragRef.current;
    setDrag(null);
    if (!d || !page || !xf) return;
    if (d.mode === "add") {
      // a missed symbol: a dragged box is the symbol's own box. A click snaps onto the
      // staff (Alt places it exactly where the pointer is) and records that staff step.
      const cls = getState().paletteCls;
      const b = d.box;
      if (b.w * xf.s >= 4 && b.h * xf.s >= 4) {
        const c = clampBox(b, page);
        addSymbol(page.id, [c.x, c.y, c.w, c.h], cls, null, "user");
      } else {
        const { place, stemUp } = placeWithInk(cls, d.x0, d.y0, d.alt || altRef.current);
        if (!place.st && storesPlace(cls)) {
          toast("Click on or near a staff that was found (Find staves first), or drag a box around the symbol.", "", "info");
          return;
        }
        const space = place.st?.space ?? 20;
        const [x, y, w, h] = boxAround(cls, place.x, place.y, space, { pos: place.pos, stemUp });
        const c = clampBox({ x, y, w, h }, page);
        addSymbol(page.id, [c.x, c.y, c.w, c.h], cls, place.pos, "user-click", true, false, "reading", stemUp);
      }
    } else if (d.mode === "draw") {
      const b = d.box;
      if (b.w * xf.s >= 4 && b.h * xf.s >= 4) {
        const c = clampBox(b, page);
        createRegion(page.id, [c.x, c.y, c.w, c.h], getState().newKind, 0, "", getState().newCls);
      }
    } else if (d.mode === "rotate") {
      if (d.rotate !== d.region.rotate) changeRegion(d.region, { rotate: d.rotate }, "turn region");
    } else if (d.moved) {
      const b = d.box;
      if (d.mode === "move" && d.setPos && d.region.kind === "symbol") {
        const sameBox = b.x === d.region.x && b.y === d.region.y && b.w === d.region.w && b.h === d.region.h;
        const samePos = (d.placePos ?? null) === (d.region.pos ?? null);
        if (!sameBox || !samePos) correctSymbol(d.region, { box: [b.x, b.y, b.w, b.h], pos: d.placePos ?? null }, "move region");
      } else if (d.region.kind === "symbol" && validRestPositions(d.region.cls || "").length) {
        correctSymbol(d.region, { box: [b.x, b.y, b.w, b.h] }, d.mode === "move" ? "move region" : "resize region");
      } else if (d.region.kind === "symbol" && (d.region.cls || "").startsWith("clef.")) {
        correctSymbol(d.region, { box: [b.x, b.y, b.w, b.h], pos: d.placePos ?? d.region.pos ?? null }, d.mode === "move" ? "move region" : "resize region");
      } else {
        changeRegion(d.region, { box: [b.x, b.y, b.w, b.h] }, d.mode === "move" ? "move region" : "resize region");
      }
    } else if (d.mode === "move" || d.mode === "resize") {
      // Click without a drag: pick the box up. It follows the mouse until the next click.
      releaseCarryCapture();
      setCarry({
        region: d.region,
        handle: d.handle,
        grabX: d.px,
        grabY: d.py,
        origin: { x: d.region.x, y: d.region.y, w: d.region.w, h: d.region.h },
        box: { x: d.region.x, y: d.region.y, w: d.region.w, h: d.region.h },
      });
    }
  };
  const onPointer = (e: PointerEvent) => {
    lastPointerId.current = e.pointerId;
    onMove(e);
    if (!xf) return;
    // Carry and drag own the pointer. Hover ink-fit is too heavy to run beside them.
    if (carryRef.current || dragRef.current) return;
    if (e.altKey !== altRef.current) {
      altRef.current = e.altKey;
      setAlt(e.altKey);
      runHoverFit();
      refreshHoverShadow();
    }
    const cls = getState().paletteCls;
    if (underlayLinkRef.current) {
      try {
        const p = toImage(e);
        if (Number.isFinite(p.x) && Number.isFinite(p.y)) setHover(p);
      } catch {
        setHover(null);
      }
      return;
    }
    if (getState().tool !== "add" || !storesPlace(cls)) {
      setHover((h) => (h ? null : h));
      return;
    }
    try {
      // Always snap from the raw pointer. Feeding a snapped point back in made the
      // hover shadow drift the opposite way when the mouse moved slowly.
      const p = toImage(e);
      if (Number.isFinite(p.x) && Number.isFinite(p.y)) {
        const prev = hoverRaw.current;
        hoverRaw.current = p;
        // The same pointer position does not need another overlay redraw.
        if (!prev || prev.x !== p.x || prev.y !== p.y) {
          setHover(p);
          scheduleHoverFit();
        }
      }
    } catch {
      hoverRaw.current = null;
      setHover(null);
    }
  };

  // ------------------------------------------------------------- rendering
  const S = (b: Box) => ({ x: xf!.ox + b.x * xf!.s, y: xf!.oy + b.y * xf!.s, w: b.w * xf!.s, h: b.h * xf!.s });

  return (
    <div class="facsimile">
      <div class="toolbar" role="toolbar" aria-label="Facsimile tools">
        <button class={tool === "select" ? "on" : ""} onClick={() => setState({ tool: "select" })} title="Select and move (V)" data-testid="tool-select">Select</button>
        <button class={tool === "draw" ? "on" : ""} onClick={() => setState({ tool: "draw" })} title="Draw a region (R)" data-testid="tool-draw">Draw</button>
        <button class={tool === "add" ? "on" : ""} onClick={() => { setState({ tool: "add" }); Workspaces.showPalette(); }} title="Add a missed symbol: choose its type in the palette, then click it or drag a box around it (E)" data-testid="tool-add">Add symbol</button>
        <button class={noteInput ? "on" : ""} onClick={() => toggleNoteInput()} title="Note input (N). Escape leaves it. A to G are pitches." data-testid="tool-note">Note input</button>
        <label class="kindpick">
          New:
          <select value={newKind} onChange={(e) => setState({ newKind: (e.target as HTMLSelectElement).value })} data-testid="new-kind">
            {KINDS.map((k) => (
              <option value={k}>{k}</option>
            ))}
          </select>
        </label>
        {newKind === "symbol" && (
          <select value={newCls} onChange={(e) => setState({ newCls: (e.target as HTMLSelectElement).value })} data-testid="new-cls" title="Symbol class for new symbol regions">
            {Object.entries(vocabulary()?.symbol_classes || { other: { label: "Other / unsure", mei: "" } }).map(([k, v]) => (
              <option value={k}>{v.label}</option>
            ))}
          </select>
        )}
        <span class="sep" />
        <button disabled={!page} onClick={() => page && detectLayout([page.id])} title="Find staves and suggest regions on this page (Shift+D)" data-testid="detect">Find staves</button>
        <button disabled={!page} onClick={() => page && detectSymbols([page.id])} title="Suggest notation symbols along the staves found (a first, rough model: check each one)" data-testid="detect-symbols">Find symbols</button>
        <label class="toggle" title="Show the staff lines that were found (L)">
          <input type="checkbox" checked={showStaves} onChange={() => setState((s) => ({ showStaves: !s.showStaves }))} data-testid="show-staves" />Lines
        </label>
        <button class={showOverlay ? "on" : ""} data-testid="toggle-overlay" title="Show or hide every box and label (H). Note input does not use H."
          onClick={() => setState((s) => ({ showOverlay: !s.showOverlay }))}>{showOverlay ? "Hide boxes" : "Show boxes"}</button>
        <button class={showScoreOverlay ? "on" : ""} data-testid="toggle-score-overlay" title="Show or hide the semi-transparent notation drawn on the page (O)"
          onClick={() => setState((s) => {
            const next = !s.showScoreOverlay;
            updateSettings((st) => { st.showScoreOverlay = next; });
            return { showScoreOverlay: next };
          })}>{showScoreOverlay ? "Hide score" : "Show score"}</button>
        <button class={showUnderlay ? "on" : ""} data-testid="toggle-underlay" title="Show or hide lyric syllables and their links to notes"
          onClick={() => setState((s) => {
            const next = !s.showUnderlay;
            updateSettings((st) => { st.showUnderlay = next; });
            return { showUnderlay: next };
          })}>{showUnderlay ? "Hide underlay" : "Show underlay"}</button>
        <button disabled={!page} data-testid="read-underlay" title="Read the printed syllables under each staff and attach them to notes"
          onClick={() => page && project && api<any>("POST", `/api/p/${project.handle}/pages/${page.id}/underlay`, {}).then((r) => {
            if (r && r.ok === false && r.message) toast(r.message, "", "info");
            return refresh();
          }).catch(showError)}>Read underlay</button>
        <span class="sep" />
        <button onClick={() => viewerRef.current?.viewport.zoomBy(1 / 1.5)} title="Zoom out (-)">−</button>
        <button onClick={() => viewerRef.current?.viewport.zoomBy(1.5)} title="Zoom in (+)">+</button>
        <button onClick={() => viewerRef.current?.viewport.goHome()} title="Fit page (0)">Fit</button>
        <span class="sep" />
        <button disabled={!undoLabel} onClick={() => undo().catch(showError)} title={undoLabel ? `Undo ${undoLabel}` : "Nothing to undo"} data-testid="undo">Undo</button>
        <button disabled={!redoLabel} onClick={() => redo().catch(showError)} title={redoLabel ? `Redo ${redoLabel}` : "Nothing to redo"} data-testid="redo">Redo</button>
        <span class="grow" />
        <ProgressButton />
        <button type="button" data-testid="working-prev" title="Previous page in the working set" onClick={() => stepPage(-1)} disabled={!(project?.working || []).length}>Previous</button>
        <button type="button" data-testid="working-next" title="Next page in the working set" onClick={() => stepPage(1)} disabled={!(project?.working || []).length}>Next</button>
        <PageControl />
        <span class="pagelabel" data-testid="page-label">{pageLabel(project, page)}</span>
      </div>
      {page && layout && layout.width === page.width && layout.warnings && layout.warnings.length > 0 && (
        <div class="layout-warnings" data-testid="layout-warnings" role="status">
          {layout.warnings.map((w) => <span>{w}</span>)}
          {layout.orientation?.suggest === 180 && (
            <button data-testid="turn-page" onClick={() => turnPage(page.id, 180)}
              title="Writes a turned working copy of this page; the original file is not changed. Regions are turned with the page.">Turn this page by 180°</button>
          )}
        </div>
      )}
      <div class="facsimile-body">
      <div
        class="viewer-wrap"
        ref={wrapRef}
        tabIndex={0}
        data-testid="viewer"
        onPointerDown={(e) => {
          const w = wrapRef.current;
          if (w && !w.contains(document.activeElement)) w.focus({ preventScroll: true });
          if (carryRef.current && e.button === 0) {
            placeCarry();
            e.preventDefault();
            e.stopPropagation();
          }
        }}
        onPointerMove={(e) => {
          if (carryRef.current) followCarry(e as any);
        }}
        onContextMenu={openContextMenu as any}
      >
        <div ref={host} class="osd" data-testid="osd" />
        {noteInput && (
          <div class="note-input" data-testid="note-input" data-mode={regionId ? "repitch" : "insert"} role="status">
            <strong>Note input</strong>
            <span data-testid="note-input-dur">{durationLabel(noteDur)}{noteDot ? " dotted" : ""}{noteAcc === "s" ? " sharp" : noteAcc === "f" ? " flat" : noteAcc === "n" ? " natural" : ""}</span>
            <span data-testid="note-input-mens">{PALETTE.find((p) => p.cls === noteMens)?.label || "Cut C"}</span>
            <span>{regionId ? "Changing the selected note" : "Inserting after the cursor"}</span>
            <span class="help" data-testid="note-input-help">A–G pitch, nearest the previous note. 3 semifusa, 4 fusa, 5 semiminim, 6 minim, 7 semibreve, 8 breve, 9 longa, ` maxima. 0 rest. . dot. − flat, = sharp, ' natural; press the same one again to remove it. T enters the time sign (Shift+T picks the next one). ↑↓ one staff step, Ctrl+↑↓ an octave. N or Esc leaves. H hides the boxes. Tab selects the next region.</span>
          </div>
        )}
        <svg
          ref={svgRef}
          class={`overlay tool-${tool}${carry ? " carrying" : ""}`}
          data-testid="overlay"
          data-image-scale={xf ? String(xf.s) : ""}
          data-image-oy={xf ? String(xf.oy) : ""}
          onPointerMove={onPointer as any}
          onPointerUp={onUp}
          onPointerLeave={() => { if (!carryRef.current) setHover(null); }}
          onPointerCancel={() => { setDrag(null); setCarry(null); setUnderlayLink(null); }}
          onContextMenu={openContextMenu as any}
        >
          {(tool === "draw" || tool === "add") && xf && page && !carry && (
            <rect class="capture" x="0" y="0" width="100%" height="100%" onPointerDown={startDraw as any} data-testid="draw-surface" />
          )}
          {carry && xf && page && (
            <rect
              class="capture carry-capture"
              x="0"
              y="0"
              width="100%"
              height="100%"
              data-testid="carry-surface"
              onPointerDown={((e: PointerEvent) => {
                if (e.button === 2) { setCarry(null); e.preventDefault(); e.stopPropagation(); return; }
                if (e.button !== 0) return;
                placeCarry();
                e.preventDefault();
                e.stopPropagation();
              }) as any}
              onPointerMove={followCarry as any}
            />
          )}
          {underlayLink && xf && page && (
            <rect class="capture" x="0" y="0" width="100%" height="100%" data-testid="underlay-reconnect"
              onPointerDown={((e: PointerEvent) => {
                if (e.button === 2) { setUnderlayLink(null); e.preventDefault(); return; }
                if (e.button !== 0 || !xf) return;
                const p = toImage(e);
                const notes = regionsRef.current.filter((r) => r.kind === "symbol" && (r.cls || "").startsWith("note."));
                let best: Region | null = null;
                let bestD = 1e9;
                for (const n of notes) {
                  const cx = n.x + n.w / 2, cy = n.y + n.h / 2;
                  const d = Math.hypot(p.x - cx, p.y - cy);
                  if (d < bestD) { bestD = d; best = n; }
                }
                const link = underlayLinkRef.current;
                setUnderlayLink(null);
                if (best && link && project) {
                  api("POST", `/api/p/${project.handle}/underlay/${link.syllableId}/reconnect`, { note_id: best.id })
                    .then(() => refresh()).catch(showError);
                }
                e.preventDefault();
              }) as any} />
          )}
          {xf && page && overlayLayers().map((layer) => {
            const ctx = {
              xf, page, regions, regionId, regionIds, tool, layout, reading, reviewShow, reviewClass,
              showStaves, showOverlay, showScoreOverlay, showUnderlay, underlay, syllableId, underlayLink,
              drag, carry, hover, paletteCls, alt, noteInput,
              noteCursor: null, newKind, onStartEdit: startEdit,
              onPickSyllable: (e: PointerEvent, syl: UnderlaySyllable) => {
                e.stopPropagation();
                e.preventDefault();
                if (e.button === 2) { setUnderlayLink(null); return; }
                if (e.button !== 0) return;
                setState({ syllableId: syl.id });
                setUnderlayLink({ syllableId: syl.id, x: syl.x + syl.w / 2, y: syl.y + syl.h / 2 });
              },
            };
            return <g key={layer.id}>{layer.id === "boxes" ? boxesLayer.draw(ctx) : layer.draw(ctx)}</g>;
          })}
          {noteInput && !regionId && xf && (() => {
            const c = cursorSpot();
            if (!c || !Number.isFinite(c.x)) return null;
            const x = xf.ox + c.x * xf.s;
            const y1 = xf.oy + c.top * xf.s;
            const y2 = xf.oy + c.bottom * xf.s;
            if (![x, y1, y2].every(Number.isFinite)) return null;
            const top = Math.min(y1, y2);
            return <rect class="note-cursor" data-testid="note-cursor" x={x - 1.5} y={top} width={3} height={Math.max(2, Math.abs(y2 - y1))} />;
          })()}
          {carry && xf && page && carry.region.kind === "symbol" && carry.region.cls && (() => {
            const cls = carry.region.cls || "";
            const cx = carry.box.x + carry.box.w / 2;
            const cy = carry.box.y + carry.box.h / 2;
            const st = staffAt(layout, cx, cy);
            const pos = typeof carry.placePos === "number" ? carry.placePos : (carry.region.pos ?? st?.pos ?? 4);
            const iy = st && typeof pos === "number" ? yForPos(st, pos) : cy;
            const sp = (st?.space ?? 20) * xf.s;
            const sx = xf.ox + cx * xf.s, sy = xf.oy + iy * xf.s;
            if (!(sp > 0.5) || !Number.isFinite(sx) || !Number.isFinite(sy)) return null;
            return (
              <g class="carry-ghost" data-testid="carry-ghost">
                <ShadowMark cls={cls} pos={pos} sp={sp} sx={sx} sy={sy} free={!st} ix={cx} iy={iy} stemCentered={true} fitClefToBox={true} />
              </g>
            );
          })()}
          {showOverlay && tool === "add" && !drag && !carry && (hoverRaw.current || hover) && xf && storesPlace(paletteCls) && (() => {
            const raw = hoverRaw.current || hover!;
            const cached = hoverFitRef.current;
            const fitted = cached && cached.x === raw.x && cached.y === raw.y && cached.alt === alt ? cached : null;
            if (!fitted) scheduleHoverFit();
            const place = fitted ? fitted.place : placeAt(paletteCls, raw.x, raw.y, layout, regions, { alt });
            if (!place.st || (!place.free && place.anchor == null)) return null;
            const sp = place.st.space * xf.s;
            const sx = xf.ox + place.x * xf.s, sy = xf.oy + place.y * xf.s;
            if (!(sp > 0.5) || !Number.isFinite(sx) || !Number.isFinite(sy)) return null;
            // Add-symbol uses the same stem drawing as Fair copy: the stem
            // sits on the middle of the head and starts at the corner it
            // points from. When ink fitting can tell the stem direction, use it.
            const stemUp = typeof fitted?.stemUp === "boolean" ? fitted.stemUp : ((place.anchor ?? place.st.pos) <= 4);
            const flagged = paletteCls === "note.fusa" || paletteCls === "note.semifusa" || paletteCls === "note.fusa.colored" || paletteCls === "note.semifusa.colored";
            return <ShadowMark cls={paletteCls} pos={place.anchor ?? place.st.pos} sp={sp} sx={sx} sy={sy} free={place.free} ix={place.x} iy={place.y} stemUp={stemUp} stemCentered={true} stemReach={flagged ? 3.4 : 3.0} fitClefToBox={true} />;
          })()}
          {showOverlay && (drag?.mode === "draw" || drag?.mode === "add") && xf && (() => {
            const s = S(drag.box);
            return <rect class="draft" x={s.x} y={s.y} width={s.w} height={s.h} style={{ stroke: KIND_COLOURS[drag.mode === "add" ? "symbol" : newKind] }} />;
          })()}
        </svg>
        {menu && <ContextMenu menu={menu} onClose={closeMenu} pane={wrapRef.current} />}
        {status && (
          <div class={`status${status.error ? " error" : ""}`} data-testid="facsimile-status">
            <p>{status.text}</p>
            {job && job.total > 0 && job.status === "running" && <progress max={job.total} value={job.done} />}
            {status.error && page && (
              <button onClick={() => { openKey.current = null; setStatus(null); setRetry((n) => n + 1); refresh(); }}>Try again</button>
            )}
          </div>
        )}
      </div>
      </div>
    </div>
  );
}
