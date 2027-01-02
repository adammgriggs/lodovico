// Palette settings: default set, reset, move, hide, add, reorder, bad data, search.
import assert from "node:assert/strict";
import {
  addCustomPalette,
  addFromMore,
  defaultPaletteLayout,
  deletePalette,
  hidePalette,
  movePalette,
  putDown,
  readPaletteLayout,
  resetAllPalettes,
  resetPalette,
  searchSymbols,
} from "./palettemodel";

const tests: Record<string, () => void> = {
  default_set_matches_todays_groups() {
    const d = defaultPaletteLayout();
    assert.equal(d.version, 1);
    assert.deepEqual(d.palettes.map((p) => p.name), ["Notes and rests", "Signs", "Time", "Clefs and ligatures", "Favourites"]);
    assert.equal(d.palettes.find((p) => p.id === "favourites")?.hidden, true);
    assert.equal(d.palettes.find((p) => p.id === "favourites")?.cells.length, 0);
    assert.ok(d.palettes.find((p) => p.id === "notes")!.cells.includes("note.minima"));
    assert.equal(d.options.singleClick, true);
  },
  reset_restores_the_default_set() {
    let layout = defaultPaletteLayout();
    layout = hidePalette(layout, "signs");
    layout = resetAllPalettes(layout);
    assert.equal(layout.palettes.find((p) => p.id === "signs")?.hidden, false);
    layout = addFromMore(layout, "signs", "note.minima");
    layout = resetPalette(layout, "signs");
    assert.equal(layout.palettes.find((p) => p.id === "signs")!.cells.includes("note.minima"), false);
  },
  move_hide_and_delete() {
    let layout = defaultPaletteLayout();
    layout = movePalette(layout, "time", -1);
    assert.equal(layout.palettes[1].id, "time");
    layout = hidePalette(layout, "signs");
    assert.equal(layout.palettes.find((p) => p.id === "signs")?.hidden, true);
    layout = addCustomPalette(layout, "Mine");
    const custom = layout.palettes.find((p) => p.name === "Mine")!;
    layout = deletePalette(layout, custom.id);
    assert.equal(layout.palettes.some((p) => p.name === "Mine"), false);
    layout = deletePalette(layout, "signs");
    assert.equal(layout.palettes.some((p) => p.id === "signs"), true);
  },
  add_from_more_and_put_down() {
    let layout = defaultPaletteLayout();
    layout = addFromMore(layout, "favourites", "dot");
    assert.deepEqual(layout.palettes.find((p) => p.id === "favourites")!.cells, ["dot"]);
    layout = addFromMore(layout, "signs", "clef.C");
    const signs = layout.palettes.find((p) => p.id === "signs")!;
    const first = signs.cells[0];
    layout = putDown(layout, "signs", "clef.C", first);
    assert.equal(layout.palettes.find((p) => p.id === "signs")!.cells[0], "clef.C");
    layout = putDown(layout, "signs", "clef.C", null);
    const cells = layout.palettes.find((p) => p.id === "signs")!.cells;
    assert.equal(cells[cells.length - 1], "clef.C");
  },
  invalid_data_uses_the_default_and_drops_unknown_classes() {
    assert.deepEqual(readPaletteLayout(null).palettes.map((p) => p.id), defaultPaletteLayout().palettes.map((p) => p.id));
    assert.equal(readPaletteLayout({ version: 2, palettes: [] }).palettes[0].id, "notes");
    const loaded = readPaletteLayout({
      version: 1,
      palettes: [{ id: "signs", name: "Signs", preset: true, hidden: false, collapsed: false, editing: false, cells: ["accid.flat", "not.a.sign"], props: { cell: "medium", scale: 100, grid: true } }],
      options: { singleClick: true, onlyOne: false },
    });
    assert.deepEqual(loaded.palettes[0].cells, ["accid.flat"]);
  },
  search_filters_by_label_or_short_name() {
    const hits = searchSymbols("flat");
    assert.ok(hits.includes("accid.flat"));
    assert.equal(searchSymbols("").length, 0);
    assert.ok(searchSymbols("Mx").includes("note.maxima"));
  },
};

const name = process.argv[2];
const fn = tests[name];
if (!fn) {
  console.error("unknown palette model test: " + name);
  process.exit(2);
}
fn();
