// Viewport helpers for the facsimile pane: zoom, pan, the mini inset, and
// following the active staff. The page image is shown with OpenSeadragon.
//
// Deep zoom goes to eight screen pixels per image pixel, so a single note
// head can fill the view. A click on the mini inset jumps the main view to
// that spot on the page, even near the left or right edge; a click in the
// empty margin beside the miniature page goes to the nearest page edge.
// The inset itself is never dragged. When the reader walks from symbol to
// symbol, the page follows sideways inside a middle band, and follows up
// or down only when the staff changes.
import OpenSeadragon from "openseadragon";

export type { ViewRect, ViewPoint } from "./inset";
export { fittedPageInInset, insetClickOnPage, staffVerticalTarget } from "./inset";
import { fittedPageInInset, insetClickOnPage, type ViewPoint, type ViewRect } from "./inset";
export type Xf = { ox: number; oy: number; s: number };

/** Deep zoom: eight screen pixels per image pixel. */
export const MAX_ZOOM_PIXEL_RATIO = 8;
/** The active symbol may travel inside the middle 60% of the view before the page scrolls sideways. */
export const FOLLOW_MARGIN = 0.2;
export const FOLLOW_SECONDS = 0.25;

export function wheelPixels(e: WheelEvent): { x: number; y: number } {
  let x = e.deltaX || 0, y = e.deltaY || 0;
  if (e.deltaMode === 1) { x *= 40; y *= 40; }
  else if (e.deltaMode === 2) { x *= 800; y *= 800; }
  return { x: Number.isFinite(x) ? x : 0, y: Number.isFinite(y) ? y : 0 };
}

export function clampZoom(vp: any, z: number): number {
  if (!Number.isFinite(z) || z <= 0) return vp.getZoom(true);
  try {
    const min = vp.getMinZoom();
    if (Number.isFinite(min)) z = Math.max(min, z);
  } catch { /* image not open yet */ }
  try {
    const max = vp.getMaxZoom();
    if (Number.isFinite(max) && max > 0) z = Math.min(max, z);
  } catch { /* image not open yet */ }
  return z;
}

/** Zoom about a pixel. Immediate, and the centre is set explicitly so the image does not slide. */
export function zoomAtPixel(v: any, pixelX: number, pixelY: number, deltaY: number) {
  const vp = v.viewport;
  if (!vp || !v.world?.getItemAt(0)) return;
  const oldZ = vp.getZoom(true);
  if (!(oldZ > 0)) return;
  const notches = Math.max(-6, Math.min(6, deltaY / 100));
  const z = clampZoom(vp, oldZ * Math.pow(1.2, -notches));
  if (!(z > 0) || Math.abs(z / oldZ - 1) < 1e-6) return;
  const ref = vp.pointFromPixel(new OpenSeadragon.Point(pixelX, pixelY), true);
  const c = vp.getCenter(true);
  const k = oldZ / z;
  const next = new OpenSeadragon.Point(ref.x - (ref.x - c.x) * k, ref.y - (ref.y - c.y) * k);
  vp.zoomTo(z, null, true);
  vp.panTo(next, true);
  vp.applyConstraints(true);
}

export function panByWheel(v: any, dx: number, dy: number) {
  const vp = v.viewport;
  if (!vp || !v.world?.getItemAt(0) || (dx === 0 && dy === 0)) return;
  vp.panBy(vp.deltaPointsFromPixels(new OpenSeadragon.Point(dx, dy), true), true);
  vp.applyConstraints(true);
}

export function clientPoint(e: Event): { x: number; y: number } | null {
  if ("clientX" in e && "clientY" in e) {
    const x = (e as MouseEvent).clientX;
    const y = (e as MouseEvent).clientY;
    if (typeof x === "number" && typeof y === "number" && Number.isFinite(x) && Number.isFinite(y)) return { x, y };
  }
  const touches = (e as TouchEvent).changedTouches || (e as TouchEvent).touches;
  const t = touches && touches[0];
  if (t && Number.isFinite(t.clientX) && Number.isFinite(t.clientY)) return { x: t.clientX, y: t.clientY };
  return null;
}

export function pointInElement(el: Element | null | undefined, x: number, y: number): boolean {
  if (!el) return false;
  const r = el.getBoundingClientRect();
  return r.width > 1 && r.height > 1 && x >= r.left && x < r.right && y >= r.top && y < r.bottom;
}

/**
 * Horizontal follow: recentre only when the point has left the middle 60% band.
 * Vertical follow is handled separately and is tied to the staff, not the note.
 */
export function recenterHorizontal(bounds: ViewRect, center: ViewPoint, point: ViewPoint): number | null {
  if (!(bounds.width > 0)) return null;
  const xOut = point.x < bounds.x + bounds.width * FOLLOW_MARGIN || point.x > bounds.x + bounds.width * (1 - FOLLOW_MARGIN);
  return xOut ? point.x : null;
}

/** Map a click on the mini inset to a point on the page image, then recentre the main view. */
export function jumpFromInset(v: any, clientX: number, clientY: number) {
  const nav = v?.navigator;
  const el = nav?.element as HTMLElement | undefined;
  if (!el || !v?.viewport || !v.world?.getItemAt(0)) return;
  const r = el.getBoundingClientRect();
  if (!(r.width > 1) || !(r.height > 1)) return;
  const item = v.world.getItemAt(0);
  const size = item.getContentSize();
  let page: { left: number; top: number; width: number; height: number } | null = null;
  // Prefer the inset's own viewport: it knows where the miniature page sits,
  // including the empty margins beside a portrait page.
  try {
    const navItem = nav.world?.getItemAt?.(0) || item;
    const bounds = navItem.getBounds?.();
    if (bounds && nav.viewport?.pixelFromPoint) {
      const tl = nav.viewport.pixelFromPoint(bounds.getTopLeft(), true);
      const br = nav.viewport.pixelFromPoint(bounds.getBottomRight(), true);
      const width = br.x - tl.x;
      const height = br.y - tl.y;
      if (width > 1 && height > 1) page = { left: r.left + tl.x, top: r.top + tl.y, width, height };
    }
  } catch {
    page = null;
  }
  if (!page) {
    const fitted = fittedPageInInset(r.width, r.height, size.x, size.y);
    if (!fitted) return;
    page = { left: r.left + fitted.left, top: r.top + fitted.top, width: fitted.width, height: fitted.height };
  }
  const hit = insetClickOnPage(clientX, clientY, page);
  if (!hit) return;
  const imgX = hit.fx * size.x;
  const imgY = hit.fy * size.y;
  const vpPoint = v.viewport.imageToViewportCoordinates(imgX, imgY);
  v.viewport.panTo(vpPoint, false);
  v.viewport.applyConstraints(true);
}

export function osdOptions(element: HTMLElement) {
  return {
    element,
    showNavigationControl: false,
    showNavigator: true,
    navigatorPosition: "BOTTOM_RIGHT",
    navigatorAutoFade: false,
    animationTime: 0.5,
    maxZoomPixelRatio: MAX_ZOOM_PIXEL_RATIO,
    visibilityRatio: 0.3,
    imageLoaderLimit: 8,
    timeout: 30000,
    preserveImageSizeOnResize: true,
    gestureSettingsMouse: { clickToZoom: false, dblClickToZoom: true, scrollToZoom: false },
    gestureSettingsTouch: { pinchRotate: false },
    gestureSettingsPen: { scrollToZoom: false },
    gestureSettingsUnknown: { scrollToZoom: false },
  };
}
