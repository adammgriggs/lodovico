// Geometry of placement snap. Run through web/run-snap-test.mjs (one case name on argv).
import assert from "node:assert/strict";
import { chooseSpelling, nextSpelling, spellingsOf } from "./midi";
import { spell, spellLetter } from "./notenames";
import { clampMenu } from "./viewer/contextmenu";
import { fittedPageInInset, insetClickOnPage, staffVerticalTarget } from "./viewer/inset";
import { noteHead } from "./noteplace";
import { readingOrder, showSymbol } from "./review";
import { allSymbolAnchors, symbolAnchor } from "./anchors";
import { ledgerPositions, moveNoteBox, moveRestBox, nearestRestPos, placeAt, staffAt, staffBandY, staffForRest, stepRestPos, storesPlace, validRestPositions } from "./snap";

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
    // A minim rest clicked far above the staff sits on the top line, its highest allowed place.
    const p = placeAt("rest.minima", 200, yOf(12) + 3, layout(), [], {});
    assert.equal(p.snapped, true);
    assert.equal(p.pos, 8);
    assert.ok(Math.abs(p.y - yOf(8)) < 1e-6);
    // A breve rest hangs from a line, so its highest place stays the fourth line.
    assert.equal(placeAt("rest.brevis", 200, yOf(12) + 3, layout(), [], {}).pos, 6);
    // Notes can still be placed above the staff, with ledger lines.
    assert.equal(placeAt("note.minima", 200, yOf(12) + 3, layout(), [], {}).pos, 12);
    assert.deepEqual(ledgerPositions(12), [10, 12]);
  },
  rest_low() {
    const p = placeAt("rest.longa.imperfecta", 220, yOf(-4) - 2, layout(), [], {});
    assert.equal(p.pos, 2);
    assert.ok(Math.abs(p.y - yOf(2)) < 1e-6);
    assert.equal(placeAt("note.minima", 220, yOf(-4) - 2, layout(), [], {}).pos, -4);
    assert.deepEqual(ledgerPositions(-4), [-2, -4]);
  },
  rests_only_use_allowed_lines() {
    const expected: Record<string, number[]> = {
      "rest.semibrevis": [2, 4, 6, 8],
      "rest.minima": [0, 2, 4, 6, 8],
      "rest.semiminima": [0, 2, 4, 6, 8],
      "rest.fusa": [0, 2, 4, 6, 8],
      "rest.semifusa": [0, 2, 4, 6, 8],
      "rest.brevis": [0, 2, 4, 6],
      "rest.longa.imperfecta": [2, 4, 6],
      "rest.longa.perfecta": [2, 4, 6],
      "rest.maxima": [2, 4],
    };
    for (const [cls, allowed] of Object.entries(expected)) {
      assert.deepEqual(validRestPositions(cls), allowed, cls);
      const offered = new Set<number>();
      // Sweep across and beyond the staff. Every preview and click must land
      // on one of the listed positions, and every listed position is reachable.
      for (let pos = -4; pos <= 12; pos += 0.25) {
        // The click is the rest's visual centre, not its hanging line.
        const clickY = yOf(pos) + symbolAnchor(cls).clickDy * SPACE;
        const p = placeAt(cls, 220, clickY, layout(), [], { alt: true });
        assert.ok(p.pos != null && allowed.includes(p.pos), cls + " at " + pos + ": " + p.pos);
        assert.equal(p.anchor, p.pos);
        offered.add(p.pos!);
        const nearest = Math.min(...allowed.map((a) => Math.abs(a - pos)));
        assert.ok(Math.abs(Math.abs(p.pos! - pos) - nearest) < 1e-6, cls + " nearest at " + pos);
      }
      assert.deepEqual([...offered].sort((a, b) => a - b), allowed, cls);

      // An older saved rest between lines moves to the nearest allowed line.
      // Moving it keeps the existing distance between its box and its drawing.
      const box = { x: 210, y: yOf(3) - 12, w: 10, h: 16 };
      const saved = { ...box };
      const moved = moveRestBox(cls, box, 3, 15, 0, layout());
      assert.ok(moved);
      assert.equal(moved!.pos, 4);
      assert.equal(moved!.box.x, 225);
      assert.equal(moved!.box.y, yOf(4) - 12);
      assert.deepEqual(box, saved);

      assert.equal(stepRestPos(cls, 3, 1), 4);
      for (let i = 0; i < allowed.length; i++) {
        assert.equal(stepRestPos(cls, allowed[i], 1), allowed[Math.min(i + 1, allowed.length - 1)]);
        assert.equal(stepRestPos(cls, allowed[i], -1), allowed[Math.max(i - 1, 0)]);
      }
    }
    assert.deepEqual(validRestPositions("note.minima"), []);
    assert.equal(nearestRestPos("note.minima", 3), null);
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
  breve_snaps_as_reliably_as_a_semibreve() {
    // A click on the middle line snaps both values to that line.
    const breve = placeAt("note.brevis", 200, yOf(4) + 2, layout(), [], {});
    const semi = placeAt("note.semibrevis", 200, yOf(4) + 2, layout(), [], {});
    assert.equal(breve.snapped, true);
    assert.equal(breve.pos, 4);
    assert.equal(semi.pos, 4);
    assert.ok(Math.abs(breve.y - yOf(4)) < 1e-6);
    // A reader box whose middle sits a little below the head used to snap
    // the middle, so the breve landed in the space under the line.
    const box = { x: 190, y: yOf(4) - 10, w: 16, h: 30 };
    const moved = moveNoteBox(box, 4, 12, 0, layout());
    assert.ok(moved);
    assert.equal(moved!.pos, 4);
    assert.ok(Math.abs(moved!.y - yOf(4)) < 1e-6);
    // The same small downward nudge of a semibreve stays on the line too.
    const semiBox = { x: 240, y: yOf(4) - 8, w: 16, h: 16 };
    const semiMoved = moveNoteBox(semiBox, 4, 12, 0, layout());
    assert.ok(semiMoved);
    assert.equal(semiMoved!.pos, 4);
  },
  flat_bowl_lands_on_the_hovered_step() {
    for (const cls of ["accid.flat", "accid.sharp", "accid.natural"]) {
      for (const p of [2, 3, 4, 5, 6]) {
        const placed = placeAt(cls, 200, yOf(p), layout(), [], {});
        assert.equal(placed.pos, p, cls + " at " + p);
        assert.ok(Math.abs(placed.y - yOf(p)) < 1e-6);
      }
    }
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
  keeps_click_x() {
    const p = placeAt("note.minima", 403, yOf(4), layout(), [], {});
    assert.equal(p.x, 403);
    assert.equal(p.pos, 4);
    const on = placeAt("rest.semibrevis", 410, yOf(0), layout(), [], {});
    assert.equal(on.x, 410);
  },
  alt_keeps_x_and_snaps_y() {
    const p = placeAt("note.minima", 403, yOf(4) + 6, layout(), [boxAt(403, 4, 20, 16)], { alt: true });
    assert.equal(p.free, true);
    assert.equal(p.snapped, true);
    assert.equal(p.pos, 3);
    assert.equal(p.x, 403);
    assert.ok(Math.abs(p.y - yOf(3)) < 1e-6);
    const rest = placeAt("rest.minima", 403, yOf(4) + symbolAnchor("rest.minima").clickDy * SPACE, layout(), [], { alt: true });
    assert.equal(rest.pos, 4);
    assert.equal(rest.x, 403);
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
  rest_carry_snaps_firmly_to_its_own_lines() {
    // A minim rest sits on a line. A small carry stays on that line.
    const box = { x: 210, y: yOf(4) - 16, w: 10, h: 20 };
    const stayed = moveRestBox("rest.minima", box, 4, 8, yOf(4.4) - yOf(4), layout());
    assert.ok(stayed);
    assert.equal(stayed!.pos, 4);
    assert.ok(Math.abs((stayed!.box.y + 16) - yOf(4)) < 1e-6);
    // Past the midpoint it jumps to the next allowed line, as a note jumps to the next step.
    const jumped = moveRestBox("rest.minima", box, 4, 8, yOf(5.1) - yOf(4), layout());
    assert.ok(jumped);
    assert.equal(jumped!.pos, 6);
    // A breve rest cannot sit on the top line, so a high carry stops at line 6.
    const breve = moveRestBox("rest.brevis", box, 4, 0, yOf(8) - yOf(4), layout());
    assert.ok(breve);
    assert.equal(breve!.pos, 6);
    // Semiminima, fusa and semifusa may sit on every line, including the top.
    for (const cls of ["rest.semiminima", "rest.fusa", "rest.semifusa"]) {
      const high = moveRestBox(cls, box, 4, 0, yOf(8) - yOf(4), layout());
      assert.ok(high, cls);
      assert.equal(high!.pos, 8, cls);
    }
  },
  rest_capture_is_at_least_as_wide_as_a_note() {
    // Notes snap while the point is within 6 staff spaces of the staff middle.
    const far = yOf(4) + 6 * SPACE;
    assert.ok(staffAt(layout(), 200, far));
    assert.equal(staffAt(layout(), 200, far + 1), null);
    // A rest still finds that same staff, and a little farther as well.
    assert.ok(staffForRest(layout(), 200, far, far));
    assert.ok(staffForRest(layout(), 200, far + SPACE, far + SPACE));
    const box = { x: 195, y: far - 10, w: 10, h: 20 };
    const moved = moveRestBox("rest.minima", box, 0, 0, 0, layout());
    assert.ok(moved);
    assert.ok(validRestPositions("rest.minima").includes(moved!.pos));
  },
  placement_anchors() {
    const rows = allSymbolAnchors();
    assert.ok(rows.length >= 50);
    const byCls = Object.fromEntries(rows.map((r) => [r.cls, r]));
    assert.equal(byCls["clef.G"].origin, "G-line curl");
    assert.equal(byCls["clef.G"].clickDy, 0);
    assert.equal(byCls["note.semibrevis"].origin, "head centre");
    assert.equal(byCls["note.minima.colored"].origin, "head centre");
    assert.equal(byCls["rest.semiminima"].origin, "standing line");
    assert.ok(byCls["rest.semiminima"].clickDy < 0);
    assert.equal(byCls["rest.brevis"].origin, "hanging line");
    assert.equal(byCls["accid.natural"].origin, "staff step");
    assert.equal(byCls["proport.3"].origin, "middle of the staff");
    // Clicking the visual centre of a semiminim rest on the middle line lands
    // that rest on the middle line, with the drawing origin on that line.
    const clickY = yOf(4) + byCls["rest.semiminima"].clickDy * SPACE;
    const placed = placeAt("rest.semiminima", 200, clickY, layout(), [], {});
    assert.equal(placed.pos, 4);
    assert.ok(Math.abs(placed.y - yOf(4)) < 1e-6);
    const g = placeAt("clef.G", 200, yOf(2), layout(), [], {});
    assert.equal(g.pos, 2);
    const head = placeAt("note.minima", 200, yOf(5), layout(), [], {});
    assert.equal(head.pos, 5);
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
