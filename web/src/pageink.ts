// Native-resolution page ink, in image pixels.
//
// Snapping looks at a small patch of the page around the click. The viewer
// used to download every full-size tile and keep the whole page as four
// bytes of darkness per pixel. A large scan then filled memory, and a very
// large one could exceed the browser canvas and silently turn ink snapping
// off.
//
// Now the viewer keeps only the tiles near the place being snapped, in a
// small cache, with one darkness byte per pixel. A crop that crosses a tile
// edge is stitched in the same order as a full-page drawing, so the snap
// sees the same ink.

import type { InkImage } from "./inkfit";

export type TileInfo = {
  key: string;
  width: number;
  height: number;
  tileSize: number;
  overlap: number;
  maxLevel: number;
};

export type PageInk = {
  width: number;
  height: number;
  /** Darkness 0 (paper) to 255 (ink), row-major, one byte per image pixel. */
  data: ArrayLike<number>;
};

/** One decoded full-resolution tile, already turned into darkness bytes. */
export type TileInk = {
  tx: number;
  ty: number;
  /** Page-image x of the tile's left edge, including the overlap. */
  x0: number;
  /** Page-image y of the tile's top edge, including the overlap. */
  y0: number;
  width: number;
  height: number;
  data: Uint8Array;
};

/** Tiles kept for the open page. Old tiles drop out when the cache is full. */
export type InkStore = {
  pageId: string;
  handle: string;
  info: TileInfo;
  tiles: Map<string, TileInk>;
  loading: Map<string, Promise<void>>;
  recent: string[];
};

const CACHE_TILES = 12;

function tileKey(tx: number, ty: number): string {
  return tx + "_" + ty;
}

/** Darkness from an RGBA buffer: 0 paper, 255 ink, one byte per pixel. */
export function darknessFromRgba(pix: ArrayLike<number>, n: number): Uint8Array {
  const data = new Uint8Array(n);
  for (let i = 0; i < n; i++) {
    const r = pix[i * 4] ?? 0;
    const g = pix[i * 4 + 1] ?? 0;
    const b = pix[i * 4 + 2] ?? 0;
    data[i] = Math.round(255 - (r + g + b) / 3);
  }
  return data;
}

function ink01(v: unknown): number {
  return typeof v === "number" && Number.isFinite(v) ? v / 255 : 0;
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
    for (let x = 0; x < w; x++) data[dst + x] = ink01(page.data[src + x]);
  }
  return { img: { width: w, height: h, data }, ox, oy };
}

/** How many tiles cover the full-resolution page. */
export function tileGrid(info: TileInfo): { cols: number; rows: number } {
  const tile = info.tileSize;
  if (!(tile > 0) || !(info.width > 0) || !(info.height > 0)) return { cols: 0, rows: 0 };
  return { cols: Math.ceil(info.width / tile), rows: Math.ceil(info.height / tile) };
}

/** Where one tile sits on the page, including the one-pixel overlap. */
export function tileBox(info: TileInfo, tx: number, ty: number): { x0: number; y0: number; width: number; height: number } {
  const tile = info.tileSize;
  const overlap = info.overlap;
  const x0 = Math.max(0, tx * tile - overlap);
  const y0 = Math.max(0, ty * tile - overlap);
  const x1 = Math.min(info.width, (tx + 1) * tile + overlap);
  const y1 = Math.min(info.height, (ty + 1) * tile + overlap);
  return { x0, y0, width: Math.max(0, x1 - x0), height: Math.max(0, y1 - y0) };
}

/** Tiles that touch a rectangle, in the same paint order as a full-page stitch. */
export function tilesCovering(info: TileInfo, x0: number, y0: number, x1: number, y1: number): { tx: number; ty: number }[] {
  const { cols, rows } = tileGrid(info);
  const out: { tx: number; ty: number }[] = [];
  for (let ty = 0; ty < rows; ty++) {
    for (let tx = 0; tx < cols; tx++) {
      const box = tileBox(info, tx, ty);
      if (box.x0 < x1 && box.x0 + box.width > x0 && box.y0 < y1 && box.y0 + box.height > y0) {
        out.push({ tx, ty });
      }
    }
  }
  return out;
}

function cropRect(width: number, height: number, imgX: number, imgY: number, radius: number) {
  if (!(width > 0) || !(height > 0) || !(radius > 1)) return null;
  if (!Number.isFinite(imgX) || !Number.isFinite(imgY)) return null;
  const ox = Math.max(0, Math.floor(imgX - radius));
  const oy = Math.max(0, Math.floor(imgY - radius));
  const x1 = Math.min(width, Math.ceil(imgX + radius));
  const y1 = Math.min(height, Math.ceil(imgY + radius));
  const w = x1 - ox;
  const h = y1 - oy;
  if (w < 2 || h < 2) return null;
  return { ox, oy, w, h };
}

/**
 * Build a crop from cached tiles. Later tiles overwrite the overlap, matching
 * a full-page drawing. Returns null when a needed tile is not in the cache.
 */
export function cropFromTiles(
  info: TileInfo,
  tiles: Map<string, TileInk> | TileInk[],
  imgX: number,
  imgY: number,
  radius: number,
): { img: InkImage; ox: number; oy: number } | null {
  const rect = cropRect(info.width, info.height, imgX, imgY, radius);
  if (!rect) return null;
  const { ox, oy, w, h } = rect;
  const needed = tilesCovering(info, ox, oy, ox + w, oy + h);
  if (!needed.length) return null;
  const lookup = (tx: number, ty: number): TileInk | undefined => {
    if (Array.isArray(tiles)) return tiles.find((t) => t.tx === tx && t.ty === ty);
    return tiles.get(tileKey(tx, ty));
  };
  const darkness = new Uint8Array(w * h);
  for (const { tx, ty } of needed) {
    const tile = lookup(tx, ty);
    if (!tile) return null;
    const xA = Math.max(ox, tile.x0);
    const yA = Math.max(oy, tile.y0);
    const xB = Math.min(ox + w, tile.x0 + tile.width);
    const yB = Math.min(oy + h, tile.y0 + tile.height);
    for (let y = yA; y < yB; y++) {
      const src = (y - tile.y0) * tile.width + (xA - tile.x0);
      const dst = (y - oy) * w + (xA - ox);
      for (let x = 0; x < xB - xA; x++) darkness[dst + x] = tile.data[src + x] ?? 0;
    }
  }
  const data = new Float32Array(w * h);
  for (let i = 0; i < data.length; i++) data[i] = darkness[i] / 255;
  return { img: { width: w, height: h, data }, ox, oy };
}

export function openInkStore(pageId: string, handle: string, info: TileInfo): InkStore {
  return { pageId, handle, info, tiles: new Map(), loading: new Map(), recent: [] };
}

/** Keep a decoded tile, and drop the oldest one when the cache is full. */
export function rememberTile(store: InkStore, tile: TileInk): void {
  const key = tileKey(tile.tx, tile.ty);
  store.tiles.set(key, tile);
  store.recent = store.recent.filter((k) => k !== key);
  store.recent.push(key);
  while (store.recent.length > CACHE_TILES) {
    const old = store.recent.shift();
    if (old) store.tiles.delete(old);
  }
}

async function decodeTile(store: InkStore, tx: number, ty: number): Promise<void> {
  const { info, handle } = store;
  const box = tileBox(info, tx, ty);
  if (!(box.width > 0) || !(box.height > 0)) return;
  const res = await fetch(`/api/p/${handle}/tiles/${info.key}/${info.maxLevel}/${tx}_${ty}.jpg`, { credentials: "same-origin" });
  if (!res.ok) return;
  const blob = await res.blob();
  const bmp = await createImageBitmap(blob);
  const canvas = document.createElement("canvas");
  canvas.width = bmp.width;
  canvas.height = bmp.height;
  const ctx = canvas.getContext("2d", { willReadFrequently: true });
  if (!ctx) {
    bmp.close();
    return;
  }
  ctx.drawImage(bmp, 0, 0);
  bmp.close();
  const pix = ctx.getImageData(0, 0, canvas.width, canvas.height).data;
  rememberTile(store, {
    tx, ty, x0: box.x0, y0: box.y0, width: canvas.width, height: canvas.height,
    data: darknessFromRgba(pix, canvas.width * canvas.height),
  });
}

/** Fetch one tile unless it is already cached or already on its way. */
export function loadTileInk(store: InkStore, tx: number, ty: number): Promise<void> {
  const key = tileKey(tx, ty);
  if (store.tiles.has(key)) return Promise.resolve();
  const pending = store.loading.get(key);
  if (pending) return pending;
  const job = decodeTile(store, tx, ty).catch(() => undefined).finally(() => {
    store.loading.delete(key);
  });
  store.loading.set(key, job);
  return job;
}

/** Start fetching the tiles that a snap around this point will need. */
export function prefetchInk(store: InkStore, imgX: number, imgY: number, radius: number): Promise<void> {
  const rect = cropRect(store.info.width, store.info.height, imgX, imgY, radius);
  if (!rect) return Promise.resolve();
  const jobs = tilesCovering(store.info, rect.ox, rect.oy, rect.ox + rect.w, rect.oy + rect.h)
    .map(({ tx, ty }) => loadTileInk(store, tx, ty));
  return Promise.all(jobs).then(() => undefined);
}

/** Crop from the cache. Missing tiles are left for prefetchInk to fetch. */
export function cropStoreInk(
  store: InkStore,
  imgX: number,
  imgY: number,
  radius: number,
): { img: InkImage; ox: number; oy: number } | null {
  return cropFromTiles(store.info, store.tiles, imgX, imgY, radius);
}
