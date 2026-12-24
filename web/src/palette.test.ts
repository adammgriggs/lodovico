// Palette ladders and the notes-over-rests grid. Run through web/run-palette-test.mjs.
import assert from "node:assert/strict";
import { NOTE_VALUES, PALETTE, REST_VALUES, VALUE_COLUMNS, stepValue } from "./palette";
import { paletteClefCentred, paletteClefFits, paletteClefGaps, paletteClefNudge, paletteGlyphSvgHeight, paletteGlyphViewBox } from "./paletteui";

const tests: Record<string, () => void> = {
  semifusa_rest_is_on_the_palette() {
    assert.ok(PALETTE.some((p) => p.cls === "rest.semifusa"));
    assert.equal(REST_VALUES[REST_VALUES.length - 1], "rest.semifusa");
  },
  shorter_from_fusa_rest_is_semifusa_rest() {
    assert.equal(stepValue("rest.fusa", 1), "rest.semifusa");
    assert.equal(stepValue("rest.semifusa", -1), "rest.fusa");
    assert.equal(stepValue("rest.semifusa", 1), null);
  },
  palette_g_and_f_clefs_fit_their_buttons() {
    assert.ok(paletteClefNudge("clef.G") > 5);
    assert.equal(paletteClefNudge("clef.F"), -8);
    assert.equal(paletteClefNudge("clef.C"), 0);
    assert.ok(paletteClefFits("clef.G"));
    assert.ok(paletteClefFits("clef.F"));
    assert.ok(paletteClefCentred("clef.G"));
    assert.ok(paletteClefCentred("clef.F"));
    const g = paletteClefGaps("clef.G")!;
    const f = paletteClefGaps("clef.F")!;
    assert.ok(Math.abs(g.above - g.below) < 0.01);
    assert.ok(Math.abs(f.above - f.below) < 0.01);
  },
  palette_glyphs_trim_unused_lower_space() {
    // Upward-stemmed notes, rests, dots and accidentals sit at or above the
    // middle of the old square. The shorter box keeps a little room below
    // the head and drops the empty lower half.
    assert.equal(paletteGlyphViewBox("note.minima"), "-18 -28 36 40");
    assert.equal(paletteGlyphViewBox("rest.minima"), "-18 -28 36 40");
    assert.equal(paletteGlyphViewBox("dot"), "-18 -28 36 40");
    assert.equal(paletteGlyphViewBox("accid.sharp"), "-18 -28 36 40");
    assert.ok(paletteGlyphSvgHeight("note.minima") < 36);
    // Clefs and bar lines still need the taller square.
    assert.equal(paletteGlyphViewBox("clef.G"), "-18 -28 36 56");
    assert.equal(paletteGlyphViewBox("clef.F"), "-18 -30 36 60");
    assert.equal(paletteGlyphViewBox("clef.C"), "-18 -28 36 56");
    assert.equal(paletteGlyphViewBox("barLine"), "-18 -28 36 56");
    assert.equal(paletteGlyphSvgHeight("clef.G"), 36);
  },
  notes_sit_over_rests_of_the_same_value() {
    assert.equal(VALUE_COLUMNS.length, NOTE_VALUES.length);
    assert.deepEqual(VALUE_COLUMNS.map((c) => c.note), NOTE_VALUES);
    assert.deepEqual(VALUE_COLUMNS[0].rests, ["rest.maxima"]);
    assert.deepEqual(VALUE_COLUMNS[1].rests, ["rest.longa.perfecta", "rest.longa.imperfecta"]);
    assert.deepEqual(VALUE_COLUMNS[VALUE_COLUMNS.length - 1].rests, ["rest.semifusa"]);
    for (const col of VALUE_COLUMNS.slice(2)) {
      assert.equal(col.rests.length, 1);
      assert.equal(col.rests[0], col.note.replace("note.", "rest."));
    }
  },
};

const name = process.argv[2];
const fn = tests[name];
if (!fn) {
  console.error("unknown palette test: " + name);
  process.exit(2);
}
fn();
