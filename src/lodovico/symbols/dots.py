"""Augmentation dots: the ones that are not, and the ones the model missed.

Measured on the Iubilemus partbooks (1597) against the edition, on ~110 dots after a note:
every real dot sits in a space (its middle 0.38-0.57 of the way down the space) and at most 0.4
of a space right of the note's box. The dots the reader added where the edition has none were
mostly on a staff line (a thickening of the line or a speck) or further from the note.

* ``check_dots``: a ``dot`` whose middle is on a staff line, or that stands more than 0.45 of a
  space right of the note before it, is not taken as the note's dot. It is left out and listed
  in that note's ``loose_dots`` (a person can see it; the inspector shows it).
* ``find_dots``: right of each note head, a small round blob in a space that no detection
  covers (0.2-0.55 of a space each way, solid, nothing touching it) is added as a dot with
  ``found_by: "dots"``.

Never raises: a staff it cannot read is left as it was.
"""
from __future__ import annotations

import numpy as np

MAX_GAP = 0.45     # spaces between the note's box and the dot
SPACE_MID = (0.3, 0.7)   # the dot's middle, as a fraction of the way down a space


def _lines(staff, x):
    from .strips import _line
    return [float(np.interp(x, *_line(staff, i))) for i in range(5)]


def _frac(y, ys):
    """Where y is between two lines (0 = on the upper, 1 = on the lower), or None off the staff
    by more than a space."""
    S = (ys[4] - ys[0]) / 4.0
    if not S > 0:
        return None
    p = (y - ys[0]) / S
    if p < -1 or p > 5:
        return None
    return p - np.floor(p)


def _prev_note(dets, d):
    x = d["box"][0]
    cands = [e for e in dets if e is not d and e.get("staff") == d.get("staff")
             and str(e.get("cls", "")).startswith("note.") and e["box"][0] < x]
    return max(cands, key=lambda e: e["box"][0] + e["box"][2]) if cands else None


def check_dots(dets: list[dict], gray=None, staves=None) -> list[dict]:
    if staves is None:
        return dets
    from .strips import staff_geometry
    drop = []
    for d in dets:
        if d.get("cls") != "dot" or d.get("found_by"):
            continue
        si = d.get("staff")
        if not isinstance(si, int) or not 0 <= si < len(staves):
            continue
        try:
            st = staves[si]
            S = float(staff_geometry(st)[2])
            x, y, w, h = (float(v) for v in d["box"])
            f = _frac(y + h / 2, _lines(st, x + w / 2))
        except Exception:  # noqa: BLE001 - a check only
            continue
        if f is None or not S > 0:
            continue
        prev = _prev_note(dets, d)
        why = None
        if not SPACE_MID[0] <= f <= SPACE_MID[1]:
            why = "on a staff line, not in a space"
        elif prev is not None and x - (prev["box"][0] + prev["box"][2]) > MAX_GAP * S:
            why = f"{(x - (prev['box'][0] + prev['box'][2])) / S:.2f} spaces right of the note (a dot is within {MAX_GAP})"
        if why:
            drop.append(d)
            if prev is not None:
                prev.setdefault("loose_dots", []).append({"box": [round(float(v), 1) for v in d["box"]], "why": why})
    return [d for d in dets if all(d is not e for e in drop)]


def find_dots(dets: list[dict], gray=None, staves=None) -> list[dict]:
    if gray is None or staves is None:
        return dets
    import cv2

    from .notes import _otsu
    from .strips import staff_geometry
    out = list(dets)
    H, W = gray.shape[:2]
    for si, st in enumerate(staves):
        try:
            S = float(staff_geometry(st)[2])
            if not S > 2:
                continue
            mine = [d for d in out if d.get("staff") == si]
            notes = [d for d in mine if str(d.get("cls", "")).startswith("note.")]
            for nd in notes:
                x, y, w, h = (float(v) for v in nd["box"])
                right = x + w
                if any(e.get("cls") == "dot" and right - 0.3 * S <= e["box"][0] <= right + MAX_GAP * S + S for e in mine):
                    continue
                X0, X1 = int(max(0, right - 0.15 * S)), int(min(W, right + (MAX_GAP + 0.6) * S))
                Y0, Y1 = int(max(0, y - 0.3 * S)), int(min(H, y + h + 0.3 * S))
                if X1 - X0 < 3 or Y1 - Y0 < 3:
                    continue
                big = gray[max(0, Y0 - int(S)):Y1 + int(S), max(0, X0 - int(2 * S)):X1 + int(S)]
                ink = gray[Y0:Y1, X0:X1] < _otsu(big)
                ys = _lines(st, (X0 + X1) / 2)
                th = max(1, int(round(0.12 * S)))
                for ly in ys:     # staff lines out, where nothing crosses them
                    r = int(round(ly - Y0))
                    for k in range(r - th, r + th + 1):
                        if 0 <= k < ink.shape[0]:
                            up = ink[k - th - 1] if k - th - 1 >= 0 else np.zeros(ink.shape[1], bool)
                            dn = ink[k + th + 1] if k + th + 1 < ink.shape[0] else np.zeros(ink.shape[1], bool)
                            ink[k] &= up & dn
                n, lab, stats, cent = cv2.connectedComponentsWithStats(ink.astype(np.uint8), connectivity=8)
                for c in range(1, n):
                    cx, cy, cw, ch, area = (int(v) for v in stats[c])
                    if not (0.2 * S <= cw <= 0.7 * S and 0.2 * S <= ch <= 0.7 * S and 0.5 <= cw / ch <= 2.0):
                        continue
                    if area < 0.5 * cw * ch or cx == 0 or cy == 0 or cx + cw >= ink.shape[1] or cy + ch >= ink.shape[0]:
                        continue
                    bx, by = X0 + cx, Y0 + cy
                    if bx - right > MAX_GAP * S or bx < right - 0.1 * S:
                        continue
                    f = _frac(by + ch / 2, ys)
                    if f is None or not SPACE_MID[0] <= f <= SPACE_MID[1]:
                        continue
                    box = [float(bx), float(by), float(cw), float(ch)]
                    if any(_over(box, e["box"]) for e in mine):
                        continue
                    nd2 = {"cls": "dot", "score": 0.5, "box": box, "staff": si, "found_by": "dots",
                           "why": "a small round blob in a space right after the note, which the model left out"}
                    out.append(nd2)
                    mine.append(nd2)
                    break
        except Exception:  # noqa: BLE001 - a recovery pass, never a reason to fail the page
            continue
    return out


def _over(a, b):
    return a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]
