// Pointer and keyboard editing of boxes on the facsimile.
//
// Move and resize work in two ways. A normal drag still works: press, move,
// release. Xfig-style carry also works: click a box or one of its eight
// handles to pick it up, move the mouse, click again to set it down. Escape
// or a right-click cancels a carry and puts the box back.
import type { Region } from "../api";

export type Box = { x: number; y: number; w: number; h: number };

export type Drag =
  | { mode: "draw"; x0: number; y0: number; box: Box; alt: boolean }
  | { mode: "add"; x0: number; y0: number; box: Box; alt: boolean }
  | { mode: "move" | "resize"; region: Region; handle: string; px: number; py: number; box: Box; moved: boolean; setPos?: boolean; placePos?: number | null }
  | { mode: "rotate"; region: Region; rotate: number };

/** A syllable whose link has been picked up. The next click on a note reassigns it. */
export type UnderlayLink = {
  syllableId: string;
  x: number;
  y: number;
};

/** A box that has been picked up and is following the mouse until the next click. */
export type Carry = {
  region: Region;
  handle: string;
  grabX: number;
  grabY: number;
  origin: Box;
  box: Box;
  setPos?: boolean;
  placePos?: number | null;
};

export const HANDLES = ["nw", "n", "ne", "e", "se", "s", "sw", "w"];
export const MIN_SIZE = 2;
export const CYCLE_PX = 8;
export const NUDGE = 1;
export const NUDGE_FAR = 8;

export function clampBox(b: Box, page: { width: number; height: number }): Box {
  let { x, y, w, h } = b;
  w = Math.max(MIN_SIZE, Math.min(w, page.width));
  h = Math.max(MIN_SIZE, Math.min(h, page.height));
  x = Math.max(0, Math.min(x, page.width - w));
  y = Math.max(0, Math.min(y, page.height - h));
  return { x: Math.round(x), y: Math.round(y), w: Math.round(w), h: Math.round(h) };
}

export function boxArea(w: number, h: number): number {
  return Math.abs(w * h);
}

export function smallestFirst(a: { id: string; w: number; h: number }, b: { id: string; w: number; h: number }): number {
  const d = boxArea(a.w, a.h) - boxArea(b.w, b.h);
  if (d) return d;
  return a.id < b.id ? 1 : a.id > b.id ? -1 : 0;
}

export function largestFirst(a: { r: { id: string }; box: Box }, b: { r: { id: string }; box: Box }): number {
  return smallestFirst({ id: b.r.id, w: b.box.w, h: b.box.h }, { id: a.r.id, w: a.box.w, h: a.box.h });
}

export function boxContains(b: { x: number; y: number; w: number; h: number }, x: number, y: number): boolean {
  return x >= b.x && y >= b.y && x <= b.x + b.w && y <= b.y + b.h;
}

export function stackAtPoint<T extends { id: string; x: number; y: number; w: number; h: number }>(
  regions: T[], x: number, y: number, visible: (r: T) => boolean,
): T[] {
  return regions.filter((r) => r.w > 0 && r.h > 0 && visible(r) && boxContains(r, x, y)).sort(smallestFirst);
}

export function cycleStack<T extends { id: string }>(hits: T[], currentId: string | null, sameSpot: boolean): T | null {
  if (!hits.length) return null;
  if (sameSpot && currentId) {
    const i = hits.findIndex((h) => h.id === currentId);
    if (i >= 0) return hits[(i + 1) % hits.length];
  }
  return hits[0];
}

export function norm(deg: number) {
  return ((Math.round(deg * 100) / 100) % 360 + 360) % 360;
}

/** A machine-read symbol: a suggestion, or a box the reader found and the person accepted. */
export function machineRead(r: Region): boolean {
  if (r.kind !== "symbol") return false;
  if (r.status === "suggested") return true;
  const origin = r.origin || "";
  return !!origin && origin !== "user" && !origin.startsWith("user-");
}

export function applyResize(box: Box, handle: string, dx: number, dy: number, page: { width: number; height: number }): Box {
  let { x, y, w, h } = box;
  if (handle.includes("w")) {
    const nx = Math.min(x + w - MIN_SIZE, Math.max(0, x + dx));
    w += x - nx;
    x = nx;
  }
  if (handle.includes("e")) w = Math.max(MIN_SIZE, Math.min(page.width - x, w + dx));
  if (handle.includes("n")) {
    const ny = Math.min(y + h - MIN_SIZE, Math.max(0, y + dy));
    h += y - ny;
    y = ny;
  }
  if (handle.includes("s")) h = Math.max(MIN_SIZE, Math.min(page.height - y, h + dy));
  return clampBox({ x, y, w, h }, page);
}

export function nudgeBox(box: Box, dx: number, dy: number, page: { width: number; height: number }): Box {
  return clampBox({ x: box.x + dx, y: box.y + dy, w: box.w, h: box.h }, page);
}
