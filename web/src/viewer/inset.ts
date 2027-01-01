// Pure geometry for the mini inset and for bringing a staff into view.
// These helpers do not talk to OpenSeadragon, so the placement tests can
// check them without opening a page viewer.
//
// Keyboard stepping and a Fair copy click share one follow routine. Sideways,
// stepping keeps the symbol inside the middle 60% of the view, while a click
// always centres on the symbol. Up and down, both follow the five-line staff
// rather than the pitch of one note.

export type ViewRect = { x: number; y: number; width: number; height: number };
export type ViewPoint = { x: number; y: number };

/** The active symbol may travel inside the middle 60% of the view before the page scrolls sideways. */
export const FOLLOW_MARGIN = 0.2;
export const FOLLOW_SECONDS = 0.25;

/**
 * Horizontal follow: recentre only when the point has left the middle 60% band.
 * Vertical follow is handled separately and is tied to the staff, not the note.
 * The manuscript view and the bottom staff pane both use this rule.
 */
export function recenterHorizontal(bounds: ViewRect, center: ViewPoint, point: ViewPoint): number | null {
  if (!(bounds.width > 0)) return null;
  const xOut = point.x < bounds.x + bounds.width * FOLLOW_MARGIN || point.x > bounds.x + bounds.width * (1 - FOLLOW_MARGIN);
  return xOut ? point.x : null;
}

/** The middle of a staff band, used when a click asks to centre that staff. */
export function staffCentreY(staffTop: number, staffBottom: number): number | null {
  if (!Number.isFinite(staffTop) || !Number.isFinite(staffBottom)) return null;
  return (Math.min(staffTop, staffBottom) + Math.max(staffTop, staffBottom)) / 2;
}

/** Keep a staff in view. Returns a new centre y, or null when the staff is already visible. */
export function staffVerticalTarget(bounds: ViewRect, center: ViewPoint, staffTop: number, staffBottom: number): number | null {
  if (!(bounds.height > 0)) return null;
  const pad = bounds.height * 0.08;
  const top = Math.min(staffTop, staffBottom);
  const bottom = Math.max(staffTop, staffBottom);
  if (top >= bounds.y + pad && bottom <= bounds.y + bounds.height - pad) return null;
  return staffCentreY(top, bottom);
}

/** True when the whole staff band sits inside the padded view. */
export function staffFullyVisible(bounds: ViewRect, staffTop: number, staffBottom: number): boolean {
  return staffVerticalTarget(bounds, { x: 0, y: 0 }, staffTop, staffBottom) == null;
}

/**
 * Where a fitted page sits inside the mini inset.
 * The inset is sized from the main viewer, so a portrait page is centred
 * with empty margins on the left and right.
 */
export function fittedPageInInset(navW: number, navH: number, imgW: number, imgH: number): { left: number; top: number; width: number; height: number } | null {
  if (!(navW > 0) || !(navH > 0) || !(imgW > 0) || !(imgH > 0)) return null;
  const imgAspect = imgW / imgH;
  const navAspect = navW / navH;
  if (navAspect > imgAspect) {
    const height = navH;
    const width = navH * imgAspect;
    return { left: (navW - width) / 2, top: 0, width, height };
  }
  const width = navW;
  const height = navW / imgAspect;
  return { left: 0, top: (navH - height) / 2, width, height };
}

/**
 * A click on the mini inset as a fraction of the page (0 = left or top edge,
 * 1 = right or bottom edge). A click in an empty margin goes to the nearest
 * page edge.
 */
export function insetClickOnPage(
  clickX: number,
  clickY: number,
  page: { left: number; top: number; width: number; height: number },
): { fx: number; fy: number } | null {
  if (!(page.width > 0) || !(page.height > 0)) return null;
  const fx = Math.min(1, Math.max(0, (clickX - page.left) / page.width));
  const fy = Math.min(1, Math.max(0, (clickY - page.top) / page.height));
  return { fx, fy };
}
