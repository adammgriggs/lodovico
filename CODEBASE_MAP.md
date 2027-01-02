# Lodovico codebase map

A one-page index of where things live. Lodovico is a work in progress
(usable around February 2027). Scope: printed white mensural partbooks and
choirbooks. Handwritten manuscripts are out of scope for now.

## Root

| Path | Job |
| --- | --- |
| `README.md` | What Lodovico is, how to install it, how to use it |
| `CODEBASE_MAP.md` | This index |
| `NOTICE-RIGHTS.md` | All rights reserved |
| `pyproject.toml` | Package name `lodovico`, CLI `lodovico`, optional `onnx` extra |
| `docs/` | Manual, editions, staff reader, staff exchange, default-style training and rules, and the code tour |
| `docs/SOURCES.md` | The printed books, scans and fonts Lodovico uses, with their libraries and licences |
| `.github/workflows/install.yml` | Linux CI: install check and the default tests |

## Python package `src/lodovico/`

| Path | Job |
| --- | --- |
| `__init__.py` | Version and project-format number |
| `cli.py` | Command line (`lodovico serve`, `detect`, `export-mscz`, `export-ly`, `update`, …) |
| `dev_updater.py` | TEMPORARY development updater: check GitHub main, install the zip, stamp the commit |
| `filedialogs.py` | Native open/save dialogs through tkinter, topmost so they sit above the browser |
| `project.py` | Create, open, save and repair a project folder |
| `ops.py` | Shared project changes used by the command line and the local service |
| `worker.py` | Run risky work in a helper process that stays alive between pages |
| `imaging.py` | Decode images and PDF pages, with size and time limits |
| `tiles.py` | Build the zoomable page pictures the screens ask for |
| `collation.py` | Books, sources, page order and the working set of pages |
| `model.py` | Checked project data: pages, regions, piece metadata, underlay syllables, figured-bass slots. Optional yes/no symbol marks (`heeded`, `key_signature`, `stem_up`) share one list of allowed classes, MEI tokens, and error texts |
| `mei.py` | Read and write the project's MEI file |
| `archive.py` | Pack and unpack a `.lodovico` project file |
| `staves.py` | Turn confirmed staff symbols into reader tokens; drop duplicate strips |
| `exchange.py` | Fetch published exchange staves, keep the access key in the user settings folder, pack and upload checked batches |
| `importer.py`, `iiif.py`, `library.py` | Bring page images in |
| `detect.py`, `layout.py` | Find staves and suggest layout regions |
| `clefs.py` | Keep opening clefs of one voice in step, inherit reader clefs, flag a person-entered mismatch |
| `custos.py` | Lock a custos to the next staff's first pitch, and flag a mismatch or a missing custos |
| `symbols/` | Find and name notation symbols |
| `symbols/detector.py` | Symbol-box reader: find boxes on each staff strip |
| `symbols/runner.py` | Run an ONNX model: ONNX Runtime if installed, otherwise the NumPy runner |
| `symbols/numpy_onnx.py` | Built-in CPU runner used when ONNX Runtime is missing |
| `symbols/run.py` | Find symbols on a project page and store suggestions: whole-staff reader by default, symbol-box reader as the second choice |
| `symbols/ctc.py` | Run the single included whole-staff reader, `staff-ctc-2`, and identify saved copies of removed readers |
| `symbols/inksnap.py` | Slide each reader box sideways onto nearby ink, then move each rest onto the ink under it |
| `symbols/profiles.py` | Named recognition profiles: read-only `base-mensural`, branch, blank, rename; move saved profiles to the current whole-staff reader |
| `symbols/learn.py` | Continuous learning on the active mutable profile |
| `symbols/metrics.py` | Recognition counts, confused pairs, and timestamped snapshots |
| `pitch/` | Staff position, clef, key signature, accidentals |
| `rhythm/` | Mensural durations, ligatures, triple-metre rules |
| `voice.py` | Join rhythm and pitch into one voice reading |
| `meaning/` | Shared musical meaning for every exporter |
| `meaning/score.py` | Dots, accidentals, clef/key changes, ligatures, metadata, lyric syllables |
| `underlay/` | Read printed lyric underlay, match a language list, align syllables to notes |
| `underlay/ocr.py` | Tesseract wrapper, with a plain fallback when Tesseract is missing |
| `underlay/lexicon.py` | Swappable language dictionaries and historical spelling |
| `underlay/align.py` | Attach each syllable to the nearest minim-or-longer note |
| `underlay/learn.py` | Spelling and alignment corrections on the mutable profile |
| `editions/write_mscz.py` | Thin MuseScore 3.6.2 writer on top of `meaning/` |
| `editions/write_ly.py` | LilyPond writer: music as a variable above `\score`, default mensural template |
| `editions/ly_template.py` | LilyPond template placeholders, validation and substitution |
| `editions/ly_store.py` | Saved LilyPond export presets in the user settings folder |
| `editions/lilypond.py` | Read LilyPond files into a shared reading, including rest override/revert and bare-duration repeats |
| `editions/ly_layout.py` | Choose LilyPond music line breaks after the tokens are known; the writer then omits a repeated pitch on each line |
| `service.py` | Starts the local web API: safety checks, shared tools, and `create_app()` |
| `service_models.py` | Request bodies for the local web API |
| `routes/` | Route groups: pages, regions, symbols, editions, desktop dialogs and updates, staff exchange, and session/import/jobs |
| `fsio.py` | Crash-safe writes, the user settings folder, and the check that a page image is unchanged |
| `web/static/` | Built screens (from `web/`) |

## Screens `web/src/`

The built files live in `src/lodovico/web/static/` after `npm run build` in `web/`.

| Path | Job |
| --- | --- |
| `main.tsx` | Start the screens, the menu bar, the page dialog, and the temporary update banner |
| `menubar.tsx` | File, Edit, View and Help menus, with native file dialogs. File › Staff exchange stores the repository and key. View › Panes lists every pane; Facsimile and Fair copy stay open |
| `dialogs.tsx` | Menu-bar dialogs: import pages, export, piece details, licences, check project, About |
| `exchange.tsx` | Staff-exchange dialog, next-staff fetch, and sending a checked batch |
| `pagedialog.tsx` | Compact page control and the Pages pop-up |
| `updatebanner.tsx` | TEMPORARY banner when a newer Lodovico is on GitHub |
| `anchors.ts` | Intuitive click anchors for every placeable symbol |
| `dirty.ts` | Unsaved-changes marker for the window title and close prompt |
| `unsaved.tsx` | Save / Don't save / Cancel dialog used before close, quit, open and new |
| `facsimile.tsx` | Re-exports the page viewer |
| `viewer/facsimile.tsx` | Coordinator: tools, page image, pointer editing; one follow routine for keyboard steps and Fair copy clicks; moving a box keeps the score overlay and uses the same ink fit as placing a symbol |
| `viewer/facsimileKeys.ts` | Keyboard shortcuts for the facsimile pane |
| `viewer/viewport.ts` | Zoom, pan, mini inset, staff-anchored follow |
| `viewer/inset.ts` | Mini-inset click mapping and staff-band centring, without the page viewer |
| `viewer/interaction.ts` | Drag, Xfig-style carry, nudge, machine-read test |
| `viewer/overlays.tsx` | Boxes, hover shadow, score overlay, underlay syllables and links |
| `glyphs/draw.tsx` | Parmesan and Petrucci drawings shared by the facsimile, Fair copy, and Palette; also the engraved natural and the proportion figures |
| `glyphs/figures.ts` | Numeral 2 and 3 outlines drawn from Josefin Sans (SIL OFL 1.1) |
| `glyphs/natural.ts` | Period natural redrawn as a clean engraved outline |
| `staff.ts`, `staffpane.tsx` | Fair copy, the bottom staff pane: confirmed symbols of the current piece; later staff-start clefs and key signatures only when they change; custos signs left out; bar lines drawn |
| `glyphs/set.ts` | Internal glyph-set lookup for the staff pane; register a set and change the one choice; defaults to Parmesan |
| `viewer/contextmenu.tsx` | Right-click menu on the facsimile and on symbol boxes |
| `panels.tsx` | Re-exports the smaller panes so older imports keep working |
| `panels/pages.tsx`, `panels/regions.tsx`, `panels/jobs.tsx`, `panels/shortcuts.tsx`, `panels/rights.tsx` | One file per smaller pane: pages (including multi-select and removing pages), regions and symbol corrections (including the text of a text region), jobs, shortcuts and pane keys, and the licence form |
| `panels/lilypond-template.tsx` | LilyPond export template window: presets, placement choices, preview |
| `progress.tsx` | Tucked-away learning-progress drawer (metrics and profiles) |
| `keymap.ts`, `palette.ts` | Shortcuts, including pane keys, and the list of palette symbols, including the semifusa rest |
| `paletteui.tsx`, `palettemodel.ts` | Palette tab: named collapsible palettes, search, and the saved palette layout |
| `glyphs/` | Parmesan outlines from LilyPond's Emmentaler font, with source and licence; `draw.tsx` draws them; `set.ts` is the staff pane's glyph-set lookup |
| `workspace.ts`, `workspaceplace.ts` | Pane layout; closed panes stay closed across restarts; View › Panes and the pane keys reopen a pane at its saved place; Pages and Palette share the left-hand tabs; Staff sits under the facsimile |
| `project.ts` | Project actions shared by the panels, including undo |
| `store.ts` | Shared store the panes subscribe to: project, page, selection |
| `api.ts` | Calls to the local Lodovico service; failures become plain messages |
| `noteinput.ts` | Keyboard note entry, including a semifusa rest |
| `lodovicofile.tsx` | Save and open a `.lodovico` file |
| `snap.ts` | Staff snap up and down; `validRestPositions`, `nearestRestPos`, `stepRestPos` and `moveRestBox` limit rests to allowed lines inside the staff; `moveNoteBox` snaps a note by its head; sideways placement is free unless Alt asks inkfit.ts to snap to ink |
| `inkfit.ts` | Best-fit of a click or a move onto nearby page ink |

## Tests and tools

| Path | Job |
| --- | --- |
| `tests/` | Default pytest suite (stress, live and browser tests are extra) |
| `tests/fixtures/` | Public sample pages and ground truth |
| `tools/` | Evaluation and training helpers, not needed to run the app |
| `tools/extract_parmesan.py` | Rebuild the shipped Parmesan outlines from Emmentaler; not needed to run the app |
| `tools/extract_proportion_figures.py` | Rebuild the shipped 2 and 3 outlines from Josefin Sans; not needed to run the app |
| `tools/symbols/synth.py` | Draw synthetic staff strips, including varied prints, historical accidentals and optional real paper textures |
| `tools/symbols/make_default_strips.py` | Engrave default-style training strips with LilyPond 2.26; retry overlapping signs |
| `tools/symbols/degrade_strips.py`, `combine_strips.py` | Age generated strips; combine batches into a sorted training folder |
| `tools/symbols/check_metre.py`, `check_melodies.py`, `check_dataset.py` | Check metre, melody, overlapping signs and missing files in generated strips |
| `tools/symbols/convert_transcription.py` | Turn a LilyPond transcription of one real staff into labels |
| `tools/symbols/convert_lodovico.py` | Turn a Lodovico `.lodovico` transcription of one real staff into labels |
| `tools/symbols/intake_staves.py` | Add a zip of checked exchange staves to the real-strip training folder |
| `tools/exchange/publish.py` | Publish licence-checked staff crops to the exchange queue |
| `tools/exchange/collect.py` | Collect uploaded exchange bundles into the real-strip folder |
| `tools/symbols/train_ctc.py` | Train `staff-ctc-2` (separate shape and position answers) with step and time caps and early stopping |
| `tools/symbols/score_ctc.py` | Score saved readers on labelled strips |
| `tools/symbols/real_strips.py` | Image helpers for stored prints; automatic labelling disabled |
| `tools/symbols/benchmark_recognisers.py` | Compare the line reader and the symbol-box reader |
