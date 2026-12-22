# Symbol model `symbols-1` (first, rough model)

Private, all rights reserved by the project owner. Clean-room: written from scratch; no
code, models or data from Audiveris or Aruspix (or their forks).

## What it is

* A small anchor-free detector (centre heat-map, box size and offset per class), 0.30 M
  parameters, 1.2 MB as ONNX (opset 17). Code: `tools/symbols/model.py`.
* It works on one staff at a time. The staff found by the staff finder is cut out and
  straightened (`src/lodovico/symbols/strips.py`: 10 px per staff space, 3 spaces above and
  below), the model looks at the strip, and the boxes are mapped back to the page.
* 42 classes (`src/lodovico/symbols/classes.py`): white and coloured notes, rests, C/F/G
  clefs, eight mensuration signs, three proportion figures, flat/sharp/natural, dot, custos, bar lines, repeat sign.
* It runs on the CPU with onnxruntime, in Lodovico's helper process, under the usual memory
  cap and a time limit (`src/lodovico/symbols/run.py`). The file is checked against the
  SHA-256 in `symbols-1.json` before loading; a missing or damaged model gives a plain
  message, not a crash.

## How it was trained

* **Synthetic strips only** (`tools/symbols/synth.py`): glyphs from the Bravura font
  (SMuFL, SIL OFL 1.1), lyrics in Cormorant Garamond (OFL), dots, bar lines and repeat
  signs drawn by our own code. Degradations: wavy and broken staff lines, ink spread,
  faded symbols (removed from the labels too), woodcut-like blobs, paper texture and
  grain, show-through of a back page, specks, skew, curvature, low resolution,
  binarisation, JPEG, contrast. Deterministic from a seed.
* No real page was used for training: no IMSLP page, no owner file, no eval page.
* 7,000 steps of 16 strips 512 px wide, AdamW with a one-cycle learning rate (2e-3),
  seed 0, about an hour on 8 CPU cores (`tools/symbols/train.py`). Exact library versions
  are in `requirements-train-lock.txt` (`pip install -e ".[train]"`).
* **Choosing the checkpoint:** checkpoints every 1,000 steps were compared on the
  *train-split* pages only (Frottole 2r and 13v, 25 sure symbols), by right-class F1;
  the rule was fixed before looking. Step 3000 won (dev F1 0.73; the others 0.55 to 0.68).
  With so few dev symbols this choice is noisy. (While the tools were being tested, the
  eval figures of an earlier checkpoint, step 2000, were printed once. They played no
  part in the choice.)

## How well it does (frozen eval split, `tools/symbols/eval_symbols.py`)

Two eval pages: the ÖNB colour photograph of Gabrieli 1597 Cantus p. 27 (61 symbols) and
BSB Frottole I 28v (13 symbols). 74 symbols in all, at threshold 0.3.

| | IoU ≥ 0.5 | IoU ≥ 0.3 |
|---|---|---|
| detection recall (found / tagged) | **0.757** | 0.838 |
| detection precision (right place / detections) | **0.747** | 0.827 |

* Right class among the matched symbols: **0.907**. Right class and place among the sure
  tagged symbols: **0.731**.
* Per page (IoU ≥ 0.5): Gabrieli ÖNB 49 of 61 found, 65 detections; Frottole 28v 7 of 13,
  10 detections.
* All 101 tagged symbols (this includes the 27 dev symbols used to choose the checkpoint):
  recall 0.743, precision 0.789, right class among matched 0.903.
* About 7 ms per staff with two CPU threads, after loading the model.

Per class on the eval split (IoU ≥ 0.5; unsure symbols count for detection only):

| class | tagged | detected | right | precision | recall |
|---|---|---|---|---|---|
| note.minima | 34 | 36 | 32 | 0.89 | 0.94 |
| note.semiminima | 10 | 10 | 7 | 0.70 | 0.70 |
| note.fusa | 2 | 2 | 0 | 0.00 | 0.00 |
| note.semibrevis | 6 | 9 | 6 | 0.67 | 1.00 |
| dot | 4 | 3 | 0 | 0.00 | 0.00 |
| clef.C | 3 | 3 | 3 | 1.00 | 1.00 |
| note.longa | 2 | 1 | 1 | 1.00 | 0.50 |
| accid.flat | 1 | 3 | 0 | 0.00 | 0.00 |
| accid.sharp | 1 | 0 | 0 | – | 0.00 |
| barLine | 1 | 0 | 0 | – | 0.00 |
| barLine.double | 1 | 1 | 0 | 0.00 | 0.00 |
| custos | 1 | 0 | 0 | – | 0.00 |
| mensur.C.slash | 1 | 0 | 0 | – | 0.00 |
| others (false detections) | 0 | 5 | 0 | 0.00 | – |

The false detections: note.brevis, note.minima.colored, rest.brevis, a rest on the sharp
(now read as a minim rest) and repeat.sign, 1 each. The class mistakes: fusae read as
minims (2), minims read as fusae (2), and a semiminim read as a coloured minim (1).

**Corrections to the eval tags (2026-12-01, owner review).** On the Gabrieli page, two fusae
on staff 1 had been tagged as semiminims, and two semiminim rests on staff 9 as minim rests.
Both are fixed, with entries in SPLIT.json CHANGES. symbols-1 had been scored before the
fix; it was rescored, not changed or re-chosen. The overall figures did not move. Per class,
semiminima recall went from 0.58 to 0.70, and fusa is new (2 tagged, 0 right).

**Rest check.** After the model, every rest is checked by shape and position on the staff
(`src/lodovico/symbols/rests.py`). A flag to the right of the stroke makes it a semiminim
rest; a flag to the left, a fusa rest. A block hanging from a line is a semibreve rest, and
a plain stroke standing on a line is a minim rest. A block about a full space tall or more
is a breve rest. A clear shape overrides the model's class. The model's own class is kept
in `cls_model` and the reason in `rest_check`, in the page analysis. Box size alone does
not tell these rests apart.

On the eval pages, the thin rest boxes match the tags poorly. At IoU ≥ 0.3, 3 rests match:
the model has 2 right, and 3 after the check. Over all pages, 4 match: 2 right from the
model, 4 after the check. All 7 tagged rests on the Gabrieli page are recognised from their
tagged boxes (`tests/test_rests.py`). These are very small numbers.

**Note check (2026-12-01).** After the model, every minim, semiminim, fusa and coloured minim
is checked on the page (`src/lodovico/symbols/notes.py`): the head is hollow or filled (its
fill between the outermost ink, and how light its centre is against the outline), and the
stem's far end is plain or flagged (how much wider than the stem a row there is). A hollow
head is a minim; a filled head with a plain stem a semiminim (a coloured minim stays one, the
same shape); a filled head with a flag a fusa. Anything in between keeps the model's class,
marked unsure; the model's class is kept in `cls_model` and the reason in `note_check`.
The thresholds come from the owner's Iubilemus partbooks (1 441 small notes aligned with the
owner's edition; the pages are not stored and were not used for training), at about 18 px a
space. On the frozen eval pages class accuracy on matched symbols went from 0.907 to 0.944
(all pages 0.903 to 0.931); fusa 0/2 to 1/2, minima 32/34 to 33/34, semiminima 7/10 to 6/10
(one now read as a coloured minim, the same shape; one as a fusa: a stem touching a smudged
line). The flag is the weaker measure: about 1 fusa in 6 is left to the model.

**Duplicate notes (2026-12-01).** The model sometimes reports one note twice: a semibreve on
a minim's head, or two stemmed boxes on one note (Iubilemus partbooks: 74 semibreves and 27
minims with nothing in the edition). A semibreve box lying 60 % inside a stemmed note's box
is the same note: if a stem at least 1.5 spaces long leaves the head, the stemmed reading
stays, else the semibreve; of two stemmed boxes with IoU over 0.5 the stronger stays. The
kept note lists the other in `duplicates`. Eval detection precision at IoU 0.5 went from
0.747 to 0.778 (all pages 0.789 to 0.815), recall unchanged.

**Sharps read as rests (2026-12-01).** The 1597 partbooks print the sharp as a small
hourglass free in a space; the model read it as a semiminim or fusa rest. The rest check now
calls a sign at least 0.48 spaces wide and 0.45-0.8 tall that touches neither line of its
space a sharp (`accid.sharp`), and the pitch reader applies it.

**Read this honestly.** The eval set is small, and minims are almost half of it. The
figures for notes are encouraging for a model that has seen no real page. Everything rare
is weak: dots, accidentals, bar lines, custodes, mensuration signs. The figures for those
classes rest on one to four examples each. On real pages the model also makes false
detections on library stamps and on initials (see the screenshot of Frottole 2r). The
next steps are real training pages (BSB PDM pages, owner pages) and a larger tagged set.

## Files

* `src/lodovico/symbols/models/symbols-1.onnx` and `symbols-1.json` (the model card: checksum,
  classes, input, training, and the full eval output). `tests/test_symbols.py` checks that
  the card's figures are what the eval tool gives today.
* To re-train: `python tools/symbols/train.py RUN_DIR`, choose a checkpoint with
  `tools/symbols/eval_symbols.py MODEL --split train`, then
  `python tools/symbols/install_model.py CHECKPOINT --run-dir RUN_DIR`.

### Accidentals split between classes

The model sometimes splits one sign between the accidental classes. Iubilemus Cantus m57: a
flat scored 0.28 flat and 0.27 natural, neither over the 0.3 threshold, so the flat was lost.
`decode` therefore also pools the scores of flat, sharp and natural:
* a pooled peak over the threshold whose best class is below it is kept as that class, marked
  `rescued` and `unsure`;
* it is ranked by its own class score, so an ordinary detection on the same spot wins;
* pooling gives only a flat or a sharp, never a natural. On the tagged pages a pooled
  "natural" was a missed breve, and naturals are rare in these prints.

The eval figures are unchanged by it.

### Notes off the staff

A "note" whose box lies wholly more than 0.9 of a space below the bottom line (or above the
top line) needs a ledger line: a row of ink running past the head on both sides. Without one it
is dropped (`drop_off_staff_notes`), and the note before it lists it in `off_staff`. On the
Iubilemus parts this removed three things read as semibreves: the capital C of the text under
the last Octavus staff, "ij" under the Bassus, and the handwritten page number 27. The eval
figures are unchanged.

### Where the head is (pitch)

The head's middle is the middle of the block of rows wider than the stem
(`pitch.staffpos.head_y`). On 1 550 notes of the Iubilemus parts paired with the edition,
this is 0.04 steps high on average with a spread of 0.11 steps. Three cases are now handled:
* **The box is narrower than a head** (under 0.75 of a space). The model's box may cut the
  head, so the head is measured in a window one space wide and half a space longer at both
  ends (Cantus m57, Octavus m143).
* **A staff line runs through a slanted head.** Taking out the line keeps only what the rows
  above and below it share. A slanted head's edges are at different columns there, so the
  head was split in two. Where that keeps less than half of both rows' extent, the extent on
  the line rows is the mean of the two rows (Altus m87, Septimus m149, Bassus m49).
* **A fusa's flag** is a block as wide as the head at the other end of the stem, but only to
  the right of it. When there are two blocks, the head is the one that reaches left of the
  stem (Septimus m50).

### Rests (Iubilemus, 1597 partbooks)

The alignment with the edition found 127 rests missed and 37 read with the wrong value: the
largest error. Measured on the rests paired with the edition (about 280):
* **minim rest**: a stroke standing on a line, its foot often 0.2-0.3 spaces through the line.
  The check allowed only 0.2, so most minim rests stayed the model's breve or semiminim rest.
  Now up to 0.35 below (a semibreve rest, which hangs from a line, is tested first).
* **semibreve rest**: hangs from a line, about 0.6-0.75 of the space below it.
* **breve rest**: reaches from a line to the next (bottom 0.9 or more below the line), or is
  about 1.5 spaces tall.
* **longa rest**: a stroke across two spaces (longa imperfecta, 8 minims in C) or three
  (perfecta). The model read the two-space stroke as a bar line.
* **the print's sharp**: an X filling a space, touching both lines, about twice as wide as a
  rest stroke all the way down and with no flag. The model read it as a semiminim or fusa
  rest. A sharp right after the clef and right before a note at its own position is that
  note's accidental, not a signature (`pitch.read`).

`reststrokes.recover_rests` runs after the model (and in the eval): a `barLine` shorter than
3.3 spaces becomes a rest by its height; a free-standing vertical stroke inside the staff that
no detection covers (0.12-0.45 of a space wide, 0.5-3.3 tall, no ink beside it) becomes a rest
when its shape names one clearly, replacing a `dot` on it. Each says why in `rest_check` and
carries `found_by: "rest strokes"`.

The edition often writes a run of rests with other signs than the source (semibreve + longa +
semibreve as longa + breve). The alignment calls a rest-only run of equal length on both sides
`rests_regrouped` and counts it with the agreements.

On the frozen eval split this raised detection precision at IoU 0.5 from 0.778 to 0.792 and
recall from 0.757 to 0.770, with class accuracy unchanged (0.944).

### Dots

On ~110 dots after a note in the Iubilemus parts (paired with the edition), every real dot
sits in a space (its middle 0.38-0.57 of the way down) and at most 0.4 of a space right of the
note's box. `dots.check_dots` leaves out a `dot` on a staff line or more than 0.45 of a space
from the note (listed in the note's `loose_dots` with the reason); `dots.find_dots` adds a
small solid blob in a space right after a note head that no detection covers (`found_by:
"dots"`). Iubilemus: dots read where the edition has none 27 -> 9, dots missed 46 -> 23. The
frozen eval split is unchanged; on all tagged pages recall at IoU 0.5 rose 0.762 -> 0.772.

### A sharp read as a black semibreve

A 'semibreve' (plain or coloured) whose box is under 0.8 of a space wide and whose ink is the
print's X-shaped sharp (wide all the way down; no flag, or arms on both sides alike) is the
sharp (`detector.check_small_head`; Iubilemus Quintus m60). A source accidental now belongs
only to a note at most three signs and four spaces after it (`pitch.read`): before, the
symbols' list order was used and a sharp half a staff earlier could reach a note.

### Note heads the model left out

`lodovico.symbols.heads.find_square_heads` (after the rest pass, before the dot checks) closes the
ink with a kernel of about a third of a space (with the staff lines taken out), opens it with half
a space so only head-sized blocks remain, and looks at each block 0.7-1.6 spaces across that no
detection covers, that is not next to a clef and not at the staff end (the custos):

* as wide at its top and bottom rows as in the middle (0.8 or more): a square head; a stroke more
  than a space up or down from it makes it a long, else a breve;
* else a filled lozenge: with a stem of 1.5 spaces or more from its point (not its side: a stem at
  the side is a long whose head printed faint) it is a semiminim, and the note check names its value.

Iubilemus: missed notes 45 -> 28. Frozen eval: R50 .770 -> .784, P50 .792 -> .795, right-class
recall .761 -> .776; all tagged pages R50 .772 -> .782, P50 .821 -> .814 (one more detection).
