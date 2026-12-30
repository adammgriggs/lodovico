# Symbol recognition: plan

**Status (2026-12-01):** steps 1 to 3 are done, except the classical baseline. The first
model and its figures are in `docs/SYMBOL_MODEL.md`.

Private, all rights reserved by the project owner. Clean-room: no code, models or data
from Audiveris or Aruspix (including the DDMAL and jeschkies forks) are looked at or used.

## 1. What it has to do

For each staff that layout detection has found, find every notation symbol and give:

* its class, from the MEI mensural vocabulary in `src/lodovico/vocab.py`;
* its box;
* a confidence.

Pitch is worked out afterwards from where the symbol sits against the traced staff lines.
That is geometry, not learning. Mensural reading (ligatures, perfection, alteration,
coloration) comes after that, and is rule-based.

Everything recognised is a **suggestion**, as layout regions are now. The diplomatic
reading is kept. Corrections stay editorial (sic/corr, resp, note) and are never applied
silently.

## 2. Data we may use

| Source | Use | Status |
|---|---|---|
| BSB Frottole pages (IIIF, PDM-1.0) | train and eval | allowed; 4 fixture pages |
| IMSLP | none; link only | not used |
| Owner-private files (e.g. the canzon partbooks) | none; tests only, kept outside git | never |
| A page of unknown licence | none | removed from the fixtures |
| JRP, SEILS (non-commercial) | none | not used |
| MODE | none | deferred |

There are no large tagged sets. The owner can tag some himself later, in the existing UI
(region kind *symbol* plus a class). `lodovico dataset` exports only drawn or accepted
regions with a recorded licence. It splits by source and freezes the split in `SPLIT.json`.

## 3. The tagged set now (`tests/fixtures/symbols/`)

* 101 symbols on 4 pages, read by hand from 4x crops and tightened to the ink by
  `tools/refine_symbol_boxes.py`. Every box was checked on an overlay.
* 9 symbols are marked *unsure*. They are mostly rests whose length is not clear from the
  print.
* The split is frozen by page:
  * **eval**: Gabrieli 1597 p. 27 (staves 1 and 9; 61 symbols) and Frottole 28v
    (13 symbols);
  * **train**: Frottole 2r and 13v (27 symbols).
* The Gabrieli print has no training pages on purpose. It measures how a model does on a
  print it has never seen.
* The eval content is checksummed, so `tests/test_symbol_set.py` fails if it changes
  without a note.

This set is for **evaluation**. It is far too small to train on. Training data will come
from synthetic pages (section 5) and, later, the owner's tagging.

## 4. The detector

**Input.** One staff at a time, cut out along the traced lines and straightened. Curved
staves are flattened by moving each column so the middle line is straight. The strip is
scaled so that one staff space is 10 px, and it covers 3 spaces above and below the
staff, so the strip is 100 px high. Working staff by staff removes most of the variation
in scale, tilt and curvature before the network sees anything. This keeps the network
small.

**Network.**
* A small fully convolutional, single-stage, anchor-free detector, in the style of a
  "centre heatmap" detector, written from scratch.
* It produces:
  * a centre heatmap per class group (notes, rests, clefs, signs, lines);
  * box width and height;
  * a class head inside each group.
* The backbone is depthwise-separable convolutions at strides 2–8. The aim is
  0.5–1.5 M parameters.
* Output stride is 4 px (0.4 staff space). That is fine enough to separate a dot from
  the note before it.

**Post-processing.**
* Peak picking and per-class non-maximum suppression.
* Boxes are mapped back to page coordinates through the straightening transform.

**Why this design.**
* It is small and fast on a CPU.
* Its outputs are easy to check.
* A failure in one staff cannot spoil the page.

**Runtime.**
* Training uses PyTorch, as a development dependency only. Export is to ONNX (opset 17).
* Lodovico itself loads the `.onnx` file with `onnxruntime` on the CPU, so the app does
  not depend on PyTorch.
* Inference runs in the existing helper process, under the existing time and memory
  limits. A missing, damaged or wrong-checksum model gives a plain-language message, and
  layout still works.
* Targets on a 4-core laptop CPU: under 0.3 s per staff, under 5 s per page, and under
  500 MB of memory.
* Models are versioned like layout (`symbols-1` …). The suggestion origin records the
  model and its SHA-256. A model card lists the training data and its licences.

## 5. Training data without a large tagged set

* **Synthetic staves.** Our own code draws them, with no outside fonts or engravings of
  unclear licence. It uses:
  * random sequences of symbols drawn as simple vector shapes: diamonds, squares, stems,
    flags, clefs, signs;
  * spacing and stem rules like those of the prints;
  * line breaks, ink spread and thinning, broken lines, curvature, tilt, paper texture,
    show-through, blur, JPEG artefacts and binarisation like the BSB scans.
* **Default style.** `tools/symbols/make_default_strips.py` engraves modal melodies
  with LilyPond 2.26, and `tools/symbols/degrade_strips.py` ages them. See
  [REBUILD_TRAINING.md](REBUILD_TRAINING.md).
* **Real pages.** The allowed sources above. The detector suggests symbols, the owner
  accepts them, and accepted symbols are added to training. The frozen eval pages are
  never used to train.
* **Check against overfitting.** Results are reported per print. The Gabrieli eval page
  belongs to a print with no training pages.

## 6. How it is measured

Measured on the frozen eval pages. Unsure symbols count for detection but not for class
accuracy.

* Detection: precision and recall at IoU ≥ 0.5.
* Average precision per class, and the mean over classes present.
* Class accuracy on matched symbols, with a confusion table.
* Pitch accuracy (staff position) for notes, once geometry is added.
* Time per staff and memory.

A **classical baseline** comes first, so the model has a number to beat. It uses connected
components after line removal, plus simple shape rules: hollow or filled head, stem
direction, size. `tools/eval_symbols.py` will report all of the above in the same JSON
form as `tools/eval_staff.py`.

## 7. Steps, each with tests and stress tests before a push

1. Staff strip extraction and straightening (with mapping back), with tests on curved
   staves; the eval tool; the classical baseline and its numbers. *(Done, except the
   baseline, which is not built yet. The eval tool is `tools/symbols/eval_symbols.py`.)*
2. The synthetic staff generator. It must be deterministic from a seed, and it is checked
   against the real strips (size, line and ink statistics). *(Done: `tools/symbols/synth.py`,
   deterministic and tested. The statistical check against real strips is still to do.)*
3. The first model: train, export to ONNX, and an onnxruntime helper process with limits
   and a model checksum. Suggestions appear in the UI with accept/reject. Reported
   against the baseline. *(Done, without the baseline: `symbols-1`.)*
4. Pitch from line positions; the MEI output of notes, rests and clefs (still
   diplomatic).
5. Fine-tuning on owner-tagged pages, and the rules for mensural reading.

## 8. Owner's answers (2026-12-01)

1. Start with BSB public-domain pages, synthetic data and the owner pages that are allowed.
2. Priority sources are pending; Petrucci and Gardano prints are assumed first.
3. Model files may go in the private repo when small (under 20 MB); otherwise Git LFS or
   outside the repo, after asking. `symbols-1` is 1.2 MB.
4. Unsure rests stay unsure in the eval set.
