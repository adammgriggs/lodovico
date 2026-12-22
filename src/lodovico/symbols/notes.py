"""Check the shape of small stemmed notes the model found: minim, semiminim, fusa.

In white mensural print the three differ only by the head (hollow for the minim, filled for
the semiminim and fusa) and the stem's end (a flag for the fusa). The symbol model confuses
them on worn or low-resolution pages (owner's Iubilemus partbooks, 1597, at ~18 px a staff
space). This measures both on the page:

* ``fill``: in the middle rows of the head, the share of the head's width (leftmost to
  rightmost ink) that is ink; staff-line rows are left out. Hollow heads are well below 1.
* ``flag``: at the end of the stem away from the head, how far ink reaches sideways beyond
  the stem, in staff spaces; staff-line rows are left out.

``check_note`` returns the measures and a class when they are clear, else keeps the model's
class and marks it unsure. Nothing is guessed from size alone.
"""
from __future__ import annotations

import numpy as np

STEMMED = ("note.minima", "note.minima.colored", "note.semiminima", "note.fusa")
FILLED_MIN = 0.86          # fill at least this and a dark centre: a filled head
DARK_MAX = 0.38            # the head centre's lightness (0 = ink, 1 = paper) at most this: dark
HOLLOW_MAX = 0.72          # fill at most this, or a light centre: a hollow head
LIGHT_MIN = 0.45
FLAG_MIN = 0.37            # a row at the stem's end this much wider than the stem (spaces): a flag
PLAIN_MAX = 0.26           # at most this: a plain stem end
# Measured on the owner's Iubilemus partbooks (8 voices, 1 441 small notes aligned with the
# edition): fill M 0.56-0.76 (5-95 %), Sm/F 0.94-1.0; centre lightness M 0.49-0.87, Sm/F
# 0.02-0.33; stem-end reach Sm 0.0-0.34, F 0.20-0.50 (the flag is the weak measure).


def _otsu(a: np.ndarray) -> int:
    hist = np.bincount(a.ravel(), minlength=256).astype(float)
    tot = hist.sum()
    w = np.cumsum(hist)
    mu = np.cumsum(hist * np.arange(256))
    with np.errstate(divide="ignore", invalid="ignore"):
        b = (mu[-1] * w / tot - mu) ** 2 / (w * (tot - w))
    b[~np.isfinite(b)] = 0
    return int(np.argmax(b))


def measure(gray: np.ndarray, box, line_ys, space: float) -> dict | None:
    x, y, w, h = (float(v) for v in box)
    H, W = gray.shape[:2]
    X0, X1 = int(max(0, x - 1)), int(min(W, x + w + 1))
    Y0, Y1 = int(max(0, y - 1)), int(min(H, y + h + 1))
    if X1 - X0 < 4 or Y1 - Y0 < max(6, space):
        return None
    big = gray[int(max(0, Y0 - space)):int(min(H, Y1 + space)), int(max(0, X0 - space)):int(min(W, X1 + space))]
    ink = gray[Y0:Y1, X0:X1] <= _otsu(big)
    rows = np.arange(Y0, Y1)
    lt = max(1.0, 0.12 * space)
    on_line = np.zeros(len(rows), bool)
    for ly in line_ys:
        on_line |= np.abs(rows - float(ly)) <= lt
    cols = ink.sum(axis=0)
    stem = int(np.argmax(cols))
    if cols[stem] < 0.5 * (Y1 - Y0):
        return None                                     # no stem: not a stemmed note
    # keep only the ink joined to the stem (not a neighbour's head or a syllable in the box);
    # staff-line rows are taken out and bridged vertically for the joining only
    # (OpenCV, already loaded by the strip extractor: no SciPy import inside the worker, whose
    # address-space cap a BLAS load can break)
    import cv2
    nl = ink & ~on_line[:, None]
    k = int(2 * lt + 3)
    pad = np.pad(nl, ((k, k), (0, 0))).astype(np.uint8)
    bridged = cv2.morphologyEx(pad, cv2.MORPH_CLOSE, np.ones((k, 1), np.uint8))[k:-k]
    _, lab = cv2.connectedComponents(bridged, connectivity=4)
    keep = set(np.unique(lab[:, stem]).tolist()) - {0}
    ink = nl & np.isin(lab, list(keep))
    # the extent of each row (leftmost to rightmost ink), not its ink count: a hollow head's
    # rows have ink only at their two edges
    width = np.zeros(len(rows))
    for i in range(len(rows)):
        xs = np.where(ink[i])[0]
        if len(xs):
            width[i] = xs[-1] - xs[0] + 1
    width[on_line] = np.nan
    if np.all(np.isnan(width)):
        return None
    # the head: the widest rows, on the side of the box where they are
    mx = np.nanmax(width)
    hr = np.where(np.nan_to_num(width) >= 0.55 * mx)[0]
    if len(hr) == 0:
        return None
    hc = float(np.median(hr))
    head_top = hc < (Y1 - Y0) / 2
    # the block of head rows around hc (allow gaps at line rows)
    lo = hi = int(round(hc))
    half = int(round(0.9 * space))
    lo, hi = max(0, lo - half), min(len(rows) - 1, hi + half)
    blk = [i for i in range(lo, hi + 1) if not on_line[i] and width[i] >= 0.55 * mx]
    if len(blk) < 2:
        return None
    b0, b1 = min(blk), max(blk)
    mid = [i for i in range(b0, b1 + 1) if not on_line[i]
           and b0 + 0.25 * (b1 - b0) <= i <= b1 - 0.25 * (b1 - b0)]
    fills, spans = [], []
    for i in mid:
        xs = np.where(ink[i])[0]
        if len(xs) >= 2:
            fills.append(ink[i, xs[0]:xs[-1] + 1].mean())
            spans.append((xs[0], xs[-1]))
    fill = float(np.mean(fills)) if fills else None
    # the head's centre against its outline, in grey (a small hole filled in by blur at the ink
    # threshold still shows lighter than the outline)
    light = None
    if spans:
        c0 = int(np.median([a for a, _ in spans])); c1 = int(np.median([b for _, b in spans]))
        r0 = b0 + int(round(0.35 * (b1 - b0))); r1 = b1 - int(round(0.35 * (b1 - b0)))
        q0 = c0 + int(round(0.35 * (c1 - c0))); q1 = c1 - int(round(0.35 * (c1 - c0)))
        cen = [gray[Y0 + i, X0 + q0:X0 + q1 + 1] for i in range(r0, r1 + 1) if not on_line[i]]
        if cen and q1 >= q0:
            head = gray[Y0 + b0:Y0 + b1 + 1, X0 + c0:X0 + c1 + 1]
            dark, paper = float(np.percentile(head, 10)), float(np.percentile(big, 90))
            if paper - dark > 10:
                light = float(np.clip((np.mean(np.concatenate(cen)) - dark) / (paper - dark), 0, 1))
    # the stem's far end: the last 1.3 spaces away from the head; per row, how much wider the ink
    # is than the stem (a slanted stem does not widen a row; a flag does)
    sw = []
    for i in range(len(rows)):
        if on_line[i] or (b0 - 2 <= i <= b1 + 2):
            continue
        xs = np.where(ink[i])[0]
        if len(xs):
            sw.append(xs[-1] - xs[0] + 1)
    stem_w = float(np.median(sw)) if sw else 2.0
    n = int(round(1.3 * space))
    end = range(len(rows) - n, len(rows)) if head_top else range(0, n)
    reach = 0.0
    for i in end:
        if i < 0 or i >= len(rows) or on_line[i]:
            continue
        xs = np.where(ink[i])[0]
        if len(xs) == 0:
            continue
        reach = max(reach, float(xs[-1] - xs[0] + 1 - stem_w))
    return {"fill": None if fill is None else round(fill, 3), "flag": round(reach / space, 3),
            "light": None if light is None else round(light, 3), "stem_w": round(stem_w / space, 3),
            "head": "top" if head_top else "bottom", "head_rows": int(b1 - b0 + 1)}


def check_note(gray: np.ndarray, box, line_ys, space: float, cls: str) -> dict:
    """-> {"cls", "measures", "sure", "why"}. Only for the stemmed small notes (STEMMED)."""
    if cls not in STEMMED:
        return {"cls": cls, "measures": None, "sure": True, "why": "not a stemmed small note"}
    m = measure(gray, box, line_ys, space)
    if m is None or m["fill"] is None:
        return {"cls": cls, "measures": m, "sure": False, "why": "the head or stem could not be measured"}
    light = m.get("light")
    hollow = m["fill"] <= HOLLOW_MAX or (light is not None and light >= LIGHT_MIN)
    filled = m["fill"] >= FILLED_MIN and light is not None and light <= DARK_MAX
    head = "hollow" if hollow and not filled else "filled" if filled and not hollow else None
    flag = True if m["flag"] >= FLAG_MIN else False if m["flag"] <= PLAIN_MAX else None
    if head == "hollow":
        # white notation has no hollow flagged note among these: a hollow head is a minim
        return {"cls": "note.minima", "measures": m, "sure": True, "why": "hollow head"}
    if head == "filled" and flag is False:
        keep = cls if cls in ("note.semiminima", "note.minima.colored") else "note.semiminima"
        return {"cls": keep, "measures": m, "sure": True, "why": "filled head, plain stem"}
    if head == "filled" and flag is True:
        return {"cls": "note.fusa", "measures": m, "sure": True, "why": "filled head, flagged stem"}
    return {"cls": cls, "measures": m, "sure": False,
            "why": f"head {head or 'unclear'}, stem end {'flag' if flag else 'plain' if flag is False else 'unclear'}"}
