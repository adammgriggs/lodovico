// Palette ladders and the notes-over-rests grid. Run through web/run-palette-test.mjs.
import assert from "node:assert/strict";
import { fittedClefBox, RestGlyph } from "./glyphs/draw";
import { NOTE_VALUES, PALETTE, REST_VALUES, VALUE_COLUMNS, boxAround, boxExtents, hasFlippableStem, stepValue } from "./palette";
import { paletteClefCentred, paletteClefFits, paletteClefGaps, paletteClefNudge, paletteGlyphSvgHeight, paletteGlyphViewBox } from "./paletteui";

const tests: Record<string, () => void> = {
  longa_and_maxima_stems_can_be_flipped() {
    for (const cls of ["note.longa", "note.maxima", "note.longa.colored", "note.minima"]) assert.ok(hasFlippableStem(cls), cls);
    for (const cls of ["note.brevis", "note.semibrevis", "rest.longa"]) assert.ok(!hasFlippableStem(cls), cls);
  },
  both_longa_rests_draw_alike() {
    const perfect = "rest.longa.perfecta", imperfect = "rest.longa.imperfecta";
    // Compare both the usual outline and the simple fallback drawing.
    for (const glyphs of [undefined, {}]) {
      const a = RestGlyph({ cls: perfect, sp: 10, glyphs }) as any;
      const b = RestGlyph({ cls: imperfect, sp: 10, glyphs }) as any;
      assert.equal(a.type, b.type);
      // Compare the drawn shape only; the screen library gives every element its own internal number.
      const { glyphs: ag, ...ap } = a.props;
      const { glyphs: bg, ...bp } = b.props;
      assert.deepEqual(ap, bp);
    }
    assert.deepEqual(boxExtents(perfect), boxExtents(imperfect));
    assert.equal(PALETTE.find((p) => p.cls === perfect)?.label, "Perfect longa rest");
    assert.equal(PALETTE.find((p) => p.cls === imperfect)?.label, "Imperfect longa rest");
    assert.deepEqual(VALUE_COLUMNS[1].rests, [perfect, imperfect]);
  },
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
    assert.equal(paletteGlyphViewBox("note.minima"), "-18 -32 36 44");
    assert.equal(paletteGlyphViewBox("rest.minima"), "-18 -32 36 44");
    assert.equal(paletteGlyphViewBox("dot"), "-18 -32 36 44");
    assert.equal(paletteGlyphViewBox("accid.sharp"), "-18 -32 36 44");
    assert.ok(paletteGlyphSvgHeight("note.minima") < 52);
    // Clefs and bar lines still need the taller square.
    assert.equal(paletteGlyphViewBox("clef.G"), "-18 -28 36 56");
    assert.equal(paletteGlyphViewBox("clef.F"), "-18 -30 36 60");
    assert.equal(paletteGlyphViewBox("clef.C"), "-18 -28 36 56");
    assert.equal(paletteGlyphViewBox("barLine"), "-18 -28 36 56");
    assert.equal(paletteGlyphSvgHeight("clef.G"), Math.round(36 * 40 / 28));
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
  boxes_keep_the_head_as_the_anchor() {
    const space = 20;
    const head = boxExtents("note.semibrevis");
    assert.ok(Math.abs(head.left + head.right - 1.3) < 1e-9);
    assert.ok(Math.abs(head.above + head.below - 1.1) < 1e-9);
    const up = boxAround("note.minima", 100, 50, space, { stemUp: true, pos: 2 });
    const down = boxAround("note.minima", 100, 50, space, { stemUp: false, pos: 6 });
    assert.ok(up[1] < 50 - 0.55 * space);
    assert.ok(down[1] + down[3] > 50 + 0.55 * space);
    const fusa = boxExtents("note.fusa", { stemUp: true });
    assert.equal(fusa.left, fusa.right);
    assert.ok(Math.abs(fusa.left - 0.95) < 1e-9);
    const fusaBox = boxAround("note.fusa", 100, 50, space, { stemUp: false, pos: 6 });
    assert.equal(fusaBox[0] + fusaBox[2] / 2, 100);
    const minima = boxExtents("note.minima", { stemUp: true });
    assert.equal(minima.left, minima.right);
    assert.ok(Math.abs(minima.above - (0.55 + 3.0)) < 1e-9);
    const fusaDown = boxExtents("note.fusa", { stemUp: false });
    assert.ok(Math.abs(fusaDown.below - (0.55 + 3.4)) < 1e-9);
    assert.ok(Math.abs(fusaDown.above - 0.55) < 1e-9);
    const g = boxExtents("clef.G");
    // The G box keeps its old overall height, but the share above and below
    // now follows the real outline around the curl.
    assert.ok(Math.abs(g.above + g.below - 4.2) < 1e-9);
    assert.ok(g.above > g.below);
    assert.ok(g.above > 3);
    const flat = boxExtents("accid.flat");
    assert.ok(flat.above > flat.below);
    const sb = boxExtents("rest.semibrevis");
    assert.ok(sb.below > sb.above);
    const minimaRest = boxExtents("rest.minima");
    assert.ok(minimaRest.above > minimaRest.below);
    const breve = boxExtents("rest.brevis");
    // Twice the old height of 1 staff space, and tall enough above the line
    // to cover a rest that fills the space up to the next line.
    assert.ok(Math.abs(breve.above + breve.below - 2) < 1e-9);
    assert.ok(breve.above >= 1.04);
    const maxima = boxExtents("rest.maxima");
    assert.ok(maxima.above >= 2.04);
    const natural = boxExtents("accid.natural");
    assert.ok(natural.below > natural.above);
    assert.ok(natural.above + natural.below >= 3);
  },
  fitted_clef_shadows_stay_inside_the_class_box() {
    const sp = 20;
    const cases: [string, string, number][] = [
      ["clef.G", "clefs.petrucci.g", 2],
      ["clef.F", "clefs.petrucci.f", 6],
      ["clef.C", "clefs.petrucci.c3", 4],
    ];
    for (const [cls, name] of cases) {
      const e = boxExtents(cls);
      const fit = fittedClefBox(cls, name, sp);
      assert.ok(fit, cls);
      const eps = 1e-6;
      assert.ok(Math.abs(fit!.x + fit!.w / 2) < eps, cls + " centred");
      // The font origin is the line the clef names, so it must sit on the anchor.
      assert.ok(Math.abs(fit!.ty) < eps, cls + " origin on the line");
      // The G box is now measured from that origin, so the fitted G stays inside it.
      if (cls === "clef.G") {
        assert.ok(fit!.x >= -e.left * sp - eps, cls + " left");
        assert.ok(fit!.x + fit!.w <= e.right * sp + eps, cls + " right");
        assert.ok(fit!.y >= -e.above * sp - eps, cls + " top");
        assert.ok(fit!.y + fit!.h <= e.below * sp + eps, cls + " bottom");
      }
    }
  },
  g_clef_curl_lands_on_the_anchor_line() {
    const sp = 20;
    const fit = fittedClefBox("clef.G", "clefs.petrucci.g", sp);
    assert.ok(fit);
    // Fitted drawing: the transform leaves the glyph origin, which is the
    // curl's G line, on the anchor at y = 0.
    assert.ok(Math.abs(fit!.ty) < 1e-9);
    const e = boxExtents("clef.G");
    // The box above the anchor matches the scaled outline above that origin.
    assert.ok(Math.abs(fit!.y + e.above * sp) < 1.5);
    // C and F keep their own origins on the line as well.
    for (const [cls, name] of [["clef.C", "clefs.petrucci.c3"], ["clef.F", "clefs.petrucci.f"], ["clef.C", "clefs.petrucci.c1"]] as const) {
      const other = fittedClefBox(cls, name, sp);
      assert.ok(other, cls);
      assert.ok(Math.abs(other!.ty) < 1e-9, cls + " origin");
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
