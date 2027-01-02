// Checks for the bottom staff pane: which symbols it shows, rest places,
// editorial accidentals, Fair copy stems, spacing of dots and accidentals,
// the glyph-set default, the sideways follow, the omission of repeated clefs
// and key signatures, the omission of custos signs, and that Fair copy keeps
// drawing confirmed symbols after the one now selected.
import assert from "node:assert/strict";
import { PARMESAN } from "./glyphs/parmesan";
import { chooseGlyphSet, DEFAULT_GLYPH_SET, glyphOutlines, glyphSetName, registerGlyphSet, usesParmesanGlyphs } from "./glyphs/set";
import {
  collectStaffLine,
  fictaAccidentalTransform,
  isBarLine,
  isCustos,
  isConfirmed,
  STAFF_CLEF_NOTE_STEP,
  STAFF_CLEF_SIG_STEP,
  STAFF_AFTER_DOT_STEP,
  STAFF_DOT_STEP,
  STAFF_FICTA_CLEARANCE,
  fictaLiftStaffSpaces,
  STAFF_PANE_SP,
  STAFF_PANE_TITLE,
  STAFF_PRINTED_ACCIDENTAL_STEP,
  STAFF_SIG_GAP,
  staffFollowScroll,
  staffPaneSvgHeight,
  staffPaneTopRoom,
  STAFF_STEP,
  STAFF_TIME_BEFORE_STEP,
  STAFF_TIME_STEP,
  storedStaffPos,
} from "./staff";
import { boxExtents } from "./palette";
import { FOLLOW_MARGIN, recenterHorizontal, staffCentreY, staffFullyVisible, staffVerticalTarget } from "./viewer/inset";
import {
  FAIR_COPY_STEM,
  OVERLAY_STEM_REACH_SP,
  OVERLAY_STEM_WIDTH_SP,
  STEM_HEAD_TUCK_SP,
  noteStemOriginY,
  noteStemTipY,
  noteStemX,
} from "./viewer/overlays";

const SPACE = 20;
const X0 = 50;
const TOP = 100;

function staffLines(top: number) {
  const lines = [];
  for (let i = 0; i < 5; i++) lines.push([[X0, top + i * SPACE], [1150, top + i * SPACE]]);
  return { lines, x0: X0, x1: 1150, spacing: SPACE, confidence: 1 };
}

function layout() {
  return {
    version: "1", width: 1200, height: 400, skew_deg: 0, staff_space: SPACE,
    staves: [staffLines(TOP)],
    systems: [[0]], warnings: [],
  };
}

function twoStaffLayout() {
  return {
    version: "1", width: 1200, height: 700, skew_deg: 0, staff_space: SPACE,
    staves: [staffLines(TOP), staffLines(TOP + 10 * SPACE)],
    systems: [[0, 1]], warnings: [],
  };
}

function threeStaffLayout() {
  return {
    version: "1", width: 1200, height: 900, skew_deg: 0, staff_space: SPACE,
    staves: [staffLines(TOP), staffLines(TOP + 10 * SPACE), staffLines(TOP + 20 * SPACE)],
    systems: [[0, 1, 2]], warnings: [],
  };
}

function yOf(pos: number, staff = 0): number {
  const top = TOP + staff * 10 * SPACE;
  return top + 4 * SPACE - (pos * SPACE) / 2;
}

function region(id: string, cls: string, x: number, pos: number, extra: Record<string, unknown> = {}) {
  return regionOnStaff(id, cls, x, pos, 0, extra);
}

function regionOnStaff(id: string, cls: string, x: number, pos: number, staff: number, extra: Record<string, unknown> = {}) {
  const y = yOf(pos, staff);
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
    assert.equal(isBarLine("repeat.sign"), true);
    assert.equal(isBarLine("note.minima"), false);
    assert.equal(isCustos("custos"), true);
    assert.equal(isCustos("note.minima"), false);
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
  shows_symbols_after_the_current_one_and_skips_bar_lines() {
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
    // Confirmed notes after the selection stay on the line. A suggestion
    // stays out. A bar line is drawn. The selected note is still the current point.
    assert.deepEqual(ids, ["c", "n1", "bar", "n2", "n4"]);
    assert.equal(line.currentId, "n2");
    assert.equal(line.marks.find((m) => m.id === "n2")?.current, true);
    assert.equal(line.marks.find((m) => m.id === "n4")?.current, false);
    assert.equal(line.marks.some((m) => m.cls === "barLine"), true);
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
    assert.equal(line.currentId, "c");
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
    assert.equal(line.currentId, "c");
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
    // Fair copy, the score overlay, the Palette, and Add-symbol use the
    // centred stem. A side stem still sits to one side when that drawing
    // is asked for.
    assert.equal(noteStemX(true, headW, false), headW * 0.42);
    assert.equal(noteStemX(false, headW, false), -headW * 0.42);
  },
  fair_copy_stem_starts_at_the_diamond_corner() {
    const halfH = 0.768 * 10;
    const sp = 10;
    const tuck = sp * STEM_HEAD_TUCK_SP;
    // Fair copy: start a little inside the top corner when the stem goes up,
    // and a little inside the bottom corner when it goes down.
    assert.equal(noteStemOriginY(true, halfH, true, sp), -(halfH - tuck));
    assert.equal(noteStemOriginY(false, halfH, true, sp), halfH - tuck);
    assert.ok(noteStemOriginY(true, halfH, true, sp) < 0);
    assert.ok(noteStemOriginY(false, halfH, true, sp) > 0);
    // The stem stays centred on the head.
    assert.equal(noteStemX(true, 1.108 * sp, true), 0);
    assert.equal(noteStemX(false, 1.108 * sp, true), 0);
    // The visible stem from the outer tip stays the Fair copy length.
    const upOrigin = noteStemOriginY(true, halfH, true, sp);
    const downOrigin = noteStemOriginY(false, halfH, true, sp);
    const upTip = noteStemTipY(true, sp, upOrigin, true, halfH);
    const downTip = noteStemTipY(false, sp, downOrigin, true, halfH);
    assert.equal(-halfH - upTip, FAIR_COPY_STEM * sp);
    assert.equal(downTip - halfH, FAIR_COPY_STEM * sp);
    assert.equal(FAIR_COPY_STEM, 3.05);
    assert.ok(upOrigin - upTip > FAIR_COPY_STEM * sp);
    assert.ok(downTip - downOrigin > FAIR_COPY_STEM * sp);
    // A side stem still starts at the centre and keeps the tip from the centre.
    assert.equal(noteStemOriginY(true, halfH, false, sp), 0);
    assert.equal(noteStemOriginY(false, halfH, false, sp), 0);
    assert.equal(noteStemTipY(true, sp, 0, false), -sp * FAIR_COPY_STEM);
    assert.equal(noteStemTipY(false, sp, 0, false), sp * FAIR_COPY_STEM);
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
    // Ordinary notes keep their old steps. A clef followed by a note keeps
    // the wider clef gap. The gap after a dot is tighter than 1.7.
    assert.equal(n1.x - clef.x, STAFF_CLEF_NOTE_STEP * STAFF_PANE_SP);
    assert.equal(n2.x - d1.x, STAFF_AFTER_DOT_STEP * STAFF_PANE_SP);
    assert.equal(sh.x - n2.x, STAFF_STEP * STAFF_PANE_SP);
  },
  fair_copy_leaves_a_tighter_gap_after_a_dot() {
    const line = collectStaffLine({
      pageIds: ["p1"], pageId: "p1", regionId: "n2", lastStaff: null,
      regions: [
        region("c", "clef.C", 70, 4),
        region("n1", "note.semibrevis", 120, 4),
        region("d1", "dot", 145, 5),
        region("n2", "note.minima", 180, 4),
      ] as any,
      layouts: { p1: layout() as any },
      readings: { p1: { page: "p1", staves: 1, symbols: {
        c: { staff: 1, pos: 4, clef: { shape: "C", pos: 4 } },
        n1: { staff: 1, pos: 4 },
        d1: { staff: 1, pos: 5 },
        n2: { staff: 1, pos: 4 },
      }, flags: [] } },
    });
    const n1 = line.marks.find((m) => m.id === "n1")!;
    const d1 = line.marks.find((m) => m.id === "d1")!;
    const n2 = line.marks.find((m) => m.id === "n2")!;
    assert.equal(STAFF_AFTER_DOT_STEP, 1.25);
    assert.equal(d1.x - n1.x, STAFF_DOT_STEP * STAFF_PANE_SP);
    // A dotted note used to sit 2.7 staff spaces before the next note.
    // The tighter step after the dot leaves 1.0 + 1.25 = 2.25.
    assert.equal(n2.x - d1.x, STAFF_AFTER_DOT_STEP * STAFF_PANE_SP);
    assert.equal(n2.x - n1.x, (STAFF_DOT_STEP + STAFF_AFTER_DOT_STEP) * STAFF_PANE_SP);
    assert.ok(n2.x - d1.x < STAFF_STEP * STAFF_PANE_SP);
  },
  fair_copy_keeps_room_when_a_mensuration_sign_follows_a_dot() {
    const line = collectStaffLine({
      pageIds: ["p1"], pageId: "p1", regionId: "tm", lastStaff: null,
      regions: [
        region("c", "clef.C", 70, 4),
        region("n1", "note.semibrevis", 120, 4),
        region("d1", "dot", 145, 5),
        region("tm", "mensur.C.slash", 180, 4),
      ] as any,
      layouts: { p1: layout() as any },
      readings: { p1: { page: "p1", staves: 1, symbols: {
        c: { staff: 1, pos: 4, clef: { shape: "C", pos: 4 } },
        n1: { staff: 1, pos: 4 },
        d1: { staff: 1, pos: 5 },
        tm: { staff: 1, pos: 4 },
      }, flags: [] } },
    });
    const d1 = line.marks.find((m) => m.id === "d1")!;
    const tm = line.marks.find((m) => m.id === "tm")!;
    assert.ok(tm.x - d1.x >= STAFF_TIME_BEFORE_STEP * STAFF_PANE_SP);
    assert.ok(tm.x - d1.x > STAFF_AFTER_DOT_STEP * STAFF_PANE_SP);
  },
  clef_flat_time_and_rest_keep_clear_spacing() {
    const line = collectStaffLine({
      pageIds: ["p1"], pageId: "p1", regionId: "r1", lastStaff: null,
      regions: [
        region("c", "clef.C", 70, 4),
        region("fl", "accid.flat", 100, 8),
        region("tm", "mensur.C.slash", 130, 4),
        region("r1", "rest.minima", 170, 4),
      ] as any,
      layouts: { p1: layout() as any },
      readings: { p1: { page: "p1", staves: 1, symbols: {
        c: { staff: 1, pos: 4, clef: { shape: "C", pos: 4 } },
        fl: { staff: 1, pos: 8, role: "signature", pname: "b" },
        tm: { staff: 1, pos: 4 },
        r1: { staff: 1, pos: 4 },
      }, flags: [] } },
    });
    const clef = line.marks.find((m) => m.id === "c")!;
    const fl = line.marks.find((m) => m.id === "fl")!;
    const tm = line.marks.find((m) => m.id === "tm")!;
    const r1 = line.marks.find((m) => m.id === "r1")!;
    assert.equal(fl.x - clef.x, STAFF_CLEF_SIG_STEP * STAFF_PANE_SP);
    assert.ok(tm.x - fl.x >= STAFF_TIME_BEFORE_STEP * STAFF_PANE_SP);
    assert.equal(r1.x - tm.x, STAFF_TIME_STEP * STAFF_PANE_SP);
  },
  printed_accidental_before_note_or_time_sign() {
    const beforeNote = collectStaffLine({
      pageIds: ["p1"], pageId: "p1", regionId: "n1", lastStaff: null,
      regions: [
        region("c", "clef.C", 70, 4),
        region("fl", "accid.flat", 110, 4),
        region("n1", "note.minima", 140, 4),
      ] as any,
      layouts: { p1: layout() as any },
      readings: { p1: { page: "p1", staves: 1, symbols: {
        c: { staff: 1, pos: 4, clef: { shape: "C", pos: 4 } },
        fl: { staff: 1, pos: 4, role: "source", note: "n1" },
        n1: { staff: 1, pos: 4 },
      }, flags: [] } },
    });
    const beforeTime = collectStaffLine({
      pageIds: ["p1"], pageId: "p1", regionId: "tm", lastStaff: null,
      regions: [
        region("c", "clef.C", 70, 4),
        region("fl", "accid.flat", 110, 4),
        region("tm", "mensur.C.slash", 150, 4),
      ] as any,
      layouts: { p1: layout() as any },
      readings: { p1: { page: "p1", staves: 1, symbols: {
        c: { staff: 1, pos: 4, clef: { shape: "C", pos: 4 } },
        fl: { staff: 1, pos: 4, role: "source" },
        tm: { staff: 1, pos: 4 },
      }, flags: [] } },
    });
    const nFl = beforeNote.marks.find((m) => m.id === "fl")!;
    const n1 = beforeNote.marks.find((m) => m.id === "n1")!;
    const tFl = beforeTime.marks.find((m) => m.id === "fl")!;
    const tm = beforeTime.marks.find((m) => m.id === "tm")!;
    assert.equal(n1.x - nFl.x, STAFF_PRINTED_ACCIDENTAL_STEP * STAFF_PANE_SP);
    assert.ok(tm.x - tFl.x >= STAFF_TIME_BEFORE_STEP * STAFF_PANE_SP);
    assert.ok(tm.x - tFl.x > n1.x - nFl.x);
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
    const clef = line.marks.find((m) => m.id === "c")!;
    const ks = line.marks.find((m) => m.id === "ks")!;
    const n1 = line.marks.find((m) => m.id === "n1")!;
    assert.equal(ks.x - clef.x, STAFF_CLEF_SIG_STEP * STAFF_PANE_SP);
    assert.equal(n1.x - ks.x, STAFF_STEP * STAFF_PANE_SP);
  },
  ficta_accidental_keeps_a_fixed_clearance() {
    // The bottom of a sharp ficta sign is 0.44 of its own staff space below
    // its centre, and the sign is drawn at 0.85 of the staff space.
    const sharpBottom = 0.44 * 0.85;
    assert.equal(STAFF_FICTA_CLEARANCE, 0.45);

    // A stem-down note inside the staff: the top staff line is the highest
    // thing beneath the sign, so the sign clears that line by the fixed gap.
    const inside = { cls: "note.minima", pos: 4, stemUp: false, editorialAbove: "s" };
    const insideLift = fictaLiftStaffSpaces(inside);
    assert.ok(Math.abs((insideLift - sharpBottom) - (2 + STAFF_FICTA_CLEARANCE)) < 1e-9);

    // A stem-down note on or above the top line: the top of the diamond head
    // is the highest thing beneath, so the sign sits snug above the head
    // instead of floating high above it.
    for (const pos of [8, 10]) {
      const high = { cls: "note.minima", pos, stemUp: false, editorialAbove: "s" };
      const lift = fictaLiftStaffSpaces(high);
      assert.ok(Math.abs((lift - sharpBottom) - (0.768 + STAFF_FICTA_CLEARANCE)) < 1e-9);
      assert.ok(lift < 1.9);
    }

    // A stem-up note whose stem rises above the top line: the sign clears
    // the stem tip by the same fixed gap.
    const stemUp = { cls: "note.minima", pos: 6, stemUp: true, editorialAbove: "s" };
    const stemLift = fictaLiftStaffSpaces(stemUp);
    assert.ok(Math.abs((stemLift - sharpBottom) - (0.768 + 3.05 + STAFF_FICTA_CLEARANCE)) < 1e-9);

    // The ficta sign stays on the note's own x, with no sideways shift.
    assert.equal(fictaAccidentalTransform(STAFF_PANE_SP, inside), `translate(0,${-STAFF_PANE_SP * insideLift})`);
    assert.match(fictaAccidentalTransform(STAFF_PANE_SP, stemUp), /^translate\(0,/);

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
    const note = line.marks.find((m) => m.id === "n1");
    assert.equal(note?.editorialAbove, "s");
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
  note_stem_tip_respects_a_custom_stem_reach() {
    const halfH = 0.768 * 10;
    const sp = 10;
    const upOrigin = noteStemOriginY(true, halfH, true, sp);
    const downOrigin = noteStemOriginY(false, halfH, true, sp);
    // Fair copy keeps 3.05. The overlay can ask for a shorter stem.
    assert.equal(FAIR_COPY_STEM, 3.05);
    assert.equal(OVERLAY_STEM_REACH_SP, 2.55);
    const fairUp = noteStemTipY(true, sp, upOrigin, true, halfH);
    const overlayUp = noteStemTipY(true, sp, upOrigin, true, halfH, OVERLAY_STEM_REACH_SP);
    const overlayDown = noteStemTipY(false, sp, downOrigin, true, halfH, OVERLAY_STEM_REACH_SP);
    assert.equal(-halfH - fairUp, FAIR_COPY_STEM * sp);
    assert.equal(-halfH - overlayUp, OVERLAY_STEM_REACH_SP * sp);
    assert.equal(overlayDown - halfH, OVERLAY_STEM_REACH_SP * sp);
    assert.ok(Math.abs(overlayUp) < Math.abs(fairUp));
    // A side stem still measures the chosen reach from the centre.
    assert.equal(noteStemTipY(true, sp, 0, false, undefined, OVERLAY_STEM_REACH_SP), -sp * OVERLAY_STEM_REACH_SP);
  },
  overlay_stem_width_follows_the_staff_space() {
    // 0.20 staff spaces, never thinner than 1.2 pixels on screen.
    assert.equal(OVERLAY_STEM_WIDTH_SP, 0.20);
    assert.equal(Math.max(1.2, 4 * OVERLAY_STEM_WIDTH_SP), 1.2);
    assert.equal(Math.max(1.2, 20 * OVERLAY_STEM_WIDTH_SP), 4);
  },
  stored_stem_up_wins_over_the_printed_box() {
    const head = yOf(4);
    // The box reaches farther below the head, so the print looks stem-down.
    // A stored stem_up of true must still draw the stem up.
    const down = {
      id: "n1", page_id: "p1", kind: "symbol", cls: "note.minima",
      x: 120, y: head - 8, w: 20, h: 48, rotate: 0, label: "",
      status: "confirmed", pos: 4, stem_up: true,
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
    assert.equal(note?.stemUp, true);
  },
  fair_copy_keeps_the_opening_clef_and_signature() {
    const line = collectStaffLine({
      pieces: [{ id: "pc", name: "Kyrie", pages: ["p1"] }],
      pageIds: ["p1"], pageId: "p1", regionId: "n2", lastStaff: null,
      regions: [
        region("c", "clef.C", 70, 4),
        region("ks", "accid.flat", 100, 8),
        region("n1", "note.semibrevis", 140, 4),
        region("n2", "note.minima", 180, 5),
      ] as any,
      layouts: { p1: layout() as any },
      readings: { p1: { page: "p1", staves: 1, symbols: {
        c: { staff: 1, pos: 4, clef: { shape: "C", pos: 4 } },
        ks: { staff: 1, pos: 8, role: "signature", pname: "b" },
        n1: { staff: 1, pos: 4 },
        n2: { staff: 1, pos: 5 },
      }, flags: [] } },
    });
    const ids = line.marks.filter((m) => !m.carried).map((m) => m.id);
    assert.deepEqual(ids, ["c", "ks", "n1", "n2"]);
  },
  fair_copy_omits_repeated_clef_and_signature_on_a_later_staff() {
    const line = collectStaffLine({
      pieces: [{ id: "pc", name: "Kyrie", pages: ["p1"] }],
      pageIds: ["p1"], pageId: "p1", regionId: "n2", lastStaff: null,
      regions: [
        region("c1", "clef.C", 70, 4),
        region("ks1", "accid.flat", 100, 8),
        region("n1", "note.semibrevis", 140, 4),
        regionOnStaff("c2", "clef.C", 70, 4, 1),
        regionOnStaff("ks2", "accid.flat", 100, 8, 1),
        regionOnStaff("n2", "note.minima", 140, 5, 1),
      ] as any,
      layouts: { p1: twoStaffLayout() as any },
      readings: { p1: { page: "p1", staves: 2, symbols: {
        c1: { staff: 1, pos: 4, clef: { shape: "C", pos: 4 } },
        ks1: { staff: 1, pos: 8, role: "signature", pname: "b" },
        n1: { staff: 1, pos: 4 },
        c2: { staff: 2, pos: 4, clef: { shape: "C", pos: 4 } },
        ks2: { staff: 2, pos: 8, role: "signature", pname: "b" },
        n2: { staff: 2, pos: 5 },
      }, flags: [] } },
    });
    const ids = line.marks.map((m) => m.id);
    assert.deepEqual(ids, ["c1", "ks1", "n1", "n2"]);
    assert.equal(line.marks.some((m) => m.id === "c2" || m.id === "ks2"), false);
    assert.equal(line.marks.some((m) => m.carried), false);
  },
  selecting_an_early_symbol_still_shows_later_staves() {
    const line = collectStaffLine({
      pieces: [{ id: "pc", name: "Kyrie", pages: ["p1"] }],
      pageIds: ["p1"], pageId: "p1", regionId: "n1", lastStaff: null,
      regions: [
        region("c1", "clef.C", 70, 4),
        region("n1", "note.semibrevis", 140, 4),
        regionOnStaff("n2", "note.minima", 140, 5, 1),
      ] as any,
      layouts: { p1: twoStaffLayout() as any },
      readings: { p1: { page: "p1", staves: 2, symbols: {
        c1: { staff: 1, pos: 4, clef: { shape: "C", pos: 4 } },
        n1: { staff: 1, pos: 4 },
        n2: { staff: 2, pos: 5 },
      }, flags: [] } },
    });
    const ids = line.marks.filter((m) => !m.carried).map((m) => m.id);
    assert.deepEqual(ids, ["c1", "n1", "n2"]);
    assert.equal(line.currentId, "n1");
    assert.equal(line.marks.find((m) => m.id === "n1")?.current, true);
  },
  fair_copy_keeps_a_clef_or_signature_that_actually_changes() {
    const line = collectStaffLine({
      pieces: [{ id: "pc", name: "Kyrie", pages: ["p1"] }],
      pageIds: ["p1"], pageId: "p1", regionId: "n3", lastStaff: null,
      regions: [
        region("c1", "clef.C", 70, 4),
        region("ks1", "accid.flat", 100, 8),
        region("n1", "note.semibrevis", 140, 4),
        regionOnStaff("c2", "clef.F", 70, 6, 1),
        regionOnStaff("ks2", "accid.flat", 100, 8, 1),
        regionOnStaff("ks3", "accid.flat", 120, 6, 1),
        regionOnStaff("n2", "note.minima", 160, 5, 1),
        regionOnStaff("c3", "clef.C", 70, 2, 2),
        regionOnStaff("n3", "note.minima", 140, 4, 2),
      ] as any,
      layouts: { p1: threeStaffLayout() as any },
      readings: { p1: { page: "p1", staves: 3, symbols: {
        c1: { staff: 1, pos: 4, clef: { shape: "C", pos: 4 } },
        ks1: { staff: 1, pos: 8, role: "signature", pname: "b" },
        n1: { staff: 1, pos: 4 },
        c2: { staff: 2, pos: 6, clef: { shape: "F", pos: 6 } },
        ks2: { staff: 2, pos: 8, role: "signature", pname: "b" },
        ks3: { staff: 2, pos: 6, role: "signature", pname: "e" },
        n2: { staff: 2, pos: 5 },
        c3: { staff: 3, pos: 2, clef: { shape: "C", pos: 2 } },
        n3: { staff: 3, pos: 4 },
      }, flags: [] } },
    });
    const ids = line.marks.filter((m) => !m.carried).map((m) => m.id);
    // Opening C clef and B-flat stay. Staff 2 changes to an F clef and adds
    // an E-flat, so that clef and both signature flats are kept. Staff 3
    // moves the C clef to another line, which is also a change.
    assert.deepEqual(ids, ["c1", "ks1", "n1", "c2", "ks2", "ks3", "n2", "c3", "n3"]);
  },
  nothing_selected_shows_the_whole_page_and_marks_the_current_staff() {
    const line = collectStaffLine({
      pieces: [{ id: "pc", name: "Kyrie", pages: ["p1"] }],
      pageIds: ["p1"], pageId: "p1", regionId: null, lastStaff: { pageId: "p1", staff: 1 },
      regions: [
        region("c1", "clef.C", 70, 4),
        region("ks1", "accid.flat", 100, 8),
        region("n1", "note.semibrevis", 140, 4),
        regionOnStaff("c2", "clef.C", 70, 4, 1),
        regionOnStaff("ks2", "accid.flat", 100, 8, 1),
        regionOnStaff("n2", "note.minima", 140, 5, 1),
      ] as any,
      layouts: { p1: twoStaffLayout() as any },
      readings: { p1: { page: "p1", staves: 2, symbols: {
        c1: { staff: 1, pos: 4, clef: { shape: "C", pos: 4 } },
        ks1: { staff: 1, pos: 8, role: "signature", pname: "b" },
        n1: { staff: 1, pos: 4 },
        c2: { staff: 2, pos: 4, clef: { shape: "C", pos: 4 } },
        ks2: { staff: 2, pos: 8, role: "signature", pname: "b" },
        n2: { staff: 2, pos: 5 },
      }, flags: [] } },
    });
    const ids = line.marks.map((m) => m.id);
    // Both staves stay on the line. The repeated clef and signature are left
    // out, and the current point is the first drawn symbol of the later staff.
    assert.deepEqual(ids, ["c1", "ks1", "n1", "n2"]);
    assert.equal(line.currentId, "n2");
    assert.equal(line.marks.find((m) => m.id === "n2")?.current, true);
    assert.equal(line.marks.some((m) => m.id === "carried-clef" || String(m.id).startsWith("carried-sig-")), false);
  },
  fair_copy_omits_a_confirmed_custos_and_leaves_no_gap() {
    // A custos sits at the end of a staff and points to the next staff.
    // Fair copy is one continuous line, so the custos is not drawn, and the
    // notes on either side keep the ordinary step.
    const withCustos = collectStaffLine({
      pieces: [{ id: "pc", name: "Kyrie", pages: ["p1"] }],
      pageIds: ["p1"], pageId: "p1", regionId: "n2", lastStaff: null,
      regions: [
        region("c", "clef.C", 70, 4),
        region("n1", "note.semibrevis", 120, 4),
        region("cu", "custos", 150, 4),
        region("n2", "note.minima", 180, 5),
      ] as any,
      layouts: { p1: layout() as any },
      readings: { p1: { page: "p1", staves: 1, symbols: {
        c: { staff: 1, pos: 4, clef: { shape: "C", pos: 4 } },
        n1: { staff: 1, pos: 4 },
        cu: { staff: 1, pos: 4 },
        n2: { staff: 1, pos: 5 },
      }, flags: [] } },
    });
    const withoutCustos = collectStaffLine({
      pieces: [{ id: "pc", name: "Kyrie", pages: ["p1"] }],
      pageIds: ["p1"], pageId: "p1", regionId: "n2", lastStaff: null,
      regions: [
        region("c", "clef.C", 70, 4),
        region("n1", "note.semibrevis", 120, 4),
        region("n2", "note.minima", 180, 5),
      ] as any,
      layouts: { p1: layout() as any },
      readings: { p1: { page: "p1", staves: 1, symbols: {
        c: { staff: 1, pos: 4, clef: { shape: "C", pos: 4 } },
        n1: { staff: 1, pos: 4 },
        n2: { staff: 1, pos: 5 },
      }, flags: [] } },
    });
    assert.equal(withCustos.marks.some((m) => m.cls === "custos" || m.id === "cu"), false);
    assert.deepEqual(withCustos.marks.map((m) => m.id), ["c", "n1", "n2"]);
    const n1 = withCustos.marks.find((m) => m.id === "n1")!;
    const n2 = withCustos.marks.find((m) => m.id === "n2")!;
    const plain1 = withoutCustos.marks.find((m) => m.id === "n1")!;
    const plain2 = withoutCustos.marks.find((m) => m.id === "n2")!;
    assert.equal(n2.x - n1.x, STAFF_STEP * STAFF_PANE_SP);
    assert.equal(n2.x - n1.x, plain2.x - plain1.x);
    assert.equal(withCustos.width, withoutCustos.width);
  },
  fair_copy_spacing_stretches_only_the_gaps() {
    const opts = {
      pageIds: ["p1"], pageId: "p1", regionId: "n2", lastStaff: null,
      regions: [
        region("c", "clef.C", 70, 4),
        region("n1", "note.semibrevis", 120, 4),
        region("n2", "note.minima", 180, 5),
      ] as any,
      layouts: { p1: layout() as any },
      readings: { p1: { page: "p1", staves: 1, symbols: {
        c: { staff: 1, pos: 4, clef: { shape: "C", pos: 4 } },
        n1: { staff: 1, pos: 4 },
        n2: { staff: 1, pos: 5 },
      }, flags: [] } },
    };
    const plain = collectStaffLine(opts);
    const tight = collectStaffLine({ ...opts, spacing: 0.8 });
    const wide = collectStaffLine({ ...opts, spacing: 2.0 });
    const gap = (line: typeof plain, a: string, b: string) =>
      line.marks.find((m) => m.id === b)!.x - line.marks.find((m) => m.id === a)!.x;
    const plainClef = gap(plain, "c", "n1");
    const plainNotes = gap(plain, "n1", "n2");
    assert.equal(gap(tight, "c", "n1"), plainClef * 0.8);
    assert.equal(gap(tight, "n1", "n2"), plainNotes * 0.8);
    assert.equal(gap(wide, "c", "n1"), plainClef * 2.0);
    assert.equal(gap(wide, "n1", "n2"), plainNotes * 2.0);
    // The first symbol stays at the same left inset. Only the gaps change.
    assert.equal(plain.marks[0].x, tight.marks[0].x);
    assert.equal(plain.marks[0].x, wide.marks[0].x);
  },
  follow_centres_the_current_symbol() {
    // The manuscript still uses the middle-60% band. Fair copy now keeps the
    // current symbol in the middle of its pane: with half-pane padding,
    // scrolling to the symbol's place puts it in the centre.
    assert.equal(FOLLOW_MARGIN, 0.2);
    const bounds = { x: 0, y: 0, width: 100, height: 10 };
    const center = { x: 50, y: 5 };
    assert.equal(recenterHorizontal(bounds, center, { x: 50, y: 5 }), null);
    assert.equal(recenterHorizontal(bounds, center, { x: 10, y: 5 }), 10);
    assert.equal(staffFollowScroll(50, 100, 50), null);
    assert.equal(staffFollowScroll(0, 100, 50), 50);
    assert.equal(staffFollowScroll(0, 100, 10), 10);
    assert.equal(staffFollowScroll(40, 100, 90), 90);
  },
  fair_copy_click_centres_sideways_and_follows_the_staff() {
    // A Fair copy click always centres sideways on the symbol. Up and down
    // it follows the staff: a click on the same visible staff does not pan,
    // and a click onto another staff centres that staff.
    const bounds = { x: 0, y: 0, width: 100, height: 100 };
    const center = { x: 50, y: 50 };
    assert.equal(recenterHorizontal(bounds, center, { x: 50, y: 5 }), null);
    assert.equal(staffFullyVisible(bounds, 40, 60), true);
    assert.equal(staffVerticalTarget(bounds, center, 40, 60), null);
    assert.equal(staffCentreY(40, 60), 50);
    assert.equal(staffFullyVisible(bounds, 0, 10), false);
    assert.equal(staffCentreY(0, 10), 5);
  },
  ficta_printed_sharp_on_b_in_b_flat_shows_natural_above_and_on_repeats() {
    const line = collectStaffLine({
      pageIds: ["p1"], pageId: "p1", regionId: "n1", lastStaff: null,
      regions: [
        region("c", "clef.C", 70, 4),
        region("sig", "accid.flat", 90, 4),
        region("sh", "accid.sharp", 110, 6),
        region("n1", "note.minima", 130, 6),
        region("n2", "note.minima", 160, 6),
      ] as any,
      layouts: { p1: layout() as any },
      readings: { p1: { page: "p1", staves: 1, symbols: {
        c: { staff: 1, pos: 4, clef: { shape: "C", pos: 4 } },
        sig: { staff: 1, pos: 4, role: "signature", pname: "b" },
        sh: { staff: 1, pos: 6, role: "source", note: "n1" },
        n1: { staff: 1, pos: 6, pname: "b", oct: 4, accid: "s", accid_ges: null },
        n2: { staff: 1, pos: 6, pname: "b", oct: 4, accid: null, accid_ges: null },
      }, flags: [] } },
    });
    assert.equal(line.marks.some((m) => m.id === "sh"), true);
    assert.equal(line.marks.find((m) => m.id === "n1")?.editorialAbove, "n");
    assert.equal(line.marks.find((m) => m.id === "n2")?.editorialAbove, "n");
  },
  ficta_emended_natural_shows_above() {
    const line = collectStaffLine({
      pageIds: ["p1"], pageId: "p1", regionId: "n1", lastStaff: null,
      regions: [
        region("c", "clef.C", 70, 4),
        region("sig", "accid.flat", 90, 4),
        region("n1", "note.minima", 130, 6, { intent: "emendation" }),
      ] as any,
      layouts: { p1: layout() as any },
      readings: { p1: { page: "p1", staves: 1, symbols: {
        c: { staff: 1, pos: 4, clef: { shape: "C", pos: 4 } },
        sig: { staff: 1, pos: 4, role: "signature", pname: "b" },
        n1: { staff: 1, pos: 6, pname: "b", oct: 4, accid: null, accid_ges: null, editorial: true },
      }, flags: [] } },
    });
    assert.equal(line.marks.find((m) => m.id === "n1")?.editorialAbove, "n");
  },
  ficta_plain_notes_with_no_signature_show_nothing() {
    const line = collectStaffLine({
      pageIds: ["p1"], pageId: "p1", regionId: "n1", lastStaff: null,
      regions: [
        region("c", "clef.C", 70, 4),
        region("n1", "note.minima", 130, 4),
      ] as any,
      layouts: { p1: layout() as any },
      readings: { p1: { page: "p1", staves: 1, symbols: {
        c: { staff: 1, pos: 4, clef: { shape: "C", pos: 4 } },
        n1: { staff: 1, pos: 4, pname: "f", oct: 4, accid: null, accid_ges: null },
      }, flags: [] } },
    });
    assert.equal(line.marks.find((m) => m.id === "n1")?.editorialAbove || null, null);
  },
  ficta_printed_natural_is_not_repeated_above_its_own_note() {
    const line = collectStaffLine({
      pageIds: ["p1"], pageId: "p1", regionId: "n1", lastStaff: null,
      regions: [
        region("c", "clef.C", 70, 4),
        region("sig", "accid.flat", 90, 4),
        region("nat", "accid.natural", 110, 6),
        region("n1", "note.minima", 130, 6),
        region("n2", "note.minima", 160, 6),
      ] as any,
      layouts: { p1: layout() as any },
      readings: { p1: { page: "p1", staves: 1, symbols: {
        c: { staff: 1, pos: 4, clef: { shape: "C", pos: 4 } },
        sig: { staff: 1, pos: 4, role: "signature", pname: "b" },
        nat: { staff: 1, pos: 6, role: "source", note: "n1" },
        n1: { staff: 1, pos: 6, pname: "b", oct: 4, accid: "n", accid_ges: null },
        n2: { staff: 1, pos: 6, pname: "b", oct: 4, accid: null, accid_ges: null },
      }, flags: [] } },
    });
    assert.equal(line.marks.find((m) => m.id === "n1")?.editorialAbove || null, null);
    assert.equal(line.marks.find((m) => m.id === "n2")?.editorialAbove, "n");
  },
  fair_copy_draws_bar_lines_and_still_omits_custos() {
    const line = collectStaffLine({
      pageIds: ["p1"], pageId: "p1", regionId: "n1", lastStaff: null,
      regions: [
        region("c", "clef.C", 70, 4),
        region("n1", "note.semibrevis", 120, 4),
        region("bar", "barLine", 150, 4),
        region("dbl", "barLine.double", 170, 4),
        region("cu", "custos", 190, 4),
      ] as any,
      layouts: { p1: layout() as any },
      readings: { p1: { page: "p1", staves: 1, symbols: {
        c: { staff: 1, pos: 4, clef: { shape: "C", pos: 4 } },
        n1: { staff: 1, pos: 4 },
        bar: { staff: 1, pos: 4 },
        dbl: { staff: 1, pos: 4 },
        cu: { staff: 1, pos: 4 },
      }, flags: [] } },
    });
    assert.equal(line.marks.some((m) => m.cls === "barLine"), true);
    assert.equal(line.marks.some((m) => m.cls === "barLine.double"), true);
    assert.equal(line.marks.some((m) => m.cls === "custos"), false);
  },
  top_room_stays_zero_when_nothing_rises_above() {
    assert.equal(staffPaneTopRoom([{ cls: "note.semibrevis", pos: 4 }]), 0);
    assert.equal(staffPaneSvgHeight(0), STAFF_PANE_SP * 13);
    const high = staffPaneTopRoom([{ cls: "note.minima", pos: 8, stemUp: true, editorialAbove: "n" }]);
    assert.ok(high > 0);
    assert.ok(staffPaneSvgHeight(high) > STAFF_PANE_SP * 13);
  },
  ligature_marks_the_group_ends() {
    const line = collectStaffLine({
      pageIds: ["p1"], pageId: "p1", regionId: "n1", lastStaff: null,
      regions: [
        region("c", "clef.C", 70, 4),
        region("n1", "note.brevis", 120, 4, { ligature: "lig-a" }),
        region("n2", "note.brevis", 150, 5, { ligature: "lig-a" }),
      ] as any,
      layouts: { p1: layout() as any },
      readings: { p1: { page: "p1", staves: 1, symbols: {
        c: { staff: 1, pos: 4, clef: { shape: "C", pos: 4 } },
        n1: { staff: 1, pos: 4 },
        n2: { staff: 1, pos: 5 },
      }, flags: [] } },
    });
    assert.equal(line.marks.find((m) => m.id === "n1")?.ligStart, true);
    assert.equal(line.marks.find((m) => m.id === "n2")?.ligEnd, true);
  },
  key_signature_accidentals_stack_like_lilypond() {
    const line = collectStaffLine({
      pageIds: ["p1"], pageId: "p1", regionId: "n1", lastStaff: null,
      regions: [
        region("c", "clef.C", 70, 4),
        region("ks1", "accid.flat", 100, 8),
        region("ks2", "accid.flat", 112, 6),
        region("n1", "note.minima", 150, 4),
      ] as any,
      layouts: { p1: layout() as any },
      readings: { p1: { page: "p1", staves: 1, symbols: {
        c: { staff: 1, pos: 4, clef: { shape: "C", pos: 4 } },
        ks1: { staff: 1, pos: 8, role: "signature", pname: "b" },
        ks2: { staff: 1, pos: 6, role: "signature", pname: "e" },
        n1: { staff: 1, pos: 4 },
      }, flags: [] } },
    });
    const clef = line.marks.find((m) => m.id === "c")!;
    const ks1 = line.marks.find((m) => m.id === "ks1")!;
    const ks2 = line.marks.find((m) => m.id === "ks2")!;
    const n1 = line.marks.find((m) => m.id === "n1")!;
    const width = boxExtents("accid.flat").left + boxExtents("accid.flat").right;
    assert.equal(ks1.x - clef.x, STAFF_CLEF_SIG_STEP * STAFF_PANE_SP);
    assert.ok(Math.abs((ks2.x - ks1.x) - STAFF_SIG_GAP * width * STAFF_PANE_SP) < 1e-6);
    assert.ok(ks2.x - ks1.x < STAFF_STEP * STAFF_PANE_SP);
    assert.equal(ks1.pos, 8);
    assert.equal(ks2.pos, 6);
    assert.equal(n1.x - ks2.x, STAFF_STEP * STAFF_PANE_SP);
  },
  selected_suggestion_is_previewed_on_the_fair_copy() {
    const line = collectStaffLine({
      pageIds: ["p1"], pageId: "p1", regionId: "n2", lastStaff: null,
      regions: [
        region("c", "clef.C", 70, 4),
        region("n1", "note.minima", 120, 4),
        region("n2", "note.minima", 160, 6, { status: "suggested", stem_up: false }),
        region("n3", "note.minima", 200, 5, { status: "suggested" }),
      ] as any,
      layouts: { p1: layout() as any },
      readings: { p1: { page: "p1", staves: 1, symbols: {
        c: { staff: 1, pos: 4, clef: { shape: "C", pos: 4 } },
        n1: { staff: 1, pos: 4 },
        n2: { staff: 1, pos: 6, stem_up: false },
        n3: { staff: 1, pos: 5 },
      }, flags: [] } },
    });
    const ids = line.marks.filter((m) => !m.carried).map((m) => m.id);
    assert.deepEqual(ids, ["c", "n1", "n2"]);
    const preview = line.marks.find((m) => m.id === "n2")!;
    assert.equal(preview.preview, true);
    assert.equal(preview.pos, 6);
    assert.equal(preview.stemUp, false);
    assert.equal(line.marks.some((m) => m.id === "n3"), false);
  },
};

const name = process.argv[2];
const fn = tests[name];
if (!fn) {
  console.error("unknown staff test: " + name);
  process.exit(2);
}
fn();
