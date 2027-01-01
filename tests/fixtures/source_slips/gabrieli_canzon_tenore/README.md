# Source slip: Gabrieli, Canzon Septimi & Octavi Toni a 12, Tenor opening

A real test case for the **later** detection of errors in the source. Nothing
detects these yet. The data model (corrections, with *sic*/*corr*, responsibility
and a note) is ready for them, and this folder records the expected answer.

## The file (not in git)

The scan was supplied privately, so it is **not committed** and must never
go into a dataset or be shared. Its licence is recorded as *privately supplied, private*.

* Looked up as `gabrieli_canzon_tenore.pdf` in the folder given by
  `LODOVICO_PRIVATE_FIXTURES`. The test is skipped when that folder or file is missing.
* SHA-256: `a04df7c5517b270ee3354ee4451b5aa0e1a17d9515529ea3a6490a3f90b5b95a`.
* 3 509 870 bytes, 12 pages, one per partbook: Cantus, Altus, Tenor, Bassus,
  Quintus … Duodecimus. Page 3 is the Tenor and page 11 the Undecimus.

`tests/test_source_slips.py` is skipped when the file is missing. If the file is
present but its checksum differs, the test fails.

## The passage

The Tenor (Primus Chorus), page 3, first staff: notes 1 to 6 after the
mensuration sign.

| | LilyPond | Pitches |
|---|---|---|
| **Printed** (diplomatic, always kept) | `\relative d' { d1 d2 d b e c1 }` | D4 D4 D4 B3 E4 C4 |
| **Editor's reading** (accepted) | `\relative d' { d1 d2 d g, e' c1 }` | D4 D4 D4 G3 E4 C4 |
| Block shift of notes 3–4 (**wrong**, an earlier misreading) | `\relative d' { d1 d2 b g e' c1 }` | D4 D4 B3 G3 E4 C4 |

The editor's reading changes **one note**: note 4 is G3, not the printed B3. In the
editor's words: G3 is "a fifth below the D, then up a sixth to E".

As a correction this is type `pitch`, target note 4, interval −2 (diatonic steps, so a
third down), `resp` is the editor, and the note gives the reason. The printed notes
stay as recognised.

An earlier version of this note took the note to mean that notes 3 and 4 move down
a third together. That was a misreading. It is kept in `expected.json` as a wrong
candidate.

## LilyPond spelling

The editor wrote the reading as `\relative d' { d1 d2 d g e' c1 }`. Read literally in
`\relative` mode, each note is placed nearest the one before. So `g` after D4 gives G4,
and `e'` then gives E5. The editor's words fix the pitches as G3 and E4. With a comma,
`\relative d' { d1 d2 d g, e' c1 }` gives exactly D4 D4 D4 G3 E4 C4. We record that
spelling and the editor's own words.

## What this means for the design

* The search for a corrected reading tries single notes **and** short spans of two or
  more consecutive notes moved by the same interval. Here the right answer is a
  single note, and the block shift is a wrong candidate.
* It must rank the editor's reading (note 4, B3 to G3) **above** the block shift of
  notes 3–4. The other parts give evidence for the ranking, as well as the part itself.
* Every candidate is offered as a *proposed* correction with its reasons. It is never
  applied silently.

`expected.json` holds the same facts in machine-readable form.
