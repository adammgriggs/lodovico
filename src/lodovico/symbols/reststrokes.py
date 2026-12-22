"""Rest strokes the model left out or misnamed.

In the 1597 Gardano partbooks (Iubilemus) the alignment with the edition found 127 rests the
reader missed, the biggest single error. Looking at the places: a rest is a plain vertical
stroke inside the staff, and the model often finds nothing there, or calls a two-space stroke
a bar line (a longa rest; these partbooks have no bar lines inside a staff), or a short stroke
a dot. This pass, run after the model:

* a ``barLine`` clearly shorter than the staff becomes a rest by its height and place
  (``rests.classify``: one space a breve, two a longa imperfecta, three a longa perfecta);
* a free-standing vertical stroke inside the staff that no detection covers becomes a rest
  when its shape names one clearly (hanging from a line a semibreve, standing on a line a
  minim, with a flag a semiminim, ...). A ``dot`` on such a stroke is replaced by it.

Every rest made here says why in ``rest_check`` and carries ``found_by``; anything unclear is
left alone. It never raises: a staff it cannot read is skipped.
"""
from __future__ import annotations

import numpy as np

from . import rests

NOT_COVERING = {"dot", "barLine"}      # detections a stroke may sit on (they are re-read here)
MAX_COMPONENTS = 4000


def _staff_lines(staff, x):
    from .strips import _line
    return [np.interp(x, *_line(staff, i)) for i in range(5)]


def _overlaps(a, b, pad=0.0):
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    return ax - pad < bx + bw and bx - pad < ax + aw and ay - pad < by + bh and by - pad < ay + ah


def _bar_to_rest(gray, staff, d, space):
    x, y, w, h = (float(v) for v in d["box"])
    lys = [float(v) for v in _staff_lines(staff, x + w / 2)]
    sh = rests.measure(gray, d["box"], lys, space)
    if not sh.ok or not (0.8 <= sh.height <= 3.3) or sh.width > 0.6 or sh.top < -0.35 or sh.bottom > 4.35:
        return False
    cls, why, sure = rests.classify(sh, "rest.brevis")
    if not (sure and cls.startswith("rest.")):
        return False
    d["cls_model"] = d["cls"]
    d["cls"] = cls
    d["found_by"] = "rest strokes"
    d["rest_check"] = (f"changed from {d['cls_model']}: a stroke {sh.height:.2f} spaces tall is shorter "
                       f"than the staff, so no bar line; {why}")
    return True


def _strokes(gray, staff, space):
    """Free-standing vertical ink strokes inside the staff, staff lines taken out. -> boxes."""
    import cv2

    from .notes import _otsu
    from .strips import _line, staff_geometry
    x0, x1 = staff_geometry(staff)[:2]
    H, W = gray.shape[:2]
    X0, X1 = int(max(0, x0)), int(min(W, x1))
    if X1 - X0 < 4 * space:
        return []
    xs = np.arange(X0, X1)
    lines = np.array([np.interp(xs, *_line(staff, i))
                      for i in range(5)])
    Y0 = int(max(0, np.floor(lines[0].min() - 0.6 * space)))
    Y1 = int(min(H, np.ceil(lines[4].max() + 0.6 * space)))
    if Y1 - Y0 < 4 * space:
        return []
    win = gray[Y0:Y1, X0:X1]
    ink = win < _otsu(win)
    th = max(1, int(round(0.12 * space)))
    cols = np.arange(X1 - X0)
    hgt = ink.shape[0]
    for i in range(5):
        r = np.round(lines[i] - Y0).astype(int)
        above = ink[np.clip(r - th - 1, 0, hgt - 1), cols] & (r - th - 1 >= 0)
        below = ink[np.clip(r + th + 1, 0, hgt - 1), cols] & (r + th + 1 < hgt)
        keep = above & below
        for k in range(-th, th + 1):
            rr = r + k
            ok = (rr >= 0) & (rr < hgt)
            ink[rr[ok], cols[ok]] &= keep[ok]
    n, lab, stats, _ = cv2.connectedComponentsWithStats(ink.astype(np.uint8), connectivity=8)
    if n > MAX_COMPONENTS:
        return []
    out = []
    for k in range(1, n):
        cx, cy, cw, ch, area = (int(v) for v in stats[k])
        if not (0.12 * space <= cw <= 0.45 * space and 0.5 * space <= ch <= 3.3 * space):
            continue
        if area < 0.5 * cw * ch:
            continue
        # free-standing: no other ink just left or right of it (a stem joins its head)
        pad = int(round(0.25 * space))
        a, b = max(0, cx - pad), min(ink.shape[1], cx + cw + pad)
        side = lab[cy:cy + ch, a:b]
        if np.any((side != 0) & (side != k)):
            continue
        top = cy + Y0 - float(lines[0][min(len(xs) - 1, cx + cw // 2)])
        if top < -0.45 * space or top + ch > 4.45 * space:
            continue
        out.append([float(cx + X0), float(cy + Y0), float(cw), float(ch)])
    return out


def recover_rests(dets: list[dict], gray=None, staves=None) -> list[dict]:
    """See the module doc. -> the detections, with bar lines and dots that are rests renamed,
    and new rests added (each with 'found_by': 'rest strokes')."""
    if gray is None or staves is None:
        return dets
    from .strips import staff_geometry
    out = list(dets)
    for si, st in enumerate(staves):
        try:
            space = float(staff_geometry(st)[2])
            if not space > 2:
                continue
            mine = [d for d in out if d.get("staff") == si]
            for d in mine:
                if d.get("cls") == "barLine":
                    _bar_to_rest(gray, st, d, space)
            cover = [d["box"] for d in mine if d.get("cls") not in NOT_COVERING]
            clefs = [d["box"] for d in mine if str(d.get("cls", "")).startswith("clef.")]
            start = min((b[0] + b[2] for b in clefs), default=-1e9)
            if clefs:
                start = min(b[0] + b[2] for b in clefs if b[0] <= min(c[0] for c in clefs) + space)
            for box in _strokes(gray, st, space):
                if box[0] < start or any(_overlaps(box, c, 0.1 * space) for c in cover):
                    continue
                if any(str(d.get("cls", "")).startswith("rest.") and _overlaps(box, d["box"]) for d in mine):
                    continue
                lys = [float(v) for v in _staff_lines(st, box[0] + box[2] / 2)]
                sh = rests.measure(gray, box, lys, space)
                cls, why, sure = rests.classify(sh, "rest.semibrevis")
                if not (sure and cls.startswith("rest.")):
                    continue
                dots = [d for d in mine if d.get("cls") == "dot" and _overlaps(box, d["box"], 0.1 * space)]
                for d in dots:
                    out.remove(d)
                    mine.remove(d)
                nd = {"cls": cls, "score": 0.5, "box": [round(v, 1) for v in box], "staff": si,
                      "found_by": "rest strokes", "rest_check": f"a stroke the model left out{' (read as a dot)' if dots else ''}: {why}"}
                out.append(nd)
                mine.append(nd)
        except Exception:  # noqa: BLE001 - a recovery pass, never a reason to fail the page
            continue
    return out
