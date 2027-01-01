# Reading a whole staff

Lodovico has two ways to read the symbols on a staff. You choose which one to use.
The choice is kept with the project. New projects use the whole-staff reader
(`staff-ctc-2`), which is also the default in the shipped `base-mensural` profile.
The symbol-box reader (`symbols-1`) remains available as the second choice.

## The two readers

**Symbol boxes** looks at the staff and proposes a box and a name for each sign
separately. That is the reader described in `docs/SYMBOL_MODEL.md`.

**Whole staff** looks at the staff from left to right, the way a person reads a
line, and writes down a sequence of signs. Each sign is named only by what it
looks like and where it sits on the staff: a minim on the middle line, a C clef
on the second line, a barline. It does not, by itself, decide the sounding pitch
or how long the note is in the mensural count. A second step does that, using
the same pitch rules and the same duration rules of the `late16` profile
that Lodovico already uses for every print.

After the reader names each sign, Lodovico slides the box sideways onto nearby
ink of a plausible size, and keeps the staff position the reader named.

That split — first the ink, then the musical meaning — is the one described in
the published work of Jorge Calvo-Zaragoza and colleagues (a recurrent network
trained with CTC on a line of music) and in the agnostic / semantic distinction
discussed for systems such as MuRET. The program here was written from scratch.
No code, model or page from MuRET, Audiveris or Aruspix was copied or consulted.

## How to choose a reader

In the screens, the Regions pane has a **Reader** menu:

* **Whole staff** — the default reader, which reads each staff as a line.
* **Symbol boxes** — the second reader, which finds each sign separately.

Or from the command line:

```bash
lodovico staff-ctc use PROJECT staff-ctc
lodovico staff-ctc use PROJECT detector
lodovico symbols PROJECT --recogniser detector
```

`--recogniser` applies to that one run. Add `--remember` to save the choice in
the project. `lodovico staff-ctc status PROJECT` says which reader is selected,
whether adaptation is on, and whether this project has its own adapted copy.

The line reader ignores staves you have already checked or corrected. It will
not replace those.

## Upgrading from an earlier reader

There is now only one included whole-staff reader. Earlier whole-staff readers
have been removed. When Lodovico starts after an upgrade, projects that name an
earlier whole-staff reader use the new one. The saved project records this change
the next time you save it. Existing projects that chose **Symbol boxes** keep
that choice, because the symbol-box reader is still available.

The shipped `base-mensural` profile receives the new reader automatically.
Personal profiles keep their names, their links to projects, their training
history and their symbol-box weights. Copies of earlier shipped whole-staff
readers inside personal profiles are replaced by the new reader. If you adapted
a personal reader from the previous two-part network, that personal adaptation
is still used; choose **Reset reader** to replace it with the new reader.
Personal readers made with the first whole-staff network can no longer run.
Their files are kept, unused, in the `retired-readers` folder inside the same
profile, and the profile switches to the new reader. An untrained blank profile
remains untrained.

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

The included whole-staff reader is **Lodovico whole-staff reader**, version
**staff-ctc-2-real05-chunk17**, dated 31 December 2026.

It first learned only from synthetic staff strips engraved with LilyPond. It
then continued for 17 runs of up to 500 steps, using a mixture of real and
synthetic strips. The chosen weights were saved halfway through the seventeenth
run. About one quarter of each batch in this second stage came from 12 real
printed strips labelled by hand. The other three quarters came from 7,200
synthetic strips in the default style. Four real strips were kept aside for
checking, and three more from other prints were added as a further check.
None of these seven real strips was used for training. The training and
checking staves come from printed partbooks of 1539 to 1616. The three
further test strips come from Morales 1546, Marenzio 1584 and Mussi 1620.
The books are listed in [SOURCES.md](SOURCES.md). The real scans and their
labels are held privately and are not distributed with Lodovico.

Training tools can also draw new synthetic staves with `tools/symbols/synth.py`
(Bravura and our own period shapes for the signs, Cormorant Garamond for the
words under the staff). These vary in spacing, ink weight, staff-line thickness,
slight tilt and curl, noise, and breaks in the ink. By default, the training
tool first uses only synthetic staves (phase A), then adds real printed staves
(phase B).

Training reads only the printed signs: in the LilyPond file,
`\sa` is a printed accidental; `\ed`, `\rpt` and the modern edition pictures
are never labels. In the MuseScore transcription, only explicitly written
accidentals become labels. A held-out split of real staves measures accuracy.

No page from MODE, JRP, SEILS or IMSLP was used. The files are named `staff-ctc-2`;
the description in `staff-ctc-2.json` records the version and date.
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

The included reader improves on real prints compared with the previous
candidate, which was proposed but not merged into the main version of Lodovico.
Its score on the default-style synthetic test fell.

| Test set | New reader: shape and position | New reader: shape only | Previous candidate: shape and position | Previous candidate: shape only |
| --- | ---: | ---: | ---: | ---: |
| Four real printed staff strips used for checking | 88.7% | 89.6% | 81.1% | 86.8% |
| Three real strips from prints not used for training | 73.3% | 76.7% | 41.7% | 50.0% |
| Forty synthetic strips in the default style | 75.5% | 77.3% | 97.6% | 97.8% |

The full score requires both the shape and the position on the staff to be
correct. The scores count added, missing and wrong symbols against the number
of symbols in the correct reading. This version was chosen from 18 training runs
by adding together its full scores on the four checking strips and the three
additional real strips. The default-style synthetic test did not influence that
choice. Because both real-print sets helped choose the reader, and because both
are small, results on other pages may be lower. Always check its suggestions
against the page.

These figures measure the network and its decoder. In the app, an extra check
uses the width of a sign to distinguish breves from sharps, and can change some
of the results.

The model description also records results on another, older set of synthetic
drawings made by `tools/symbols/synth.py`. The included reader is much weaker
on those drawings: 7.8% for clean drawings and 6.0% for aged ones. It learned
from LilyPond engravings and real prints rather than from that older drawing
style.

The network has 1,310,492 learned values. Its portable ONNX file is 5,243,856
bytes (about 5.0 MiB), and its PyTorch file is 5,250,761 bytes. Both come with
Lodovico as ordinary files inside the package; no separate download is needed.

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
* The result is a file in the active recognition profile's folder. The installed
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
