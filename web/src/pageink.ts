// Native-resolution page ink, in image pixels.
//
// The facsimile viewer draws the page at the current zoom, so its canvas is
// in screen pixels. Best-fit has to look at the page itself. This module
// crops a darkness patch from a full-page buffer whose width and height are
// the page image size.

import type { InkImage } from "./inkfit";

export type PageInk = {
  width: number;
  height: number;
  /** Darkness 0 (paper) to 1 (ink), row-major, one value per image pixel. */
  data: ArrayLike<number>;
};

/** Darkness from an RGBA buffer, 0 paper to 1 ink. */
export function darknessFromRgba(pix: ArrayLike<number>, n: number): Float32Array {
  const data = new Float32Array(n);
  for (let i = 0; i < n; i++) {
    const r = pix[i * 4] ?? 0;
    const g = pix[i * 4 + 1] ?? 0;
    const b = pix[i * 4 + 2] ?? 0;
    data[i] = 1 - (r + g + b) / (3 * 255);
  }
  return data;
}

/**
 * Copy a square of the page around an image point. The crop origin is in
 * image pixels, so a later fit that adds ox/oy lands back on the page.
 */
export function cropPageInk(
  page: PageInk,
  imgX: number,
  imgY: number,
  radius: number,
): { img: InkImage; ox: number; oy: number } | null {
  if (!(page.width > 0) || !(page.height > 0) || !(radius > 1)) return null;
  if (!Number.isFinite(imgX) || !Number.isFinite(imgY)) return null;
  const ox = Math.max(0, Math.floor(imgX - radius));
  const oy = Math.max(0, Math.floor(imgY - radius));
  const x1 = Math.min(page.width, Math.ceil(imgX + radius));
  const y1 = Math.min(page.height, Math.ceil(imgY + radius));
  const w = x1 - ox;
  const h = y1 - oy;
  if (w < 2 || h < 2) return null;
  const data = new Float32Array(w * h);
  for (let y = 0; y < h; y++) {
    const src = (oy + y) * page.width + ox;
    const dst = y * w;
    for (let x = 0; x < w; x++) {
      const v = page.data[src + x];
      data[dst + x] = typeof v === "number" && Number.isFinite(v) ? v : 0;
    }
  }
  return { img: { width: w, height: h, data }, ox, oy };
}
