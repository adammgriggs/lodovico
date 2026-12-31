// Best-fit on synthetic ink. Run through web/run-inkfit-test.mjs.
import assert from "node:assert/strict";
import { fitBlob, fitNotehead, noteFitWindow, noteheadScore, stableNotehead, stemFromInk, type InkImage } from "./inkfit";
import { cropPageInk, type PageInk } from "./pageink";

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
  const data = new Float32Array(img.width * img.height);
  for (let i = 0; i < data.length; i++) data[i] = Number(img.data[i]) || 0;
  return { width: img.width, height: img.height, data };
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
};

const name = process.argv[2];
const fn = tests[name];
if (!fn) {
  console.error("unknown inkfit test: " + name);
  process.exit(2);
}
fn();
