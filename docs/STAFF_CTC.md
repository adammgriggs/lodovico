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

## What it was trained on

The reader learns a curriculum. First it sees synthetic staves drawn by
`tools/symbols/synth.py` (Bravura and our own period shapes for the signs,
Cormorant Garamond for the words under the staff). Those drawings now include
the four mistakes from the Sinfonie 1610 trial: a fusa flag beside a minim
head, runs of rests, a coloured breve, and a breve next to a sharp.

Then it sees real staff strips cut from the owner's stored 1610 Sinfonie page
and the 1597 / 1617 Gabrieli prints. Those scans and transcriptions stay
outside git. Training reads only the printed signs: in the LilyPond file,
`\sa` is a printed accidental; `\ed`, `\rpt` and the modern edition pictures
are never labels. A held-out split of real staves is kept back so the accuracy
figure is not measured on staves the weights already saw.

No page from MODE, JRP, SEILS or IMSLP was used. The file is `staff-ctc-1`,
small enough to run on a CPU. When ONNX Runtime is not installed (as on the
newest Python, until a wheel exists), the same file runs through Lodovico's
own NumPy reader.

To cut the real strips (outside the repository) and train again, with the
same caps every time:

```bash
python tools/symbols/real_strips.py --src /path/to/viadana-training --out /tmp/lodovico-real-strips
python tools/symbols/train_ctc.py --real-dir /tmp/lodovico-real-strips --max-steps 3000 --patience 4 --install
```

Training stops at 3000 steps, after about ten minutes, or when the validation
token-error rate has not improved for four checks.

The comparison with the symbol-box reader on the tagged pages in this
repository is printed by:

```bash
python tools/symbols/benchmark_recognisers.py
```

On the frozen tagged pages (101 symbols; the eval half is 74), the line
reader still matches none of them at IoU 0.5, against 60 of 74 for the
symbol-box reader on the eval pages (51 of those the right class). The line
reader now proposes more boxes than the first Week 1 run, but the boxes are
still too loose for that IoU test. On clean synthetic staves it has not
trained on, token accuracy rose from about 10.5% to about 14.1%, and the
token-error rate fell from 0.868 to 0.823. On the held-out real staves the
token-error rate fell from 0.979 to 0.969. This is still a small network
(about 143,000 weights). The symbol-box reader remains the one to use on a
real page. The line reader is the one that can later learn from corrections,
which is what the adaptation setting is for.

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
  `staff-ctc-1` file is never modified.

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
`lodovico profiles`). The read-only `base` profile is never trained: branch a
new profile first, or pass `--auto-branch`. Saving a `.lodovico` file does
not pack profile weights yet.

## Files

| File | What it is |
|---|---|
| `src/lodovico/symbols/ctc.py` | Run the line reader |
| `src/lodovico/symbols/agnostic.py` | The token names (shape and staff position) |
| `src/lodovico/symbols/semantic.py` | From those tokens to pitch and duration |
| `src/lodovico/symbols/learn.py` | Adaptation on the active profile, reset, and the short fine-tune |
| `src/lodovico/symbols/profiles.py` | Named profiles, including the read-only base profile |
| `src/lodovico/symbols/metrics.py` | Recognition counts and snapshots over time |
| `src/lodovico/symbols/models/staff-ctc-1.onnx` | The original network |
| `tools/symbols/train_ctc.py` | Train it again (synthetic curriculum, optional real strips, step and patience caps) |
| `tools/symbols/real_strips.py` | Cut labelled strips from stored print scans; writes outside git |
| `tools/symbols/benchmark_recognisers.py` | Compare the two readers on the tagged pages |
