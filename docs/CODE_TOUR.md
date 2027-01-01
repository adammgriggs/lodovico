# A guided tour of Lodovico

This tour is for a musician who wants to see how one scanned page becomes a
MuseScore file. You do not need to be a programmer. Read the files in the
order below, and keep one printed page in mind — for example a Gabrieli
partbook page.

Lodovico is a work in progress. A usable first release is estimated around
February 2027. The present work is printed white mensural partbooks and
choirbooks. Handwritten manuscripts are out of scope for now.

## 1. What the project is

Start with `README.md`. Lodovico keeps your original files untouched, stores
rectangles on each page (staves, notes, rests, clefs), and writes a reading
you can correct.

`NOTICE-RIGHTS.md` says the project is private and all rights are reserved.

## 2. Where a page is kept

Open `src/lodovico/project.py`. A project is a folder: originals, working
images, a manifest, and an MEI file of regions.

`src/lodovico/model.py` is the checklist for that data. A region is a box on
a page. A symbol region also has a class such as `note.semibrevis` or
`clef.C`. The piece block can hold title, composer, source and similar notes.
Empty slots are already reserved for lyric syllables and figured-bass figures.

## 3. Finding the staves

`src/lodovico/layout.py` looks at the grey page image and finds five-line
staves, even when the lines are faint or gently curved. `src/lodovico/detect.py`
saves that analysis with the page and suggests layout boxes (music, text,
initials). You accept, edit or reject those suggestions on the screens.

## 4. Finding the notes

`src/lodovico/symbols/run.py` looks only along the staves that were found.
The model itself is an ONNX file. `src/lodovico/symbols/runner.py` runs it:
if ONNX Runtime is installed it uses that; otherwise it uses the built-in
NumPy runner in `numpy_onnx.py`. The answers are the same.

Each found symbol becomes a dashed suggestion. You confirm or correct it.

To see how the whole-staff reader is taught, read
[REBUILD_TRAINING.md](REBUILD_TRAINING.md) and then
`tools/symbols/make_default_strips.py`, which engraves the default-style practice strips.

## 5. Reading pitch and rhythm

`src/lodovico/pitch/` decides which line or space a note sits on, which clef
is in force, and how accidentals and the key signature change the sounding
pitch.

`src/lodovico/rhythm/` decides the written value of each note and rest,
including dots, colouration and ligatures. In triple metre a breve is worth
three semibreves.

`src/lodovico/voice.py` walks the staves in order and joins those two
readings into one voice: a list of events (clef, time sign, note, rest, bar
line).

## 6. Shared musical meaning

`src/lodovico/meaning/score.py` is the layer every exporter should use. It
folds a dot into the note before it, applies an accidental to the following
note and its same-pitch repeats, writes a clef or key signature only when it
changes, and keeps ligatures as a numbered group. Lyric and figured-bass
slots sit on each note, empty until that work begins.

## 7. MuseScore export

`src/lodovico/editions/write_mscz.py` does not invent musical rules. It asks
the meaning layer for the reading, then writes a MuseScore 3.6.2 file:
dotted values, a double bar where the source has one, red colour on
accidentals outside the key signature, ligature brackets, and figured-bass
figures when they are present.

From the command line: `lodovico export-mscz "My project" voice.mscz`.

## 7b. LilyPond export

`src/lodovico/editions/write_ly.py` uses the same meaning layer and writes a
LilyPond file. The notes live in a variable above `\score`; the template in
`editions/ly_template.py` only calls that variable. Saved presets live in
`editions/ly_store.py`. `editions/lilypond.py` reads LilyPond files back in.

From the command line: `lodovico export-ly "My project" voice.ly`.
`lodovico ly-templates list` shows the saved presets.

## 8. The screens

`web/src/viewer/facsimile.tsx` is the page viewer. Zoom and the mini inset
are in `viewport.ts`. The click mapping for that inset, and the staff-band
maths used when the view follows a staff, are in `inset.ts`. Keyboard steps
and a Fair copy click share one follow routine: sideways a step stays in a
middle band and a click centres; up and down both follow the staff. Moving
and resizing boxes — including click to pick up and click to put down — are
in `interaction.ts`. A move uses the same ink fit as placing a sign, and the
score overlay follows the box. Boxes and the Add-Symbol shadow are overlay
layers in `overlays.tsx`. The Regions pane in `web/src/panels/regions.tsx`
shows the reading of the selected symbol, lets you edit the text of a text
region, and lets you choose the reader and the recognition profile.
`web/src/workspace.ts` keeps Facsimile and Fair copy open and remembers where
each other pane was last. Pane keys live with the other shortcuts.

## 9. Suggested reading order

1. `README.md`
2. `CODEBASE_MAP.md`
3. `src/lodovico/project.py` and `model.py`
4. `src/lodovico/layout.py` then `symbols/run.py` and `symbols/runner.py`
5. `src/lodovico/pitch/`, `rhythm/`, `voice.py`
6. `src/lodovico/meaning/score.py`
7. `src/lodovico/editions/write_mscz.py`
8. `web/src/viewer/`
