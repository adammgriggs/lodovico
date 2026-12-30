# Correcting the symbol reading (GAB-10)

Lodovico's reader will always miss or misread some symbols: a faint rest, a framed final
long, a sharp read as a note. The correction tools let the person fix the reading in the
screens. Every correction is kept with its provenance, survives the reader running
again, can be undone, and is exported as training data.

## In the screens

| Action | Default key | Notes |
|---|---|---|
| Add symbol tool | E | Brings the Palette to the front. Pick the type there, then click the symbol or drag a box round it |
| Note input on / off | N | Letters become pitches. Escape leaves it. See the manual. |
| Next region | Tab | This used to be N |
| Change type | palette button | With a symbol selected (Select tool) |
| One step up / down | ↑ / ↓ | Notes, accidentals, custodes. In note input, Ctrl+↑ / Ctrl+↓ is an octave. |
| Back to measured position | M | Clears the position the person set |
| Longer / shorter value | Alt+↑ / Alt+↓ | Notes and rests (maxima … semifusa, including the semifusa rest). In note input, 3–9 and ` choose the value directly. |
| Dot after a note | D | Adds a dot right of the head, or removes the one there. In note input the key is . |
| Heeded / unheeded | F | Selected accidental (heeded is the default). In note input, F is the pitch F; − = ' are flat, sharp and natural. |
| Key signature / not | (none) | Selected accidental: follow Lodovico's reading (default), key signature, or not key signature. |
| Flip stem | (none) | Selected minim, semiminim, fusa or semifusa: turn the stem the other way. |
| Delete a false detection | Delete | Stays rejected when symbols are found again |
| Undo / redo | Ctrl+Z / Ctrl+Shift+Z | Puts provenance back exactly |

Every key can be changed in the Shortcuts pane. Each palette type also has an
action there with no key yet, so a favourite type can be given one.

A click places a box of about the symbol's size: notes 1.3 × 1.1 staff spaces,
accidentals 0.9 × 2.2, and so on. The click snaps to the nearest line or space
(ledger positions included) and that staff position is stored. A clef snaps to
the nearest line, and the stored position is the clef's line (0 = bottom line,
so 0 is C1, 2 is G2, 4 is F3, 6 is C4 or F4). A rest, dot, fermata or signum
stores the same kind of position, but only as the place it was drawn: the pitch
reader, the MuseScore export and the semantic step ignore it, and the rest's
duration stays the one named by its class. Holding Alt while clicking keeps
the raw sideways place of the pointer. The sign still snaps up or down onto
a line or a space.

Sideways, a click looks at the ink near the pointer and slides the sign onto
that ink. A note uses only a note-head window, so a stem cannot pull it. If
no ink is found, the click is kept.

A dragged box is the symbol's own box, and its pitch is measured from the ink.

## Placement of rests

When you add or move a rest, Lodovico uses only positions that fit that rest
within the five staff lines. A semibreve rest hangs from a line. Minim,
semiminim, fusa and semifusa rests stand on a line. A breve rest fills one
space, and a longa rest fills two spaces between lines. The maxima rest spans
three spaces between lines.

Select a rest and use **Rest position** in the Regions pane to choose from its
allowed positions. The ↑ and ↓ keys move it to the next allowed position.
Changing the kind of rest moves it to the nearest position allowed for the new
kind. Older projects open with their saved positions unchanged; an older rest
moves to an allowed position only when you move or change it. Undo restores its
previous position. Perfect and imperfect longa rests look the same and have
separate palette buttons.

TODO: ligatures (`ligature.recta`, `ligature.obliqua`) are not snapped. One staff
step cannot describe several notes, or the slope of an oblique. They still sit
where you click. They need their own placement later.

The Regions pane shows what Lodovico reads for the selected symbol now, for example
"Reads d3 · staff 9, position 0 (set by you)". It also shows where the symbol came
from: "Found by symbols-1 (82%), corrected … — was note.minima", or "Added by you".

## In the project

A correction is an ordinary symbol region (`Region` in `model.py`) with these fields:

| Field | Meaning |
|---|---|
| `origin` | `symbols-1` (found by the model), `user` (box dragged), `user-click` (placed by a click), `""` (drawn as a region) |
| `status` | A corrected suggestion becomes `confirmed` |
| `edited` | UTC time of the last correction, `2026-12-01T15:11:59Z` |
| `was` | The class the model gave, if the person changed it |
| `pos` | The staff position the person set (0 = bottom line, 8 = top line, −12…20). For a note, accidental or custos this is the pitch. For a clef it is the clef's line. For a rest, dot, fermata or similar sign it is only where the sign is drawn, and it is not a pitch. |
| `heeded` | Accidentals only: true or false as the person set it; absent = default |
| `key_signature` | Accidentals only: true = key signature, false = not a key signature; absent = follow Lodovico's reading |
| `stem_up` | Stemmed notes only (minim, semiminim, fusa, semifusa, including coloured): true = stem up, false = stem down; absent = follow the printed box |
| `intent` | `reading` (Lodovico misread the page; the whole-staff reader may learn it) or `emendation` (the source is wrong; never used for training). See `docs/STAFF_CTC.md`. |

In project.mei these go into the zone's `@type`, for example
`symbol cls:note.semibrevis conf:0.82 origin:symbols-1 edited:2026-12-01T15:11:59Z was:note.minima`.
A rebuild from the MEI restores them. All values are validated on every save, and the
MEI is checked against the MEI 5.1 schema.

## When the reader runs again

* Suggestions from the same origin are replaced. Confirmed regions, which include every
  corrected or added symbol, are never touched.
* A deleted found symbol is a rejection. A new suggestion of the same kind that overlaps
  it (IoU > 0.5) is dropped.
* The reading (`lodovico.reading.page_reading`, `GET /api/p/{h}/pages/{pid}/reading`)
  puts the page's symbol regions on the staves found. The person's `pos` overrides the
  measured position, their `heeded` overrides the settings, and their
  `key_signature` decides whether that accidental belongs to the signature.

## API

* `POST /api/p/{h}/regions` with `kind: "symbol"`, `cls`, `origin` (`user` /
  `user-click`), and optionally `pos`, `heeded` and `key_signature`: add a symbol.
* `PATCH /api/p/{h}/regions/{id}`: change `cls`, `box`, `pos` (null = measured),
  `heeded` (null = default), `key_signature` (null = follow the reading), or `step` (±1…8 from the current position). Add
  `restore: {status, edited, was}` to put a region back exactly (undo).
* `DELETE /api/p/{h}/regions/{id}`: delete.
* `GET /api/p/{h}/pages/{pid}/reading`: the reading now.
* `POST /api/p/{h}/export/training` with `{out}`: the training export (below). The
  folder must be outside the project.

Bad input is refused with a plain message and never crashes the service. The API and
`ops.update_region` are fuzzed (tests/test_corrections.py, tests/test_webapi_fuzz.py).

## Training data

`lodovico dataset`, or Project › Training data in the screens, exports:

* each annotation with its provenance: `origin`, `edited`, `corrected` (a model
  detection the person changed), `change` (`added` / `changed`), `was`, `pos`,
  `heeded`, and `approx_box` for click-placed boxes;
* `corrections.json`: every correction in one list, deletions included;
* `lodovico_negatives` in the annotation files: rejected suggestions and deleted
  detections, as hard negatives.
