// Geometry of placement snap. Run through web/run-snap-test.mjs (one case name on argv).
import assert from "node:assert/strict";
import { chooseSpelling, nextSpelling, spellingsOf } from "./midi";
import { spell, spellLetter } from "./notenames";
import { clampMenu } from "./viewer/contextmenu";
import { fittedPageInInset, insetClickOnPage, staffVerticalTarget } from "./viewer/inset";
import { noteHead } from "./noteplace";
import { readingOrder, showSymbol } from "./review";
import { ledgerPositions, placeAt, snapX, staffAt, staffBandY, storesPlace } from "./snap";

const SPACE = 20;
const X0 = 50;
const TOP = 100;

function layout() {
  const lines = [];
  for (let i = 0; i < 5; i++) lines.push([[X0, TOP + i * SPACE], [1150, TOP + i * SPACE]]);
  return { staves: [{ lines, x0: X0, x1: 1150 }] };
}

function yOf(pos: number): number {
  return TOP + 4 * SPACE - (pos * SPACE) / 2;
}

function boxAt(x: number, pos: number, w = 20, h = 16) {
  const y = yOf(pos);
  return { id: "n", kind: "symbol", x: x - w / 2, y: y - h / 2, w, h };
}

const tests: Record<string, () => void> = {
  rest_high() {
    const p = placeAt("rest.minima", 200, yOf(12) + 3, layout(), [], {});
    assert.equal(p.snapped, true);
    assert.equal(p.pos, 12);
    assert.ok(Math.abs(p.y - yOf(12)) < 1e-6);
    assert.deepEqual(ledgerPositions(12), [10, 12]);
  },
  rest_low() {
    const p = placeAt("rest.longa.imperfecta", 220, yOf(-4) - 2, layout(), [], {});
    assert.equal(p.pos, -4);
    assert.ok(Math.abs(p.y - yOf(-4)) < 1e-6);
    assert.deepEqual(ledgerPositions(-4), [-2, -4]);
    assert.equal(p.pos, -4);
  },
  g_on_its_line() {
    // Just off the G line. Rounding to a staff step first used to jump a whole line away.
    const above = placeAt("clef.G", 100, yOf(2.6), layout(), [], {});
    assert.equal(above.pos, 2);
    assert.ok(Math.abs(above.y - yOf(2)) < 1e-6);
    const below = placeAt("clef.G", 110, yOf(1.4), layout(), [], {});
    assert.equal(below.pos, 2);
    assert.ok(Math.abs(below.y - yOf(2)) < 1e-6);
    // An exact space still goes to the line above. C and F do the same.
    const space = placeAt("clef.C", 120, yOf(5), layout(), [], {});
    assert.equal(space.pos, 6);
    const f = placeAt("clef.F", 130, yOf(3.2), layout(), [], {});
    assert.equal(f.pos, 4);
    const f4 = placeAt("clef.F", 140, yOf(6), layout(), [], {});
    assert.equal(f4.pos, 6);
  },
  clef_line() {
    const onLine = placeAt("clef.C", 80, yOf(6) + 2, layout(), [], {});
    assert.equal(onLine.pos, 6);
    assert.ok(Math.abs(onLine.y - yOf(6)) < 1e-6);
    // A click in the space (position 5) goes to the nearest line.
    const inSpace = placeAt("clef.F", 90, yOf(5), layout(), [], {});
    assert.equal(inSpace.pos, 6);
    assert.ok(Math.abs(inSpace.y - yOf(6)) < 1e-6);
    const g = placeAt("clef.G", 100, yOf(2), layout(), [], {});
    assert.equal(g.pos, 2);
  },
  g_clef_near_g_line() {
    // Clicks near the G line, including the spaces just above and below it,
    // must land on position 2. The G clef never stays on a space.
    for (const raw of [1.1, 1.4, 1.6, 2.0, 2.4, 2.6, 2.9]) {
      const p = placeAt("clef.G", 100, yOf(raw), layout(), [], {});
      assert.equal(p.pos, 2, "clef.G at raw " + raw);
      assert.ok(Math.abs(p.y - yOf(2)) < 1e-6);
    }
    const named = placeAt("clef.G2", 105, yOf(1.3), layout(), [], {});
    assert.equal(named.pos, 2);
    assert.ok(Math.abs(named.y - yOf(2)) < 1e-6);
    const spaceAbove = placeAt("clef.G", 108, yOf(3), layout(), [], {});
    assert.equal(spaceAbove.pos, 2);
    const spaceBelow = placeAt("clef.G", 112, yOf(1), layout(), [], {});
    assert.equal(spaceBelow.pos, 2);
  },
  custos_and_accidental() {
    const c = placeAt("custos", 140, yOf(3) + 1, layout(), [], {});
    assert.equal(c.pos, 3);
    assert.ok(Math.abs(c.y - yOf(3)) < 1e-6);
    const sharp = placeAt("accid.sharp", 160, yOf(1), layout(), [], {});
    assert.equal(sharp.pos, 1);
    const dot = placeAt("dot", 180, yOf(2) + 4, layout(), [], {});
    assert.equal(dot.pos, 2);
    const nat = placeAt("accid.natural", 190, yOf(7), layout(), [], {});
    assert.equal(nat.pos, 7);
    const ferm = placeAt("fermata", 210, yOf(8), layout(), [], {});
    assert.equal(ferm.pos, 8);
    const sig = placeAt("signum.congruentiae", 230, yOf(4), layout(), [], {});
    assert.equal(sig.pos, 4);
  },
  grid() {
    // Half a staff space is 10px, counted from the staff's left end (50).
    const p = placeAt("note.minima", 403, yOf(4), layout(), [], {});
    assert.equal(p.x, 400);
    assert.equal(p.pos, 4);
    const on = placeAt("rest.semibrevis", 410, yOf(0), layout(), [], {});
    assert.equal(on.x, 410);
  },
  snap_from_left_neighbour() {
    // Half a staff space is 10px. A neighbour at 415 is 5px off the staff-end
    // grid (staff left end is 50). A later click at 428 should land on 425,
    // a half-space tick from that neighbour, not on 430 from the staff end.
    assert.equal(snapX(428, SPACE, X0, [{ id: "n", x: 415 }]), 425);
    // The nearest neighbour to the left wins, even if another sits farther left.
    assert.equal(snapX(428, SPACE, X0, [{ id: "a", x: 400 }, { id: "b", x: 415 }]), 425);
    // A neighbour on the pointer still anchors the grid there.
    assert.equal(snapX(415, SPACE, X0, [{ id: "n", x: 415 }]), 415);
    // A neighbour to the right does not move the grid. 403 still rounds from x0.
    assert.equal(snapX(403, SPACE, X0, [{ id: "n", x: 415 }]), 400);
  },
  snap_falls_back_to_staff_end() {
    // No neighbour to the left: the grid still starts at the staff's left end.
    assert.equal(snapX(403, SPACE, X0, []), 400);
    assert.equal(snapX(403, SPACE, X0, null), 400);
    assert.equal(snapX(410, SPACE, X0, [{ id: "n", x: 430 }]), 410);
  },
  magnet() {
    const note = boxAt(415, 4);
    // 420 is on the grid, but 5px from the note's centre (reach is 0.4 * 20 = 8).
    const p = placeAt("rest.minima", 420, yOf(8), layout(), [note], {});
    assert.equal(p.x, 415);
    assert.equal(p.pos, 8);
    // Farther than the magnet: the grid wins. The grid now starts at the
    // note on the left (415), so 430 rounds to 435, not to the staff-end tick.
    const far = placeAt("dot", 430, yOf(4), layout(), [note], {});
    assert.equal(far.x, 435);
    // The symbol being moved does not snap to itself. 406 is 6px from its own
    // centre (400) and would lock there, but the grid point is 410.
    const self = placeAt("note.minima", 406, yOf(4), layout(), [{ id: "me", kind: "symbol", x: 390, y: yOf(4) - 8, w: 20, h: 16 }], { excludeId: "me" });
    assert.equal(self.x, 410);
  },
  alt_free() {
    const p = placeAt("rest.minima", 403, yOf(4) + 6, layout(), [boxAt(403, 4, 20, 16)], { alt: true });
    assert.equal(p.free, true);
    assert.equal(p.snapped, false);
    assert.equal(p.pos, null);
    assert.equal(p.x, 403);
    assert.equal(p.y, yOf(4) + 6);
  },
  mensur_on_middle_line() {
    const high = placeAt("mensur.C.slash", 180, yOf(8), layout(), [], {});
    assert.equal(high.snapped, true);
    assert.equal(high.pos, 4);
    assert.ok(Math.abs(high.y - yOf(4)) < 1e-6);
    const fig = placeAt("proport.3", 220, yOf(1), layout(), [], {});
    assert.equal(fig.pos, 4);
  },
  accidental_on_note_head() {
    const space = SPACE;
    const headY = yOf(2);
    // A stem-up note: the box is tall and its middle is not the head.
    const note = { x: 300, y: headY - 70, w: 22, h: 90, pos: null as number | null };
    const centre = note.y + note.h / 2;
    assert.ok(Math.abs(centre - headY) > space);
    const up = noteHead(note, { pos: 2, y: headY }, 6, yOf);
    assert.equal(up.pos, 2);
    assert.equal(up.y, headY);
    // A stored position wins over the measured one.
    const set = noteHead({ ...note, pos: 3 }, { pos: 2, y: headY }, 6, yOf);
    assert.equal(set.pos, 3);
    assert.equal(set.y, yOf(3));
    // Stem-down: the reading's head is at the top of the box.
    const downY = yOf(6);
    const down = noteHead({ x: 400, y: downY - 8, w: 22, h: 64, pos: null }, { pos: 6, y: downY }, 2, yOf);
    assert.equal(down.pos, 6);
    assert.equal(down.y, downY);
    assert.ok(Math.abs((downY - 8 + 32) - downY) > space / 2);
  },
  ligature_unchanged() {
    assert.equal(storesPlace("ligature.recta"), false);
    const p = placeAt("ligature.obliqua", 403, yOf(4) + 6, layout(), [boxAt(400, 4)], {});
    assert.equal(p.snapped, false);
    assert.equal(p.pos, null);
    assert.equal(p.x, 403);
    assert.equal(p.y, yOf(4) + 6);
  },
  note_names_and_review_order() {
    assert.equal(spell("c", 4, "s"), "C♯4");
    assert.equal(spell("b", 3, "f", "deutsch"), "b3");
    assert.equal(spell("b", 4, null, "deutsch"), "h4");
    assert.equal(spell("e", 4, "f", "nederlands"), "es4");
    assert.equal(spell("c", 4, "ss"), "C𝄪4");
    assert.equal(spell("b", 3, "ff"), "B𝄫3");
    assert.equal(spellLetter("b"), "B");
    assert.equal(spellLetter("b", "deutsch"), "h");
    assert.equal(spellLetter("e", "italiano"), "mi");
    const layoutNow = layout();
    const a = { id: "a", kind: "symbol", x: 100, y: yOf(4) - 8, w: 20, h: 16 };
    const b = { id: "b", kind: "symbol", x: 300, y: yOf(4) - 8, w: 20, h: 16 };
    const hi = { id: "hi", kind: "symbol", x: 80, y: yOf(4) - 220, w: 20, h: 16 };
    const order = readingOrder([b, hi, a] as any, layoutNow).map((r) => r.id);
    assert.deepEqual(order, ["hi", "a", "b"]);
    assert.equal(showSymbol({ kind: "symbol", status: "suggested", origin: "symbols-1" }, "unreviewed", ""), true);
    assert.equal(showSymbol({ kind: "symbol", status: "confirmed", origin: "symbols-1" }, "unreviewed", ""), false);
    assert.equal(showSymbol({ kind: "symbol", status: "confirmed", origin: "symbols-1", cls: "note.minima" }, "class", "note.minima"), true);
  },
  midi_spelling_and_menu() {
    const flatKey = chooseSpelling(63, { b: -1 }, { letter: "e", oct: 4, alter: 0 });
    assert.equal(flatKey?.letter, "e");
    assert.equal(flatKey?.alter, -1);
    const names = spellingsOf(67).map((s) => `${s.letter}${s.alter}:${s.oct}`);
    assert.ok(names.some((n) => n.startsWith("g0")));
    assert.ok(names.some((n) => n.startsWith("f2")));
    assert.ok(names.some((n) => n.startsWith("a-2")));
    const cycled = nextSpelling({ letter: "g", oct: 4, alter: 0 });
    assert.ok(cycled && !(cycled.letter === "g" && cycled.alter === 0));
    const placed = clampMenu(500, 40, 200, 120, { left: 360, top: 20, right: 900, bottom: 700 });
    assert.ok(placed.x >= 368 && placed.x + 200 <= 892);
    assert.ok(placed.y >= 28);
  },
  staff_band_from_any_step() {
    // A note on the top line used to make the follow band sit above the staff,
    // because snapY is the snapped height of that note, not the bottom line.
    const topNote = staffAt(layout(), 200, yOf(8));
    assert.ok(topNote);
    const band = staffBandY(topNote!);
    assert.ok(Math.abs(band.top - yOf(8)) < 1e-6);
    assert.ok(Math.abs(band.bottom - yOf(0)) < 1e-6);
    const mid = staffAt(layout(), 200, yOf(4));
    assert.ok(mid);
    const midBand = staffBandY(mid!);
    assert.ok(Math.abs(midBand.top - yOf(8)) < 1e-6);
    assert.ok(Math.abs(midBand.bottom - yOf(0)) < 1e-6);
    // The old formula (snapY - 4 spaces .. snapY) is the staff only on the bottom line.
    assert.ok(Math.abs((topNote!.snapY - topNote!.space * 4) - yOf(8)) > SPACE);
  },
  staff_follow_centres_the_real_band() {
    const view = { x: 0, y: 0, width: 1, height: 0.4 };
    const centre = { x: 0.5, y: 0.2 };
    // Staff sitting below the view: follow should aim at the staff middle.
    const y = staffVerticalTarget(view, centre, 0.7, 0.85);
    assert.ok(y != null && Math.abs(y - 0.775) < 1e-9);
    // Staff already fully in view: leave the centre alone.
    assert.equal(staffVerticalTarget(view, centre, 0.1, 0.25), null);
  },
  inset_click_uses_the_page_not_the_margins() {
    // Portrait page in a landscape inset: empty margins on left and right.
    const page = fittedPageInInset(200, 150, 1000, 2000);
    assert.ok(page);
    assert.ok(Math.abs(page!.width - 75) < 1e-6);
    assert.ok(Math.abs(page!.left - 62.5) < 1e-6);
    // Click on the left edge of the miniature page goes to the page's left edge.
    const left = insetClickOnPage(62.5, 75, page!);
    assert.ok(left && Math.abs(left.fx) < 1e-9);
    // The old mapping treated that click as a fraction of the whole inset.
    assert.ok(Math.abs(62.5 / 200 - 0.3125) < 1e-9);
    // Click in the empty left margin goes to the nearest page edge.
    const margin = insetClickOnPage(10, 75, page!);
    assert.ok(margin && margin.fx === 0);
    const right = insetClickOnPage(190, 75, page!);
    assert.ok(right && right.fx === 1);
    const mid = insetClickOnPage(100, 75, page!);
    assert.ok(mid && Math.abs(mid.fx - 0.5) < 1e-9);
  },
  bad_input() {
    assert.doesNotThrow(() => placeAt("note.minima", Number.NaN, Number.NaN, null, null));
    assert.doesNotThrow(() => placeAt("rest.minima", 10, 10, { staves: [{ lines: "no" }] } as any, [{ x: "bad" } as any]));
    const off = placeAt("dot", 10, 10, layout(), [], {});
    assert.equal(off.st, null);
    assert.equal(off.pos, null);
  },
};

const name = process.argv[2];
const fn = tests[name];
if (!fn) {
  console.error("unknown snap test: " + name);
  process.exit(2);
}
fn();
