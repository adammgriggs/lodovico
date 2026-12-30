# Reading a whole staff

Lodovico has two ways to read the symbols on a staff. You choose which one to use.
The choice is kept with the project. The original choice, and the one that stays
unless you change it, is the symbol-box reader (`symbols-1`).

## The two readers

**Symbol boxes** looks at the staff and proposes a box and a name for each sign
separately. That is the reader described in `docs/SYMBOL_MODEL.md`.

**Whole staff** looks at the staff from left to right, the way a person reads a
line, and writes down a sequence of signs. Each sign is named only by what it
looks like and where it sits on the staff: a minim on the middle line, a C clef
on the second line, a barline. It does not, by itself, decide the sounding pitch
or how long the note is in the mensural count. A second step does that, using
the same pitch rules and the same late-16th-century duration rules Lodovico
already uses for everything else.

That split — first the ink, then the musical meaning — is the one described in
the published work of Jorge Calvo-Zaragoza and colleagues (a recurrent network
trained with CTC on a line of music) and in the agnostic / semantic distinction
discussed for systems such as MuRET. The program here was written from scratch.
No code, model or page from MuRET, Audiveris or Aruspix was copied or consulted.

## How to turn it on

In the screens, the Regions pane has a **Reader** menu:

* **Symbol boxes** — the original reader.
* **Whole staff** — the line reader.

Or from the command line:

```bash
lodovico staff-ctc use PROJECT staff-ctc
lodovico symbols PROJECT --recogniser staff-ctc
```

`--recogniser` applies to that one run. Add `--remember` to save the choice in
the project. `lodovico staff-ctc status PROJECT` says which reader is selected,
whether adaptation is on, and whether this project has its own adapted copy.

The line reader ignores staves you have already checked or corrected. It will
not replace those.

## How staff-ctc-2 reads a staff

The network first finds small visual patterns in the picture through five
convolution layers, with 32, 64, 96, 128 and 128 channels. It then reads the
resulting sequence from left to right and from right to left, twice, through
two stacked recurrent layers of 192 units in each direction.

Two output layers give separate answers at every step: which shape is present,
and which staff position it occupies (from -4 to 12). Separating the questions
lets the network learn each shape once instead of learning a different combined
answer for every position. The reader merges repeated shape answers and removes
the blank steps between signs. For each sign with a position, it takes the
position at the step where that shape was most certain. The joined result uses
the same tokens as before, such as `note.minima@6` and `barLine`.

During training and adaptation, the first part of the lesson compares the whole
sequence of shapes. The second finds the most likely place for each known shape
and teaches the position there. Barlines, mensuration signs and proportions
have no staff position and are left out of that second part.

## What it was trained on

The reader learns a curriculum. First, in phase A, it sees only synthetic staves
drawn by `tools/symbols/synth.py` (Bravura and our own period shapes for the signs,
Cormorant Garamond for the words under the staff). Six worker processes draw new
staves for every batch of 16. Half are clean and half imitate aged paper. They
vary in spacing, ink weight, staff-line thickness, slight tilt and curl, noise,
and breaks in the ink. Flats, sharps and naturals use sixteenth-century printed
shapes; the natural is a square form with tall upright strokes. The drawings
also keep the four difficult cases from the Sinfonie 1610 trial: a fusa flag
beside a minim head, runs of rests, a coloured breve, and a breve next to a sharp.

Phase B begins when accuracy on the fixed synthetic validation set reaches 60%,
or after 8,000 steps. That set contains 200 clean and 200 aged synthetic staves
drawn independently of training. In phase B, real printed strips make up one
fifth of each batch. The real strips come from the owner's 1610 Sinfonie page
and the 1597 and 1617 Gabrieli prints. Those scans and transcriptions stay
outside git. Training reads only the printed signs: in the LilyPond file,
`\sa` is a printed accidental; `\ed`, `\rpt` and the modern edition pictures
are never labels. In the MuseScore transcription, only explicitly written
accidentals become labels. A held-out split of real staves measures accuracy.

No page from MODE, JRP, SEILS or IMSLP was used. The file is `staff-ctc-2`.
When ONNX Runtime is not installed (as on the newest Python, until a wheel
exists), the same file runs through Lodovico's own NumPy reader.

Prepare real strips one staff at a time, outside the repository, and label
each with `tools/symbols/convert_transcription.py`. The former automatic
division of a voice across staves in `tools/symbols/real_strips.py` is disabled:
it guessed staff boundaries and assumed C3 or F3 clefs, which produced incorrect
labels. To train with prepared real strips:

```bash
python tools/symbols/train_ctc.py --real-dir /path/to/lodovico-real-strips --install
```

Training uses Adam with a learning rate starting at 0.001 and decreasing along
a cosine curve. Use `--lr` to choose another starting rate. By default it checks
both validation sets every 500 steps and keeps the checkpoint with the highest
sum of synthetic and real token accuracy. Accuracy counts the fewest added,
missing and changed symbols, so one missing symbol does not make the rest of
the staff count as wrong. The report also gives accuracy for shapes alone. It stops
after six checks without improvement, at 25,000 steps, or after 150 minutes.
A step that takes more than 20 seconds is reported with the widths of its strips.
On Linux, drawing workers start from a separate fresh process, which avoids
workers stopping while waiting for a lock copied from the main process.

## Training on the default style

`tools/symbols/make_default_strips.py` uses LilyPond 2.26 to engrave labelled
strips in the **default style**, following [melodic rules](DEFAULT_STYLE_MELODY.md)
and [printing conventions](PRINTING_CONVENTIONS.md).
`tools/symbols/degrade_strips.py` then makes most of them look like old paper.
These tools do not change the packaged reader or the `base-mensural` profile
unless a new model is explicitly installed.

| Option of `train_ctc.py` | Effect |
| --- | --- |
| `--lily-dir DIR` | Load saved LilyPond strips for training |
| `--lily-fraction F` | Use this share of each phase-B batch for those strips (default 0.25); real strips take their share first |
| `--lily-only` | Train from the first step entirely on the saved LilyPond strips, with no real strips |
| `--lr RATE` | Set the starting learning rate |
| `--save-every N` | Save the current weights every N steps and record training error in `losses.csv` |

Every run saves both `best-checkpoint.pt`, the weights that scored best during
that run, and `last-checkpoint.pt`, the weights at the final step.
`tools/symbols/score_ctc.py` scores saved checkpoints on any labelled set.
See [REBUILD_TRAINING.md](REBUILD_TRAINING.md) for the complete commands and seeds.

The comparison with the symbol-box reader on the tagged pages in this
repository is printed by:

```bash
python tools/symbols/benchmark_recognisers.py
```

## Continuing training with real paper textures

Add `--from-checkpoint PATH` to continue from previously learned weights. The
continuation starts a new cosine learning schedule at 0.0005, unless `--lr`
sets another value. Use a separate
output folder to preserve the earlier run. With `--phase-b-from-start`, real
printed strips and any saved LilyPond strips are included from the first step, and `--real-fraction` sets
their share (0.2 by default; the continuation run uses 0.3).

To use the texture of old paper, first cut blank pieces from facsimile pages:

```bash
nice -n 10 python tools/symbols/synth.py --paper-dir /path/to/facsimiles --build-paper-cache /path/to/paper-crops --crop-count 2000
```

The cutting tool finds the boundary between dark ink and light paper on each
whole page and discards pieces with more than 3% dark pixels. It also favours
margins and rejects pieces containing clearly darker marks, reducing the chance
that unlabelled printed notes enter training. Giving the trainer
`--paper-dir /path/to/paper-crops` places 60% of its synthetic training strips
on these pieces, varying brightness, contrast and blur and adding faint
show-through. The fixed validation strips remain unchanged. Paper caches stay
outside the repository.

## Results of staff-ctc-2

Training stopped at the time limit after 8,770 steps. The packaged model is the
best checkpoint, from step 8,500 in phase B. On fresh synthetic staves it reads
57.0% of symbols correctly (60.7% clean, 52.5% aged). On the 45 held-out real
printed strips it reads 3.36% correctly. The previous staff-ctc-1 read 15.9% of
synthetic symbols and 1.5% of real-print symbols. This reader is therefore still
experimental, and the symbol-box reader remains the default.

The network has 1,310,492 learned values. Its portable ONNX file is 5,243,856
bytes (about 5.0 MiB), and its PyTorch file is 5,250,761 bytes. The NumPy runner
took a median of 34.5 ms to run the network on one real printed strip, 528 pixels
wide and reduced to 64 pixels high.

## Adapting a project (off unless you turn it on)

**Adapt this project** in the Regions pane, or:

```bash
lodovico staff-ctc learn PROJECT on
```

While that is on, and the whole-staff reader is the one selected:

* After you correct a **misreading** (Lodovico read the page wrongly), a short
  training run starts in the background. You can cancel it in the Jobs pane.
  It does not run on the screen's own thread, and a stuck run is stopped by the
  usual time limit.
* It learns from that staff, plus a few earlier staves of the same kind, plus
  a small reminder of the original synthetic staves so it does not forget the
  alphabet.
* It then reads again only the staves you have **not** checked and **not**
  corrected.
* The result is a file in the project's `models/` folder. The installed
  `staff-ctc-2` file is never modified.

**Reset reader** (or `lodovico staff-ctc reset PROJECT`) deletes that copy and
goes back to the original.

A damaged adapted file is not used. Lodovico says so in plain words and reads
with the original instead.

What counts as something to learn from:

* A staff you **mark as checked** (`Mark staff N checked` on a selected symbol,
  or `lodovico staff-ctc check PROJECT --page p-0001 --staff 1`). Checking means
  you looked and the reading is right. A staff you simply have not edited is
  not checked, and it is not used.
* A correction you mark **Lodovico misread this**. Changing a sign does this
  automatically.

What never trains the reader:

* **The source is wrong.** That is an editorial emendation: the print or
  manuscript itself is mistaken. The region records `intent: emendation`. The
  sign the page actually shows (kept in `was`, when you changed the class) is
  not replaced in the training label by the editorial reading. The separate
  sic / corr records are not training data either.

`lodovico regions set PROJECT r-0001 --intent reading` or `--intent emendation`
is the same choice from the command line.

Adaptation needs the training libraries (`pip install -e ".[train]"`). Without
them, Lodovico tells you so and leaves the reader unchanged.

The adapted copy lives in the active recognition profile (see
`lodovico profiles`). Lodovico supplies the read-only base-mensural profile (the shipped readers for early printed mensural music).
It is never trained: branch a new profile first, or pass `--auto-branch`.
This profile was formerly called `base`. The new name distinguishes it from a
planned second notation family, an orchestral-part reader. Older projects and
profile folders switch to `base-mensural` automatically. Saving a `.lodovico` file does
not pack profile weights yet.

## Files

| File | What it is |
|---|---|
| `src/lodovico/symbols/ctc.py` | Run the line reader |
| `src/lodovico/symbols/agnostic.py` | The token names (shape and staff position) |
| `src/lodovico/symbols/crnn_torch.py` | The two-part network, shared training loss, and ONNX export |
| `src/lodovico/symbols/semantic.py` | From those tokens to pitch and duration |
| `src/lodovico/symbols/learn.py` | Adaptation on the active profile, reset, and the short fine-tune |
| `src/lodovico/symbols/profiles.py` | Named profiles, including the read-only base-mensural profile |
| `src/lodovico/symbols/metrics.py` | Recognition counts and snapshots over time |
| `src/lodovico/symbols/models/staff-ctc-2.onnx` | The original network |
| `tools/symbols/train_ctc.py` | Train it again (synthetic curriculum, optional default-style or real strips, step and patience caps) |
| `tools/symbols/make_default_strips.py` | Engrave default-style strips with LilyPond 2.26 and retry overlapping signs |
| `tools/symbols/degrade_strips.py` | Age generated strips while keeping labels unchanged |
| `tools/symbols/check_dataset.py`, `check_metre.py`, `check_melodies.py` | Check generated strips for errors of metre, melody and overlapping signs |
| `tools/symbols/combine_strips.py` | Combine generated batches into one sorted folder |
| `tools/symbols/convert_transcription.py` | Turn a LilyPond transcription of one real staff into labels |
| `tools/symbols/score_ctc.py` | Score saved readers on labelled strips |
| `tools/symbols/real_strips.py` | Find and read staves in images; automatic labelling is disabled |
| `tools/symbols/benchmark_recognisers.py` | Compare the two readers on the tagged pages |
