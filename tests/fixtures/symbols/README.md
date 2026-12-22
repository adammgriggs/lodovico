# Hand-tagged symbol set (small, for evaluation)

101 notation symbols tagged by hand on four pages that are already test fixtures:

| Page | Licence | Staves tagged | Symbols | Split |
|---|---|---|---|---|
| `onb/gabrieli_ss1597_c32.jpg` (Gabrieli, *Sacrae Symphoniae* 1597, Cantus p. 27; ÖNB colour photograph, canvas 32) | reuse with credit (ÖNB); commercial use unconfirmed | 1 and 9, whole | 61 | eval |
| `bsb/frottole1-28v.jpg` (Petrucci, *Frottole I*, 1504) | PDM-1.0 (BSB) | 3, start and end | 13 | eval |
| `bsb/frottole1-2r.jpg` | PDM-1.0 (BSB) | 3, first third | 18 | train |
| `bsb/frottole1-13v.jpg` | PDM-1.0 (BSB) | 1, the ending | 9 | train |

* `hand.json` holds what was read by eye: the class and a loose box, from 4x crops with a
  pixel ruler. Flags: `unsure` means the class is not certain from the print (mostly rests
  whose length is unclear). `hand` means the hand-read box is final.
* `symbols.json` is the set itself. It was made with
  `python tools/refine_symbol_boxes.py tests/fixtures/symbols/hand.json tests/fixtures OUT.json OVERLAYS/`.
  The tool tightens each box to the symbol's ink in the raw grey image, using the
  hand-marked staff lines. Every box was then checked on the overlays.
* Classes are the ids in `src/lodovico/vocab.py` (MEI mensural). A box covers the whole
  symbol: head, stem and flag.
* `SPLIT.json` freezes the split by page. The eval pages are the Gabrieli page (a print
  with no training pages, on purpose) and Frottole 28v. Their content is checksummed, and
  `tests/test_symbol_set.py` fails if it changes without a recorded change.

The Gabrieli page is the ÖNB colour photograph. Its staff lines and its 61 symbols were
marked directly on that photograph: classes and loose boxes were read by eye from 4x crops,
and the boxes were then tightened with `tools/refine_symbol_boxes.py`. No private file is used.
