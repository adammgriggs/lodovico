# Rebuilding the default-style training sets and the reader

Run these commands from the top folder of the repository on Linux, with
Lodovico and its training extras installed (`pip install -e ".[train]"`).
Rendering requires **LilyPond 2.26**; the recorded sets used LilyPond 2.26.0.
Put `lilypond` on the command path, or pass `--lilypond /path/to/lilypond`
to the generator and the transcription converter.

Keep all generated and real data outside the repository. `DATA` below is any
lasting folder of your choice. None of the training pictures, transcriptions
or labels are stored in git.

## 1. Prepare paper textures

The ageing step needs a collection of blank paper textures. Make one from
scanned pages that you are allowed to use:

```bash
DATA="$HOME/lodovico-data"
mkdir -p "$DATA"
python tools/symbols/synth.py --paper-dir "$DATA/public-scans" --build-paper-cache "$DATA/paper" --crop-count 2000 --workers 4
```

The recorded training sets used 2,000 grey pieces, each 512 by 100 pixels,
cut from blank areas of public-domain facsimiles digitised by e-rara and the
Bavarian State Library. The collection's SHA-256 fingerprint is
`3e47915f85f898a55b81f0446b830718d4533368bebbe3590ca29526c80511fa`.
Use that same collection for identical aged pictures. Another collection gives
different textures while leaving the music and labels unchanged.

## 2. Generate, age and check three batches

| Batch | Strips | Generation seed | Ageing seed | File prefix |
| --- | ---: | ---: | ---: | --- |
| default-v1 | 1,800 | 5001 | 5002 | default |
| default-v2 | 1,800 | 6001 | 6002 | default-v2 |
| default-v3 | 1,800 | 7001 | 7002 | default-v3 |

```bash
make_batch() {
  name="$1"; seed="$2"; prefix="$3"
  python tools/symbols/make_default_strips.py --out "$DATA/$name" --n 1800 --seed "$seed" --jobs 8 --prefix "$prefix" || return 1
  python tools/symbols/degrade_strips.py "$DATA/$name" --fraction 0.7 --seed "$((seed + 1))" --jobs 6 --paper "$DATA/paper" || return 1
  python tools/symbols/check_dataset.py "$DATA/$name"
}
make_batch default-v1 5001 default &&
make_batch default-v2 6001 default-v2 &&
make_batch default-v3 7001 default-v3
```

Each batch has three separate folders of note: `train/` holds the training
mixture, `train-clean/` holds untouched copies, and `INDEX.json` lists every
picture and its labels. About 70% of the training pictures are aged. Ageing
leaves a few pictures clean when the effect would remove too much ink; the
recorded batches contained 1,221, 1,226 and 1,212 aged pictures. Ligatures are
off by default and were not used in these batches. Use a new output folder for
each new batch, because logs left by an earlier batch would affect the checks.

`check_dataset.py` runs the metre, melody and overlap checks together.
The metre and melody checks can also be run separately with
`check_metre.py` and `check_melodies.py`. Pass `--exclude OTHER_FOLDER`
to `check_dataset.py` to make sure no picture is shared with a test set.

Finish ageing before combining batches, because a combined folder may share
its picture files with the original batches:

```bash
python tools/symbols/combine_strips.py --out "$DATA/combined-12" "$DATA/default-v1" "$DATA/default-v2"
python tools/symbols/combine_strips.py --out "$DATA/combined-123" "$DATA/default-v1" "$DATA/default-v2" "$DATA/default-v3"
```

The combined index is sorted before training.

## 3. Make a separate test set

```bash
python tools/symbols/make_default_strips.py --out "$DATA/default-test" --n 40 --seed 98765 --jobs 8 --prefix default-test
python tools/symbols/degrade_strips.py "$DATA/default-test" --fraction 0.5 --seed 87656 --jobs 6 --paper "$DATA/paper"
```

The original 40-strip test set used these seeds and was kept apart from
training. Never pass the test folder to the trainer as training data: everything
given through `--lily-dir` is used for training.

## 4. Train

```bash
export OMP_WAIT_POLICY=PASSIVE MALLOC_MMAP_THRESHOLD_=134217728 MALLOC_TRIM_THRESHOLD_=-1

train_chunk() {
  n="$1"; data="$2"; lr="$3"
  name=$(printf 'chunk%02d' "$n")
  previous=$(printf 'chunk%02d' "$((n - 1))")
  if [ -e "$DATA/run/$name" ]; then echo "$name already exists"; return 1; fi
  set --
  if [ "$n" -gt 1 ]; then set -- --from-checkpoint "$DATA/run/$previous/last-checkpoint.pt"; fi
  python -u tools/symbols/train_ctc.py --lily-only --lily-dir "$DATA/$data" --workers 3 --threads 5 --batch 16 --eval-every 250 --patience 8 --max-steps 500 --max-seconds 9000 --seed "$((5000 + n))" --lr "$lr" --out "$DATA/run/$name" "$@"
}

for n in $(seq 1 13); do train_chunk "$n" default-v1 0.002 || break; done
for n in $(seq 14 19); do train_chunk "$n" combined-12 0.001 || break; done
for n in $(seq 20 24); do train_chunk "$n" combined-123 0.001 || break; done
```

This follows the recorded run: 24 chunks of 500 steps, or 12,000 steps in all,
with 16 strips per step. The first chunk starts with new weights. Each later
chunk continues from the **final** weights of the previous chunk,
`last-checkpoint.pt`. Within every chunk the learning rate falls smoothly to
zero. The first 13 chunks start at 0.002. Later chunks start at 0.001, when more
fresh strips are added. Reduce the rate and add fresh data, or stop, when the
training error becomes very small while scores on held-out strips stop improving.

The trainer checks progress every 250 steps in these commands and stops a chunk
early after eight checks without improvement. It chooses `best-checkpoint.pt`
by adding the accuracies on its fixed synthetic validation set and on any real
validation strips. With `--lily-only`, it uses no real strips for either
training or that choice. Early stopping within a chunk does not by itself stop
the outer loop, so score the chunks and stop between stages if necessary.
To try a shorter experiment, run fewer chunks.

For a longer single run, increase `--max-steps` and add, for example,
`--save-every 500`. The trainer then saves `step-0500.pt`, `step-1000.pt` and
so on, and writes the training error to `losses.csv`. Every run remains subject
to the trainer's limits of 25,000 steps and 150 minutes.

### Mixing in real printed strips

Without `--lily-only`, the trainer can mix newly drawn synthetic pictures,
saved default-style strips and real printed strips. For example:

```bash
python tools/symbols/train_ctc.py --lily-dir "$DATA/combined-123" --lily-fraction 0.6 --real-dir "$DATA/real" --real-fraction 0.2 --phase-b-from-start --from-checkpoint "$DATA/run/chunk19/best-checkpoint.pt" --lr 0.001 --max-steps 500 --out "$DATA/mixed"
```

Real validation strips are never used for a training step.

## 5. Score

```bash
python tools/symbols/score_ctc.py "$DATA"/run/chunk*/best-checkpoint.pt --data "$DATA/default-test" --out "$DATA/scores.json"
python tools/symbols/score_ctc.py "$DATA/run/chunk19/best-checkpoint.pt" --data "$DATA/real" --split val
```

The scorer counts the fewest symbols that must be added, removed or changed to
turn the reader's answer into the correct one. Each strip scores one minus that
count divided by the number of correct symbols, but never less than zero.
The overall score weights each strip by its length. `full` requires both the
shape and the staff position to be correct; `shapes` compares shapes only;
`exact` counts strips with no mistakes at all.

In the recorded run, chunk 19 had the best full score on the four real
validation staves (68.9%), and chunk 24 had the best full score on the
default-style test set (74.3%). With so few real validation staves, a small
change in that score should be treated cautiously. Choose between checkpoints
on held-out data, not on the training strips.

## 6. Label real staves from transcriptions

Automatic division of a complete voice across several printed staves is
disabled, because guessing the staff boundaries and clefs produced wrong labels.
Prepare one picture and one JSON record for each real staff, stored outside
the repository:

```text
real/
  INDEX.json
  train/
    example-s01.png
    example-s01.json
  val/
```

A record contains `id`, `split` (`train` or `val`), `file` (for example
`train/example-s01.png`) and `tokens`. `INDEX.json` contains the same records
in an `items` list. The trainer reads that list when the index exists.

Write one LilyPond transcription for each staff. Give the music in a block
named `music`, and write out the clef actually printed:

```lilypond
\version "2.26.0"
music = { \clef "mensural-c3" \cadenzaOn f'1 fis'!1 \sa fis'1 g'1 \bar "||" }
```

Then convert it:

```bash
python tools/symbols/convert_transcription.py "$DATA/transcriptions/example-s01.ly" --strips-dir "$DATA/real" --out "$DATA/transcriptions"
```

The converter matches the file name to the strip, or reads a header comment,
or uses `--strip ID`. It writes a separate `example-s01.owner.json` beside the
original record and leaves the original unchanged. Review the printed
differences and the comparison picture. To train on or score against the new
labels, copy the approved `tokens` into the corresponding record and into
`INDEX.json`.

- Line breaks, invisible spacers and custodes produce no labels. One file is
  always one staff, even if the transcription wraps it across several lines.
- An accidental is labelled when the note is followed by `!`, when it is
  preceded by the marker `\sa`, or when LilyPond would print it anyway.
  Repeat the marker on every note where the print repeats the accidental.
- Accidentals that the editor only suggests are not labelled unless the note
  explicitly carries `!` or `\sa`.
- Signs the reader has no label for are listed in the converter's report and
  left out.

The comparison picture is optional: `--no-render` writes only the label and
does not need LilyPond. `--no-copy` leaves the transcription where it is.

## 7. Intake of staves from the staff exchange

When a staff has been checked in Lodovico through the staff exchange, the
maintainer collects the uploaded zip. The zip uses format
`lodovico-exchange` version 1. It holds `INDEX.json`, `strips/<id>.png`,
`images/<id>.png` and `CHECKSUMS.sha256`. Reader profiles and earlier
learning are not included. The older `lodovico-staves` zip is no longer
read.

Add that zip to the real-strip folder:

```bash
python tools/symbols/intake_staves.py "$DATA/exchange/bundle.zip" --real-dir "$DATA/real"
```

The collect tool does the same intake after it downloads each zip from
`incoming/`:

```bash
python tools/exchange/collect.py --real-dir "$DATA/real"
```

`--dry-run` prints the report and writes nothing. The tool opens the zip
carefully (no paths outside the bundle, size limits, no links), checks the
checksums and the index, and refuses any item whose licence is not
PDM-1.0 or CC0-1.0 or whose tokens are not in the reader's vocabulary.
Copies already in the pool, and near-copies, are dropped. A labelling
conflict (the same picture with different tokens) is listed so a person
can check it.

The split is by source: every staff of one source stays on one side.
`DIR/SPLIT.json` remembers that choice. A source already present keeps its
side. A new source goes to val with 20% probability, otherwise train.
Each accepted staff is copied to `DIR/train` or `DIR/val` with `id`,
`split`, `file`, `tokens` and the provenance fields from the export, and
`DIR/INDEX.json` is updated.

The LilyPond transcription route in section 6 is still the way to label a
staff that was not checked in Lodovico.
