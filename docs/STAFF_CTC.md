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

Only synthetic staves drawn by `tools/symbols/synth.py` (the same drawings the
symbol-box model uses: Bravura for the signs, Cormorant Garamond for the words
under the staff). No page from MODE, JRP, SEILS or IMSLP was used, and none of
the hand-tagged fixture pages was used to choose the weights. The file is
`staff-ctc-1`, small enough to run on a CPU. When ONNX Runtime is not installed
(as on the newest Python, until a wheel exists), the same file runs through
Lodovico's own NumPy reader.

The comparison with the symbol-box reader on the tagged pages in this
repository is printed by:

```bash
python tools/symbols/benchmark_recognisers.py
```

On the frozen tagged pages (101 symbols; the eval half is 74), the run that
produced `staff-ctc-1` found essentially none of them: 0 matched at IoU 0.5,
against 56 of 74 for the symbol-box reader on the eval pages (49 of those the
right class). On clean synthetic staves it has not trained on, about 6% of
tokens match exactly and the sequences are only roughly alike. It does
sometimes name the clef. This is a first, small network (about 143,000
weights, trained on a few hundred synthetic staves). The symbol-box reader
remains the one to use on a real page. The line reader is the one that can
later learn from corrections, which is what the adaptation setting is for.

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

The adapted copy lives in the project folder. Saving a `.lodovico` file does
not pack that folder yet; copy `models/` yourself if you move the project by
the packed file, or train again after opening it.

## Files

| File | What it is |
|---|---|
| `src/lodovico/symbols/ctc.py` | Run the line reader |
| `src/lodovico/symbols/agnostic.py` | The token names (shape and staff position) |
| `src/lodovico/symbols/semantic.py` | From those tokens to pitch and duration |
| `src/lodovico/symbols/learn.py` | The per-project copy, reset, and the short adaptation |
| `src/lodovico/symbols/models/staff-ctc-1.onnx` | The original network |
| `tools/symbols/train_ctc.py` | Train it again from synthetic staves |
| `tools/symbols/benchmark_recognisers.py` | Compare the two readers on the tagged pages |
