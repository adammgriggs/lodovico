// Best-fit on synthetic ink. Run through web/run-inkfit-test.mjs.
import assert from "node:assert/strict";
import { fitBlob, fitNotehead, noteFitWindow, noteheadScore, stableNotehead, stemFromInk, type InkImage } from "./inkfit";
import { cropFromTiles, cropPageInk, darknessFromRgba, rememberTile, tileBox, tilesCovering, openInkStore, type PageInk, type TileInfo, type TileInk } from "./pageink";

function blank(w: number, h: number): InkImage {
  return { width: w, height: h, data: new Float64Array(w * h) };
}

function paintEllipse(img: InkImage, cx: number, cy: number, rx: number, ry: number) {
  const data = img.data as Float64Array;
  for (let y = 0; y < img.height; y++) {
    for (let x = 0; x < img.width; x++) {
      const dx = (x - cx) / rx, dy = (y - cy) / ry;
      if (dx * dx + dy * dy <= 1) data[y * img.width + x] = 1;
    }
  }
}

function paintRect(img: InkImage, x0: number, y0: number, x1: number, y1: number) {
  const data = img.data as Float64Array;
  for (let y = Math.max(0, y0); y <= Math.min(img.height - 1, y1); y++) {
    for (let x = Math.max(0, x0); x <= Math.min(img.width - 1, x1); x++) {
      data[y * img.width + x] = 1;
    }
  }
}

function paintStaff(img: InkImage, ys: number[], thickness = 2) {
  for (const y of ys) paintRect(img, 0, y - Math.floor(thickness / 2), img.width - 1, y + Math.floor(thickness / 2));
}

function pageFrom(img: InkImage): PageInk {
  const data = new Uint8Array(img.width * img.height);
  for (let i = 0; i < data.length; i++) data[i] = Math.round((Number(img.data[i]) || 0) * 255);
  return { width: img.width, height: img.height, data };
}

/** Paint a page where each pixel's darkness is unique enough to spot a stitch error. */
function markedPage(w: number, h: number): PageInk {
  const data = new Uint8Array(w * h);
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) data[y * w + x] = (x * 3 + y * 5) & 255;
  }
  return { width: w, height: h, data };
}

function tilesFromPage(page: PageInk, info: TileInfo): TileInk[] {
  const { cols, rows } = { cols: Math.ceil(page.width / info.tileSize), rows: Math.ceil(page.height / info.tileSize) };
  const tiles: TileInk[] = [];
  for (let ty = 0; ty < rows; ty++) {
    for (let tx = 0; tx < cols; tx++) {
      const box = tileBox(info, tx, ty);
      const data = new Uint8Array(box.width * box.height);
      for (let y = 0; y < box.height; y++) {
        for (let x = 0; x < box.width; x++) {
          data[y * box.width + x] = Number(page.data[(box.y0 + y) * page.width + box.x0 + x]) || 0;
        }
      }
      tiles.push({ tx, ty, x0: box.x0, y0: box.y0, width: box.width, height: box.height, data });
    }
  }
  return tiles;
}

const SPACE = 20;
const LINES = [20, 40, 60, 80, 100];

const tests: Record<string, () => void> = {
  notehead_moves_onto_the_ink() {
    const img = blank(80, 80);
    paintEllipse(img, 40, 42, 12, 9);
    const fit = fitNotehead(img, 36, 40, SPACE);
    assert.equal(fit.found, true);
    assert.ok(Math.abs(fit.x - 40) <= 1);
    assert.ok(Math.abs(fit.y - 42) <= 1);
  },
  stem_does_not_pull_the_head() {
    const img = blank(80, 100);
    paintEllipse(img, 40, 50, 12, 9);
    paintRect(img, 39, 10, 41, 40);
    const fit = fitNotehead(img, 40, 48, SPACE);
    assert.equal(fit.found, true);
    assert.ok(Math.abs(fit.y - 50) <= 2);
  },
  no_ink_keeps_the_click() {
    const img = blank(40, 40);
    const fit = fitNotehead(img, 20, 20, SPACE);
    assert.equal(fit.found, false);
    assert.equal(fit.x, 20);
    assert.equal(fit.y, 20);
  },
  stem_up_when_ink_is_above() {
    const img = blank(60, 100);
    paintEllipse(img, 30, 60, 12, 9);
    paintRect(img, 29, 10, 31, 50);
    assert.equal(stemFromInk(img, 30, 60, SPACE), true);
  },
  stem_down_when_ink_is_below() {
    const img = blank(60, 120);
    paintEllipse(img, 30, 40, 12, 9);
    paintRect(img, 29, 50, 31, 100);
    assert.equal(stemFromInk(img, 30, 40, SPACE), false);
  },
  blob_centres_on_the_ink() {
    const img = blank(60, 60);
    paintRect(img, 22, 18, 30, 34);
    const fit = fitBlob(img, 20, 20, 12, 12, 16, 16);
    assert.equal(fit.found, true);
    assert.ok(Math.abs(fit.x - 26) <= 2);
    assert.ok(Math.abs(fit.y - 26) <= 2);
  },
  score_is_higher_on_the_head() {
    const img = blank(80, 80);
    paintEllipse(img, 40, 40, 12, 9);
    assert.ok(noteheadScore(img, 40, 40, SPACE) > noteheadScore(img, 30, 40, SPACE));
  },
  head_on_a_staff_line() {
    const img = blank(140, 140);
    paintStaff(img, LINES);
    paintEllipse(img, 70, 60, 12, 9);
    const fit = fitNotehead(img, 66, 58, SPACE, { lineYs: LINES });
    assert.equal(fit.found, true);
    assert.ok(Math.abs(fit.x - 70) <= 1);
    assert.ok(Math.abs(fit.y - 60) <= 1);
  },
  head_in_a_space() {
    const img = blank(140, 140);
    paintStaff(img, LINES);
    paintEllipse(img, 70, 70, 12, 9);
    const fit = fitNotehead(img, 74, 68, SPACE, { lineYs: LINES });
    assert.equal(fit.found, true);
    assert.ok(Math.abs(fit.x - 70) <= 1);
    assert.ok(Math.abs(fit.y - 70) <= 1);
  },
  fusa_flag_does_not_pull_the_head() {
    const img = blank(140, 160);
    paintStaff(img, LINES);
    paintEllipse(img, 70, 70, 12, 9);
    paintRect(img, 69, 20, 71, 61);
    paintRect(img, 71, 20, 86, 28);
    const fit = fitNotehead(img, 68, 72, SPACE, { lineYs: LINES });
    assert.equal(fit.found, true);
    assert.ok(Math.abs(fit.x - 70) <= 1);
    assert.ok(Math.abs(fit.y - 70) <= 1);
    assert.equal(stemFromInk(img, fit.x, fit.y, SPACE), true);
  },
  image_crop_finds_the_head_at_page_coords() {
    const pageImg = blank(200, 180);
    paintStaff(pageImg, [40, 60, 80, 100, 120]);
    paintEllipse(pageImg, 110, 80, 12, 9);
    const page = pageFrom(pageImg);
    const clickX = 106, clickY = 78;
    const sampled = cropPageInk(page, clickX, clickY, 80);
    assert.ok(sampled);
    const fit = fitNotehead(sampled!.img, clickX - sampled!.ox, clickY - sampled!.oy, SPACE, {
      lineYs: [40, 60, 80, 100, 120].map((y) => y - sampled!.oy),
    });
    assert.equal(fit.found, true);
    assert.ok(Math.abs(fit.x + sampled!.ox - 110) <= 1);
    assert.ok(Math.abs(fit.y + sampled!.oy - 80) <= 1);
  },
  breve_head_stays_on_its_middle() {
    const img = blank(140, 140);
    paintStaff(img, LINES);
    // A filled breve is a tall rectangle. The diamond window used to lock
    // onto the top or bottom rim and pull the snap onto the next space.
    paintRect(img, 60, 48, 80, 72);
    const fit = fitNotehead(img, 70, 60, SPACE, { lineYs: LINES, ...noteFitWindow("note.brevis") });
    assert.equal(fit.found, true);
    assert.ok(Math.abs(fit.y - 60) <= 2);
  },
  darkness_is_one_byte_per_pixel() {
    const pix = new Uint8ClampedArray([
      255, 255, 255, 255,
      0, 0, 0, 255,
      255, 0, 0, 255,
    ]);
    const data = darknessFromRgba(pix, 3);
    assert.equal(data.BYTES_PER_ELEMENT, 1);
    assert.equal(data.length, 3);
    assert.equal(data[0], 0);
    assert.equal(data[1], 255);
    assert.equal(data[2], 170);
  },
  crop_near_a_tile_edge_matches_the_full_page() {
    const page = markedPage(120, 90);
    const info: TileInfo = { key: "t", width: 120, height: 90, tileSize: 40, overlap: 1, maxLevel: 1 };
    const tiles = tilesFromPage(page, info);
    // A click on the join of four tiles. The crop must match a full-page crop,
    // including the overlapping pixels that later tiles overwrite.
    const clickX = 40, clickY = 40, radius = 12;
    const full = cropPageInk(page, clickX, clickY, radius);
    const tiled = cropFromTiles(info, tiles, clickX, clickY, radius);
    assert.ok(full && tiled);
    assert.equal(tiled!.ox, full!.ox);
    assert.equal(tiled!.oy, full!.oy);
    assert.equal(tiled!.img.width, full!.img.width);
    assert.equal(tiled!.img.height, full!.img.height);
    for (let i = 0; i < full!.img.data.length; i++) {
      assert.equal(tiled!.img.data[i], full!.img.data[i], "pixel " + i);
    }
    const fitFull = fitNotehead(full!.img, clickX - full!.ox, clickY - full!.oy, SPACE);
    const fitTiled = fitNotehead(tiled!.img, clickX - tiled!.ox, clickY - tiled!.oy, SPACE);
    assert.equal(fitTiled.found, fitFull.found);
    assert.equal(fitTiled.x, fitFull.x);
    assert.equal(fitTiled.y, fitFull.y);
  },
  crop_asks_only_for_nearby_tiles() {
    const info: TileInfo = { key: "t", width: 400, height: 400, tileSize: 40, overlap: 1, maxLevel: 1 };
    const near = tilesCovering(info, 10, 10, 30, 30);
    assert.ok(near.length >= 1 && near.length <= 4);
    assert.ok(near.every((t) => t.tx <= 1 && t.ty <= 1));
    const far = tilesCovering(info, 300, 300, 320, 320);
    assert.ok(far.every((t) => t.tx >= 6 && t.ty >= 6));
    const page = markedPage(400, 400);
    const tiles = tilesFromPage(page, info);
    const store = openInkStore("p1", "h", info);
    for (const tile of tiles) rememberTile(store, tile);
    // The cache keeps a small number of tiles, not the whole page.
    assert.ok(store.tiles.size <= 12);
    assert.ok(store.tiles.size < tiles.length);
  },
  hover_keeps_the_last_head_until_the_cursor_moves() {
    const first = { x: 40, y: 42, found: true, score: 0.6 };
    const held = stableNotehead(
      { x: 40, y: 42, score: 0.6, clickX: 36, clickY: 40, found: true },
      { x: 48, y: 42, found: true, score: 0.62 },
      37,
      40,
      SPACE,
    );
    assert.equal(held.x, first.x);
    const moved = stableNotehead(
      { x: 40, y: 42, score: 0.6, clickX: 36, clickY: 40, found: true },
      { x: 48, y: 42, found: true, score: 0.62 },
      36 + 0.4 * SPACE,
      40,
      SPACE,
    );
    assert.equal(moved.x, 48);
    const better = stableNotehead(
      { x: 40, y: 42, score: 0.5, clickX: 36, clickY: 40, found: true },
      { x: 41, y: 42, found: true, score: 0.7 },
      36.5,
      40,
      SPACE,
    );
    assert.equal(better.x, 41);
  },
  rest_placed_off_the_ink_snaps_on() {
    const img = blank(140, 140);
    paintStaff(img, LINES);
    // A short rest stroke in the third space, then a click 0.9 spaces to the right.
    paintRect(img, 68, 66, 72, 78);
    const fit = fitBlob(img, 70 + 0.9 * SPACE, 72, 0.4 * SPACE, 0.4 * SPACE, 1.0 * SPACE, 0.15 * SPACE, { lineYs: LINES, space: SPACE });
    assert.equal(fit.found, true);
    assert.ok(Math.abs(fit.x - 70) <= 3);
    assert.ok(Math.abs(fit.y - 72) <= 4);
  },
  stemmed_note_placed_off_the_ink_snaps_on() {
    const img = blank(140, 140);
    paintStaff(img, LINES);
    paintEllipse(img, 70, 70, 12, 9);
    paintRect(img, 80, 20, 82, 70);
    const fit = fitNotehead(img, 70 + 0.9 * SPACE, 70, SPACE, { lineYs: LINES });
    assert.equal(fit.found, true);
    assert.ok(Math.abs(fit.x - 70) <= 2);
    assert.ok(Math.abs(fit.y - 70) <= 2);
  },
  rest_moved_off_the_ink_snaps_on() {
    const img = blank(140, 140);
    paintStaff(img, LINES);
    paintRect(img, 68, 66, 72, 78);
    const fit = fitBlob(img, 70 - 0.9 * SPACE, 72, 0.4 * SPACE, 0.4 * SPACE, 1.0 * SPACE, 0.15 * SPACE, { lineYs: LINES, space: SPACE });
    assert.equal(fit.found, true);
    assert.ok(Math.abs(fit.x - 70) <= 3);
  },
  stemmed_note_moved_off_the_ink_snaps_on() {
    const img = blank(140, 140);
    paintStaff(img, LINES);
    paintEllipse(img, 70, 70, 12, 9);
    paintRect(img, 80, 20, 82, 70);
    const fit = fitNotehead(img, 70, 70 + 0.9 * SPACE, SPACE, { lineYs: LINES });
    assert.equal(fit.found, true);
    assert.ok(Math.abs(fit.x - 70) <= 2);
    assert.ok(Math.abs(fit.y - 70) <= 2);
  },
};

const name = process.argv[2];
const fn = tests[name];
if (!fn) {
  console.error("unknown inkfit test: " + name);
  process.exit(2);
}
fn();
