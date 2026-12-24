// Checks for the bottom staff pane: which symbols it shows, rest places,
// editorial accidentals, Fair copy stems, spacing of dots and accidentals,
// the glyph-set default, and the sideways follow.
import assert from "node:assert/strict";
import { PARMESAN } from "./glyphs/parmesan";
import { chooseGlyphSet, DEFAULT_GLYPH_SET, glyphOutlines, glyphSetName, registerGlyphSet, usesParmesanGlyphs } from "./glyphs/set";
import {
  collectStaffLine,
  fictaLiftForMark,
  fictaShiftForMark,
  isBarLine,
  isConfirmed,
  STAFF_DOT_STEP,
  STAFF_FICTA_LIFT,
  STAFF_PANE_SP,
  STAFF_PANE_TITLE,
  STAFF_PRINTED_ACCIDENTAL_STEP,
  staffFollowScroll,
  STAFF_STEP,
  storedStaffPos,
} from "./staff";
import { FOLLOW_MARGIN, recenterHorizontal } from "./viewer/inset";
import { FAIR_COPY_STEM, noteStemOriginY, noteStemTipY, noteStemX } from "./viewer/overlays";

const SPACE = 20;
const X0 = 50;
const TOP = 100;

function layout() {
  const lines = [];
  for (let i = 0; i < 5; i++) lines.push([[X0, TOP + i * SPACE], [1150, TOP + i * SPACE]]);
  return {
    version: "1", width: 1200, height: 400, skew_deg: 0, staff_space: SPACE,
    staves: [{ lines, x0: X0, x1: 1150, spacing: SPACE, confidence: 1 }],
    systems: [[0]], warnings: [],
  };
}

function yOf(pos: number): number {
  return TOP + 4 * SPACE - (pos * SPACE) / 2;
}

function region(id: string, cls: string, x: number, pos: number, extra: Record<string, unknown> = {}) {
  const y = yOf(pos);
  return {
    id, page_id: "p1", kind: "symbol", cls, x: x - 10, y: y - 8, w: 20, h: 16, rotate: 0, label: "",
    status: "confirmed", pos, ...extra,
  };
}

const tests: Record<string, () => void> = {
  title_is_staff_in_one_place() {
    assert.equal(STAFF_PANE_TITLE, "Fair copy");
  },
  spacing_stays_equal_and_tighter_than_engraved() {
    // A slim Petrucci head is 1.108 staff spaces wide. The step must leave a
    // gap, and it must stay tighter than the LilyPond sample at about 2.3.
    assert.equal(STAFF_STEP, 1.7);
    assert.ok(STAFF_STEP > 1.108);
    assert.ok(STAFF_STEP < 2.3);
  },
  glyph_set_defaults_to_parmesan() {
    assert.equal(DEFAULT_GLYPH_SET, "parmesan");
    assert.equal(glyphSetName(), "parmesan");
    assert.equal(usesParmesanGlyphs(), true);
    assert.equal(glyphOutlines(), PARMESAN);
  },
  staff_pane_draws_a_registered_second_set() {
    const trial = {
      "noteheads.s1petrucci": { d: "M0 0 L1 0 L1 1 Z", width: 1, x: 0, y: 0, w: 1, h: 1 },
    };
    registerGlyphSet("trial", trial);
    chooseGlyphSet("trial");
    try {
      const drawn = glyphOutlines();
      assert.equal(glyphSetName(), "trial");
      assert.equal(drawn, trial);
      assert.equal(drawn["noteheads.s1petrucci"].d, "M0 0 L1 0 L1 1 Z");
      assert.notEqual(drawn, PARMESAN);
    } finally {
      chooseGlyphSet(DEFAULT_GLYPH_SET);
    }
  },
  confirmed_means_not_suggested() {
    assert.equal(isConfirmed({ status: "confirmed" }), true);
    assert.equal(isConfirmed({ status: "suggested" }), false);
    assert.equal(isBarLine("barLine"), true);
    assert.equal(isBarLine("note.minima"), false);
  },
  rest_keeps_stored_staff_position() {
    const high = region("r1", "rest.minima", 120, 7);
    const low = region("r2", "rest.longa", 180, 1);
    assert.equal(storedStaffPos(high as any, layout() as any), 7);
    assert.equal(storedStaffPos(low as any, layout() as any), 1);
    const line = collectStaffLine({
      pageIds: ["p1"], pageId: "p1", regionId: "r2", lastStaff: null,
      regions: [region("c", "clef.C", 70, 4), high, low] as any,
      layouts: { p1: layout() as any },
      readings: { p1: { page: "p1", staves: 1, symbols: {
        c: { staff: 1, pos: 4, clef: { shape: "C", pos: 4 } },
        r1: { staff: 1, pos: 7 },
        r2: { staff: 1, pos: 1 },
      }, flags: [] } },
    });
    const rests = line.marks.filter((m) => m.cls.startsWith("rest."));
    assert.equal(rests[0].pos, 7);
    assert.equal(rests[1].pos, 1);
  },
  stops_at_the_current_symbol_and_skips_bar_lines() {
    const regions = [
      region("c", "clef.C", 70, 4),
      region("n1", "note.semibrevis", 120, 4),
      region("bar", "barLine", 150, 4),
      region("n2", "note.minima", 180, 5),
      region("n3", "note.minima", 220, 3, { status: "suggested" }),
      region("n4", "note.minima", 260, 2),
    ];
    const line = collectStaffLine({
      pieces: [{ id: "pc", name: "Kyrie", pages: ["p1"] }],
      pageIds: ["p1"], pageId: "p1", regionId: "n2", lastStaff: null,
      regions: regions as any,
      layouts: { p1: layout() as any },
      readings: { p1: { page: "p1", staves: 1, symbols: {
        c: { staff: 1, pos: 4, clef: { shape: "C", pos: 4 } },
        n1: { staff: 1, pos: 4 },
        bar: { staff: 1, pos: 4 },
        n2: { staff: 1, pos: 5 },
        n3: { staff: 1, pos: 3 },
        n4: { staff: 1, pos: 2 },
      }, flags: [] } },
    });
    const ids = line.marks.filter((m) => !m.carried).map((m) => m.id);
    assert.deepEqual(ids, ["c", "n1", "n2"]);
    assert.equal(line.marks.some((m) => m.cls === "barLine"), false);
    assert.equal(line.pieceName, "Kyrie");
  },
  nothing_selected_shows_last_staff_of_the_page() {
    const line = collectStaffLine({
      pageIds: ["p1"], pageId: "p1", regionId: null, lastStaff: { pageId: "p1", staff: 0 },
      regions: [
        region("c", "clef.C", 70, 4),
        region("n1", "note.semibrevis", 120, 4),
        region("n2", "note.minima", 180, 6, { status: "suggested" }),
      ] as any,
      layouts: { p1: layout() as any },
      readings: { p1: { page: "p1", staves: 1, symbols: {
        c: { staff: 1, pos: 4, clef: { shape: "C", pos: 4 } },
        n1: { staff: 1, pos: 4 },
        n2: { staff: 1, pos: 6 },
      }, flags: [] } },
    });
    const ids = line.marks.filter((m) => !m.carried).map((m) => m.id);
    assert.deepEqual(ids, ["c", "n1"]);
  },
  nothing_selected_shows_every_confirmed_symbol_on_the_staff() {
    const line = collectStaffLine({
      pageIds: ["p1"], pageId: "p1", regionId: null, lastStaff: { pageId: "p1", staff: 0 },
      regions: [
        region("c", "clef.C", 70, 4),
        region("n1", "note.semibrevis", 120, 4),
        region("n2", "note.minima", 160, 5),
        region("r1", "rest.minima", 200, 7),
        region("n3", "note.minima", 240, 3),
        region("n4", "note.fusa", 280, 2, { status: "suggested" }),
        region("n5", "note.semiminima", 320, 6),
      ] as any,
      layouts: { p1: layout() as any },
      readings: { p1: { page: "p1", staves: 1, symbols: {
        c: { staff: 1, pos: 4, clef: { shape: "C", pos: 4 } },
        n1: { staff: 1, pos: 4 },
        n2: { staff: 1, pos: 5 },
        r1: { staff: 1, pos: 7 },
        n3: { staff: 1, pos: 3 },
        n4: { staff: 1, pos: 2 },
        n5: { staff: 1, pos: 6 },
      }, flags: [] } },
    });
    const ids = line.marks.filter((m) => !m.carried).map((m) => m.id);
    assert.deepEqual(ids, ["c", "n1", "n2", "r1", "n3", "n5"]);
  },
  editorial_accidental_is_marked_above_the_note() {
    const line = collectStaffLine({
      pageIds: ["p1"], pageId: "p1", regionId: "n1", lastStaff: null,
      regions: [
        region("c", "clef.C", 70, 4),
        region("ed", "accid.sharp", 100, 4, { intent: "emendation" }),
        region("n1", "note.minima", 130, 4, { intent: "emendation" }),
      ] as any,
      layouts: { p1: layout() as any },
      readings: { p1: { page: "p1", staves: 1, symbols: {
        c: { staff: 1, pos: 4, clef: { shape: "C", pos: 4 } },
        ed: { staff: 1, pos: 4, role: "source", editorial: true, note: "n1" },
        n1: { staff: 1, pos: 4, pname: "f", oct: 4, accid: null, accid_ges: "s", editorial: true },
      }, flags: [] } },
    });
    assert.equal(line.marks.some((m) => m.id === "ed"), false);
    const note = line.marks.find((m) => m.id === "n1");
    assert.equal(note?.editorialAbove, "s");
  },
  printed_accidental_stays_beside_the_note() {
    const line = collectStaffLine({
      pageIds: ["p1"], pageId: "p1", regionId: "n1", lastStaff: null,
      regions: [
        region("c", "clef.C", 70, 4),
        region("sh", "accid.sharp", 100, 4),
        region("n1", "note.minima", 130, 4),
      ] as any,
      layouts: { p1: layout() as any },
      readings: { p1: { page: "p1", staves: 1, symbols: {
        c: { staff: 1, pos: 4, clef: { shape: "C", pos: 4 } },
        sh: { staff: 1, pos: 4, role: "source", note: "n1" },
        n1: { staff: 1, pos: 4, pname: "f", oct: 4, accid: "s", accid_ges: "s" },
      }, flags: [] } },
    });
    assert.equal(line.marks.some((m) => m.id === "sh"), true);
    const note = line.marks.find((m) => m.id === "n1");
    assert.equal(note?.editorialAbove || null, null);
  },
  fair_copy_stem_is_centred_on_the_head() {
    const headW = 1.108 * 10;
    assert.equal(noteStemX(true, headW, true), 0);
    assert.equal(noteStemX(false, headW, true), 0);
    // The overlay and the Palette still put the stem to one side.
    assert.equal(noteStemX(true, headW, false), headW * 0.42);
    assert.equal(noteStemX(false, headW, false), -headW * 0.42);
  },
  fair_copy_stem_starts_at_the_diamond_corner() {
    const halfH = 0.768 * 10;
    const sp = 10;
    // Fair copy: up from the top corner, down from the bottom corner.
    assert.equal(noteStemOriginY(true, halfH, true), -halfH);
    assert.equal(noteStemOriginY(false, halfH, true), halfH);
    // The stem stays centred on the head.
    assert.equal(noteStemX(true, 1.108 * sp, true), 0);
    assert.equal(noteStemX(false, 1.108 * sp, true), 0);
    // The visible stem from the corner is as long as the old stem from the centre.
    const upOrigin = noteStemOriginY(true, halfH, true);
    const downOrigin = noteStemOriginY(false, halfH, true);
    const upTip = noteStemTipY(true, sp, upOrigin, true);
    const downTip = noteStemTipY(false, sp, downOrigin, true);
    assert.equal(upOrigin - upTip, FAIR_COPY_STEM * sp);
    assert.equal(downTip - downOrigin, FAIR_COPY_STEM * sp);
    assert.ok(upOrigin - upTip >= sp * 2.3 - halfH);
    assert.ok(downTip - downOrigin >= sp * 2.3 - halfH);
    // Overlay and Palette still start at the centre and keep the old tip.
    assert.equal(noteStemOriginY(true, halfH, false), 0);
    assert.equal(noteStemOriginY(false, halfH, false), 0);
    assert.equal(noteStemTipY(true, sp, 0, false), -sp * 2.3);
    assert.equal(noteStemTipY(false, sp, 0, false), sp * 2.3);
  },
  dot_and_printed_accidental_sit_closer_to_their_notes() {
    const line = collectStaffLine({
      pageIds: ["p1"], pageId: "p1", regionId: "n3", lastStaff: null,
      regions: [
        region("c", "clef.C", 70, 4),
        region("n1", "note.semibrevis", 120, 4),
        region("d1", "dot", 145, 5),
        region("n2", "note.minima", 180, 4),
        region("sh", "accid.sharp", 210, 4),
        region("n3", "note.minima", 240, 5),
      ] as any,
      layouts: { p1: layout() as any },
      readings: { p1: { page: "p1", staves: 1, symbols: {
        c: { staff: 1, pos: 4, clef: { shape: "C", pos: 4 } },
        n1: { staff: 1, pos: 4 },
        d1: { staff: 1, pos: 5 },
        n2: { staff: 1, pos: 4 },
        sh: { staff: 1, pos: 4, role: "source", note: "n3" },
        n3: { staff: 1, pos: 5, pname: "g", oct: 4, accid: "s", accid_ges: "s" },
      }, flags: [] } },
    });
    const n1 = line.marks.find((m) => m.id === "n1")!;
    const d1 = line.marks.find((m) => m.id === "d1")!;
    const n2 = line.marks.find((m) => m.id === "n2")!;
    const sh = line.marks.find((m) => m.id === "sh")!;
    const n3 = line.marks.find((m) => m.id === "n3")!;
    const clef = line.marks.find((m) => m.id === "c")!;
    assert.equal(d1.x - n1.x, STAFF_DOT_STEP * STAFF_PANE_SP);
    assert.ok(d1.x - n1.x < STAFF_STEP * STAFF_PANE_SP);
    assert.equal(n3.x - sh.x, STAFF_PRINTED_ACCIDENTAL_STEP * STAFF_PANE_SP);
    assert.ok(n3.x - sh.x < STAFF_STEP * STAFF_PANE_SP);
    // Ordinary notes, the gap after a dot, and the clef keep their old steps.
    assert.equal(n1.x - clef.x, 2.4 * STAFF_PANE_SP);
    assert.equal(n2.x - d1.x, STAFF_STEP * STAFF_PANE_SP);
    assert.equal(sh.x - n2.x, STAFF_STEP * STAFF_PANE_SP);
  },
  key_signature_accidental_keeps_its_spacing() {
    const line = collectStaffLine({
      pageIds: ["p1"], pageId: "p1", regionId: "n1", lastStaff: null,
      regions: [
        region("c", "clef.C", 70, 4),
        region("ks", "accid.flat", 100, 8),
        region("n1", "note.minima", 140, 4),
      ] as any,
      layouts: { p1: layout() as any },
      readings: { p1: { page: "p1", staves: 1, symbols: {
        c: { staff: 1, pos: 4, clef: { shape: "C", pos: 4 } },
        ks: { staff: 1, pos: 8, role: "signature", pname: "b" },
        n1: { staff: 1, pos: 4 },
      }, flags: [] } },
    });
    const ks = line.marks.find((m) => m.id === "ks")!;
    const n1 = line.marks.find((m) => m.id === "n1")!;
    assert.equal(n1.x - ks.x, STAFF_STEP * STAFF_PANE_SP);
  },
  ficta_accidental_sits_closer_to_its_note() {
    // The old drawing lifted the sign by 2.4 staff spaces.
    assert.equal(STAFF_FICTA_LIFT, 1.5);
    assert.ok(STAFF_FICTA_LIFT < 2.4);
    assert.equal(fictaLiftForMark("note.semibrevis", 4), 1.5);
    assert.equal(fictaLiftForMark("note.minima", 6, false), 1.5);
    // A note with no upward stem keeps the sign centred. An upward stem
    // moves the sign aside so it does not touch the stem.
    assert.equal(fictaShiftForMark("note.semibrevis", 4), 0);
    assert.equal(fictaShiftForMark("note.minima", 6, false), 0);
    assert.ok(fictaShiftForMark("note.minima", 4, true) > 0);
    const line = collectStaffLine({
      pageIds: ["p1"], pageId: "p1", regionId: "n1", lastStaff: null,
      regions: [
        region("c", "clef.C", 70, 4),
        region("ed", "accid.sharp", 100, 4, { intent: "emendation" }),
        region("n1", "note.semibrevis", 130, 4, { intent: "emendation" }),
      ] as any,
      layouts: { p1: layout() as any },
      readings: { p1: { page: "p1", staves: 1, symbols: {
        c: { staff: 1, pos: 4, clef: { shape: "C", pos: 4 } },
        ed: { staff: 1, pos: 4, role: "source", editorial: true, note: "n1" },
        n1: { staff: 1, pos: 4, pname: "f", oct: 4, accid: null, accid_ges: "s", editorial: true },
      }, flags: [] } },
    });
    const note = line.marks.find((m) => m.id === "n1");
    assert.equal(note?.editorialAbove, "s");
    assert.equal(fictaLiftForMark(note!.cls, note!.pos, note!.stemUp), STAFF_FICTA_LIFT);
  },
  middle_line_note_keeps_a_downward_source_stem() {
    const head = yOf(4);
    const down = {
      id: "n1", page_id: "p1", kind: "symbol", cls: "note.minima",
      x: 120, y: head - 8, w: 20, h: 48, rotate: 0, label: "",
      status: "confirmed", pos: 4,
    };
    const line = collectStaffLine({
      pageIds: ["p1"], pageId: "p1", regionId: "n1", lastStaff: null,
      regions: [
        region("c", "clef.C", 70, 4),
        down,
      ] as any,
      layouts: { p1: layout() as any },
      readings: { p1: { page: "p1", staves: 1, symbols: {
        c: { staff: 1, pos: 4, clef: { shape: "C", pos: 4 } },
        n1: { staff: 1, pos: 4, y: head },
      }, flags: [] } },
    });
    const note = line.marks.find((m) => m.id === "n1");
    assert.equal(note?.pos, 4);
    assert.equal(note?.stemUp, false);
  },
  follow_reuses_the_manuscript_middle_band() {
    assert.equal(FOLLOW_MARGIN, 0.2);
    const bounds = { x: 0, y: 0, width: 100, height: 10 };
    const center = { x: 50, y: 5 };
    assert.equal(recenterHorizontal(bounds, center, { x: 50, y: 5 }), null);
    assert.equal(recenterHorizontal(bounds, center, { x: 10, y: 5 }), 10);
    assert.equal(staffFollowScroll(0, 100, 50), null);
    assert.equal(staffFollowScroll(0, 100, 10), 10 - 50);
    assert.equal(staffFollowScroll(0, 100, 90), 90 - 50);
  },
};

const name = process.argv[2];
const fn = tests[name];
if (!fn) {
  console.error("unknown staff test: " + name);
  process.exit(2);
}
fn();
