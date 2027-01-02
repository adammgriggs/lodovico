"""Move a reader's boxes sideways onto the printed ink.

The whole-staff reader places each box at the middle of its decoding span.
That place can sit well away from the sign. After decoding, this module
looks for a nearby ink blob of a plausible size for the class, and slides
the box onto that blob. Staff lines are taken out first, so a line cannot
pull a box off its sign.

Each blob is given to at most one box. Boxes are handled left to right and
never cross a neighbour. If nothing qualifies, the box stays where it was.

After that sideways slide, each rest is moved up or down onto the ink blob
under it. The reader used to label every rest at the middle line, so the
box sat at the wrong height. The blob's centre becomes the rest's staff
position, rounded to a line this rest may sit on. If no blob qualifies,
the rest stays where it was.
"""
from __future__ import annotations

import numpy as np

from .agnostic import takes_position
from .semantic import strip_y
from .strips import SPACE

# How far a box may slide, in staff spaces.
SEARCH_SPACES = 1.5
# A pitched sign's blob must sit within this many staff steps of the reader's position.
POS_SLACK = 1


def _kind(cls: str) -> str:
    if cls.startswith("note."):
        return "note"
    if cls.startswith("rest."):
        return "rest"
    if cls.startswith("clef."):
        return "clef"
    if cls.startswith("accid."):
        return "accid"
    if cls.startswith("barLine") or cls == "repeat.sign":
        return "bar"
    if cls.startswith("mensur."):
        return "mensur"
    if cls in ("dot", "custos"):
        return cls
    return "other"


# Plausible blob size in staff spaces: (min width, max width, min height, max height).
_SIZE = {
    "note": (0.35, 2.2, 0.30, 2.0),
    "rest": (0.15, 1.4, 0.35, 3.4),
    "clef": (0.6, 3.0, 1.2, 5.0),
    "accid": (0.25, 1.6, 0.6, 3.2),
    "dot": (0.12, 0.7, 0.12, 0.7),
    "custos": (0.35, 1.8, 0.4, 2.2),
    "bar": (0.08, 1.2, 1.6, 5.5),
    "mensur": (0.4, 2.4, 0.6, 3.2),
    "other": (0.2, 2.4, 0.3, 3.2),
}


def _otsu(gray: np.ndarray) -> int:
    from .notes import _otsu as otsu
    return otsu(gray)


def suppress_staff_lines(gray: np.ndarray) -> np.ndarray:
    """Take thin staff-line rows out of a straightened strip.

    The strip is 100 px high with 10 px per staff space, so the five lines
    sit at known rows. A head that crosses a line is taller than the line,
    so its ink stays.
    """
    out = np.array(gray, copy=True)
    thick = max(1, int(round(0.12 * SPACE)))
    for pos in (8, 6, 4, 2, 0):
        yc = int(round(strip_y(pos)))
        y0 = max(0, yc - thick)
        y1 = min(out.shape[0], yc + thick + 1)
        out[y0:y1, :] = 255
    return out


def _blobs(gray: np.ndarray) -> list[dict]:
    """Ink blobs on the strip after the staff lines have been taken out."""
    import cv2
    cleaned = suppress_staff_lines(gray)
    ink = (cleaned <= _otsu(cleaned)).astype(np.uint8)
    n, labels, stats, cents = cv2.connectedComponentsWithStats(ink, connectivity=8)
    blobs = []
    for i in range(1, n):
        x, y, w, h, area = (int(v) for v in stats[i])
        if area < 4 or w < 1 or h < 1:
            continue
        cx, cy = float(cents[i][0]), float(cents[i][1])
        blobs.append({"x": x, "y": y, "w": w, "h": h, "cx": cx, "cy": cy, "area": area})
    return blobs


def _plausible(blob: dict, cls: str) -> bool:
    lo_w, hi_w, lo_h, hi_h = _SIZE[_kind(cls)]
    w, h = blob["w"] / SPACE, blob["h"] / SPACE
    return lo_w <= w <= hi_w and lo_h <= h <= hi_h


def _blob_pos(cy: float) -> int:
    """Staff position of a strip row (0 = bottom line)."""
    return int(round(4 - (cy - strip_y(4)) / (SPACE / 2.0)))


def snap_boxes(symbols: list[dict], strip: np.ndarray) -> list[dict]:
    """Slide each decoded box onto nearby ink. Order is kept."""
    if not symbols or not isinstance(strip, np.ndarray) or strip.ndim != 2:
        return symbols
    blobs = _blobs(strip)
    used: set[int] = set()
    out = [dict(s) for s in symbols]
    reach = SEARCH_SPACES * SPACE
    for i, rec in enumerate(out):
        box = rec.get("box")
        if not (isinstance(box, (list, tuple)) and len(box) == 4):
            continue
        x, y, w, h = (float(v) for v in box)
        cx = x + w / 2.0
        cls = str(rec.get("cls") or "")
        pos = rec.get("pos")
        left_limit = None
        right_limit = None
        if i > 0 and isinstance(out[i - 1].get("box"), (list, tuple)):
            pb = out[i - 1]["box"]
            left_limit = float(pb[0]) + float(pb[2]) / 2.0
        if i + 1 < len(out) and isinstance(symbols[i + 1].get("box"), (list, tuple)):
            nb = symbols[i + 1]["box"]
            right_limit = float(nb[0]) + float(nb[2]) / 2.0
        best = None
        best_d = None
        best_j = None
        for j, blob in enumerate(blobs):
            if j in used or not _plausible(blob, cls):
                continue
            dx = abs(blob["cx"] - cx)
            if dx > reach:
                continue
            if left_limit is not None and blob["cx"] <= left_limit:
                continue
            if right_limit is not None and blob["cx"] >= right_limit:
                continue
            if takes_position(cls) and isinstance(pos, int):
                if abs(_blob_pos(blob["cy"]) - pos) > POS_SLACK:
                    continue
            if best_d is None or dx < best_d:
                best, best_d, best_j = blob, dx, j
        if best is None or best_j is None:
            continue
        used.add(best_j)
        new_x = best["cx"] - w / 2.0
        rec["box"] = [round(new_x, 2), round(y, 2), round(w, 2), round(h, 2)]
    return snap_rests(out, strip)


def _nearest_allowed(pos: int, allowed: tuple[int, ...]) -> int:
    """Nearest allowed rest line. A tie chooses the higher line."""
    best = allowed[0]
    for p in allowed:
        if abs(p - pos) <= abs(best - pos):
            best = p
    return best


def snap_rests(symbols: list[dict], strip: np.ndarray) -> list[dict]:
    """Move each rest box onto the ink blob under it, and set its staff position."""
    from ..voice import valid_rest_positions

    if not symbols or not isinstance(strip, np.ndarray) or strip.ndim != 2:
        return symbols
    blobs = _blobs(strip)
    out = [dict(s) for s in symbols]
    reach = 3  # staff steps
    for rec in out:
        cls = str(rec.get("cls") or "")
        if not cls.startswith("rest."):
            continue
        allowed = valid_rest_positions(cls)
        if not allowed:
            continue
        box = rec.get("box")
        if not (isinstance(box, (list, tuple)) and len(box) == 4):
            continue
        x, y, w, h = (float(v) for v in box)
        cx = x + w / 2.0
        cy = y + h / 2.0
        here = rec.get("pos")
        here_pos = int(here) if isinstance(here, int) and not isinstance(here, bool) else _blob_pos(cy)
        best = None
        best_d = None
        for blob in blobs:
            if not _plausible(blob, cls):
                continue
            if abs(blob["cx"] - cx) > w / 2.0 + 0.4 * SPACE:
                continue
            blob_pos = _blob_pos(blob["cy"])
            if abs(blob_pos - here_pos) > reach:
                continue
            d = abs(blob["cy"] - cy)
            if best_d is None or d < best_d:
                best, best_d = blob, d
        if best is None:
            continue
        new_pos = _nearest_allowed(_blob_pos(best["cy"]), allowed)
        new_y = best["cy"] - h / 2.0
        rec["box"] = [round(x, 2), round(new_y, 2), round(w, 2), round(h, 2)]
        rec["pos"] = int(new_pos)
    return out
