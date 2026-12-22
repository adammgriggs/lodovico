# Is IMSLP's 1597 Gabrieli scan the ÖNB copy?

Checked 2026-12-01 with `tools/cross_copy.py`. The numbers are in `cross_copy_gabrieli_1597.json`.

**Finding: yes.** The owner-supplied IMSLP PDF of *Sacrae Symphoniae* (1597), Cantus
(`gabrieli_ss1597.pdf`, 66 pages, 600 dpi, 1-bit JBIG2, made with Acrobat 11 on
4 November 2013) is the Austrian National Library's photograph of SA.79.C.8/1, the
colour Google-partnership (ABO) scan in IIIF manifest
`https://api.onb.ac.at/iiif/presentation/v3/manifest/13219345`. It was turned to black
and white and enlarged about 1.5 times; it is not a separate scan of another copy.

## Page mapping

The catalogue gives the Cantus as "[II, 66 S.]", meaning 2 unnumbered leaves and 66
pages. IMSLP has 66 pages. The ÖNB manifest has 74 canvases, which leaves room for the
covers, the flyleaves and the 2 unnumbered leaves. **IMSLP PDF page n = ÖNB canvas n + 5**,
checked by eye on 4 pairs: 5↔10, 27↔32, 31↔36 (printed page 31) and 60↔65.
Canvases 1–9 and 66–74 were not fetched, so the exact split of the 8 extra canvases is
not known.

## Image comparison

Method: for each pair, the ÖNB page is converted to grey and binarised (Otsu), then
aligned to the IMSLP page with one homography (ORB features, RANSAC). The tool then
measures three things:

* how far each 240 px tile still has to move;
* how much ink matches;
* whether the small specks (20–400 px of ink) are found in both.

| IMSLP page ↔ ÖNB canvas | ÖNB size fetched | tile match (NCC) | leftover shift, in ÖNB pixels | IMSLP specks found in ÖNB | IMSLP ink found in ÖNB |
|---|---|---|---|---|---|
| 27 ↔ 32 | full (2903 px wide, ≈400 dpi) | 0.988 | sd 0.35, max 0.7 | 1617 / 1617 | 100 % |
| 27 ↔ 32 | 1000 px wide | 0.979 | sd 0.28, max 1.15 | 1621 / 1624 | 99.9 % |
| 31 ↔ 36 | 1000 px wide | 0.990 | sd 0.23, max 1.15 | 1043 / 1043 | 99.9 % |

The first row was measured with the same steps by hand (`/workspace/onb-gabrieli`), not
with the tool.

Why this means "same photograph":

* **One homography fits to about a pixel everywhere on the page.** Two photographs of a
  page from a bound book differ by how the paper bends and by the lens, which leaves
  uneven shifts of several pixels. The tool's own check shows this. If a synthetic bend
  of 3 ÖNB pixels is added, it reads "a different photograph". With 7 pixels the specks
  stop matching too (`tests/test_cross_copy.py`).
* **Every speck and fleck in IMSLP is in the ÖNB image.** These include broken
  staff-line dashes, ink spots and the texture of the woodcut. The ÖNB specks missing
  from IMSLP are faint ones, lost when IMSLP's scan was thresholded.
* The ÖNB's full image (≈400 dpi) holds all of IMSLP's 600 dpi detail. This fits
  IMSLP's file being enlarged from it.

What it does not show: whether IMSLP took the images from the ÖNB viewer, from Google
Books or from a PDF the ÖNB made. That makes no difference to the image.

## Politeness

The ÖNB asks that ABO items are not bulk-downloaded. The whole investigation fetched
the manifest and 4 distinct canvases:
* canvas 10 and canvas 65 at 400 px;
* canvas 36 at 800 px;
* canvas 32 at full size;
* canvases 32 and 36 at 1000 px, through Lodovico, for the tool and the live import test.

That is about a dozen image requests in all, because test runs repeated some of them.
Lodovico's import caps this item at 10 pages per import.

## Consequence (decided by the owner, 2026-12-01)

The page-27 fixture and any use of the IMSLP 1597 PDF now carry the ÖNB terms. Credit
the Austrian National Library; commercial use is unconfirmed, so datasets treat it as
non-commercial. Before this it was recorded as "Public Domain (IMSLP)". The change is
recorded in `onb/gabrieli_ss1597_c32.SOURCE.json` and can be undone.
