"""Which rest is it? A check of the model's rest classes by shape and position on the staff.

Box size alone does not tell the rests apart. In the prints the semiminim rest and the minim
rest are both about one staff space tall. What tells them apart:

* a **hook or flag**: a semiminim rest is a thin stroke with a flag at the top, to the right
  (a fusa rest has its flag to the left); a minim rest is a plain thin stroke standing up from a
  line; semibreve and breve rests are thick blocks with no flag;
* the **position**: a semibreve rest hangs from a line, a minim rest stands on a line, a
  breve rest fills a space from line to line (Apel pp. 94-95, rests);
* the **height** in staff spaces: a breve rest is clearly taller than a semibreve rest.

`measure` returns these features from the page image and the staff lines; `classify` turns
them into a rest class with a reason, or keeps the model's class (and says it is unsure) when
the shape is not clear.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np

REST_CLASSES = ("rest.maxima", "rest.longa.perfecta", "rest.longa.imperfecta", "rest.brevis", "rest.semibrevis",
                "rest.minima", "rest.semiminima", "rest.fusa")


@dataclass
class RestShape:
    height: float          # of the main stroke, in staff spaces
    width: float           # of the main stroke, in staff spaces
    top: float             # stroke top, in spaces below the top line (0 = top line, 4 = bottom line)
    bottom: float
    hook_right: float      # ink to the right of the stroke in its upper half, in spaces
    hook_left: float
    ok: bool = True
    body_width: float = 0.0  # median width of the sign away from the staff lines, in spaces

    def to_dict(self):
        return {k: round(v, 3) if isinstance(v, float) else v for k, v in asdict(self).items()}


def _otsu(a: np.ndarray) -> int:
    hist = np.bincount(a.ravel(), minlength=256).astype(float)
    tot = hist.sum()
    if tot == 0:
        return 128
    w = np.cumsum(hist)
    mu = np.cumsum(hist * np.arange(256))
    with np.errstate(divide="ignore", invalid="ignore"):
        between = (mu[-1] * w / tot - mu) ** 2 / (w * (tot - w))
    between[~np.isfinite(between)] = 0
    return int(np.argmax(between))


def measure(gray: np.ndarray, box, line_ys: list[float], space: float) -> RestShape:
    """gray: page (uint8); box: x, y, w, h; line_ys: the 5 staff line heights at the box."""
    S = float(space)
    bad = RestShape(0, 0, 0, 0, 0, 0, ok=False)
    if not (S > 2) or len(line_ys) != 5 or gray.ndim != 2:
        return bad
    x, y, w, h = (float(v) for v in box)
    if not all(np.isfinite([x, y, w, h])) or w <= 0 or h <= 0 or w > 6 * S or h > 8 * S:
        return bad
    pad = 0.5 * S
    X0, Y0 = int(max(0, x - pad)), int(max(0, y - pad))
    X1, Y1 = int(min(gray.shape[1], x + w + pad)), int(min(gray.shape[0], y + h + pad))
    if X1 - X0 < 3 or Y1 - Y0 < 3:
        return bad
    win = gray[Y0:Y1, X0:X1]
    big = gray[max(0, Y0 - int(2 * S)):Y1 + int(2 * S), max(0, X0 - int(2 * S)):X1 + int(2 * S)]
    ink = win < _otsu(big)
    # take the staff lines out where nothing crosses them
    th = max(1, int(round(0.12 * S)))
    for ly in line_ys:
        r = int(round(ly - Y0))
        a, b = r - th, r + th
        if b < 0 or a >= ink.shape[0]:
            continue
        above = ink[max(0, a - 1)] if a - 1 >= 0 else np.zeros(ink.shape[1], bool)
        below = ink[min(ink.shape[0] - 1, b + 1)] if b + 1 < ink.shape[0] else np.zeros(ink.shape[1], bool)
        keep = above & below
        ink[max(0, a):min(ink.shape[0], b + 1)] &= keep[None, :]
    # inside the box (a little margin)
    m = int(round(0.12 * S))
    bx0, by0 = int(x - X0) - m, int(y - Y0) - m
    bx1, by1 = int(x + w - X0) + m, int(y + h - Y0) + m
    sub = ink[max(0, by0):max(0, by1), max(0, bx0):max(0, bx1)]
    if sub.size == 0 or sub.sum() < 3:
        return bad
    col = sub.sum(0)
    if col.max() < 0.25 * S:
        return bad
    stroke = np.where(col >= 0.55 * col.max())[0]
    # the main stroke: the run of stroke columns around the tallest column
    c0 = int(np.argmax(col))
    lo = hi = c0
    while lo - 1 >= 0 and col[lo - 1] >= 0.55 * col.max():
        lo -= 1
    while hi + 1 < len(col) and col[hi + 1] >= 0.55 * col.max():
        hi += 1
    del stroke
    rows = np.where(sub[:, lo:hi + 1].any(1))[0]
    t, b = int(rows.min()), int(rows.max())
    upper = sub[t:t + max(1, (b - t + 1) // 2)]
    right = upper[:, hi + 1:]
    left = upper[:, :lo]
    hr = (np.where(right.any(0))[0].max() + 1) / S if right.any() else 0.0
    hl = (lo - np.where(left.any(0))[0].min()) / S if left.any() else 0.0
    # the sign's width row by row, away from the staff lines (a rest is a thin stroke; this
    # print's sharp, an X filling a space, is about twice as wide all the way down)
    oy0 = Y0 + max(0, by0)
    spans = []
    for r in range(sub.shape[0]):
        yy = oy0 + r
        if min(abs(yy - ly) for ly in line_ys) <= 0.22 * S:
            continue
        cs = np.where(sub[r])[0]
        if len(cs):
            spans.append(cs.max() - cs.min() + 1)
    body = float(np.median(spans)) / S if len(spans) >= 3 else 0.0
    oy = Y0 + max(0, by0)
    top = (oy + t - line_ys[0]) / S
    bottom = (oy + b + 1 - line_ys[0]) / S
    return RestShape(height=(b - t + 1) / S, width=(hi - lo + 1) / S, top=top, bottom=bottom,
                     hook_right=float(hr), hook_left=float(hl), body_width=body)


def _standing(sh: RestShape) -> bool:
    """A stroke standing up from a line: its foot on a line, the stroke above it. In the 1597
    Gardano partbooks the foot often runs a little through the line (up to about 0.3 spaces
    below it, measured on 60 minim rests of Iubilemus); a semibreve rest hangs from a line and
    is taken first, so the looser foot does not swallow it."""
    for L in range(5):
        if L - 0.2 <= sh.bottom <= L + 0.35 and sh.top <= L - 0.4:
            return True
    return False


def _hanging(sh: RestShape) -> int | None:
    """A block hanging from a line: the line near its top, most of it below. -> the line."""
    for L in range(5):
        if sh.top <= L + 0.1 and L - sh.top <= 0.45 and sh.bottom - L >= 0.4:
            return L
    return None


def _filling(sh: RestShape) -> int | None:
    """A stroke from a line down to the next one (a breve rest), as opposed to one hanging
    half way down the space (a semibreve rest). Iubilemus Cantus m25: breve 0.74-1.92 spaces
    below the top line, semibreve 0.78-1.69 next to it. -> the upper line."""
    for L in range(4):
        if sh.top <= L + 0.15 and L - sh.top <= 0.45 and sh.bottom - L >= 0.9:
            return L
    return None


def _sharp_in_space(sh: RestShape) -> int | None:
    """The 1597 Gardano partbooks print the sharp as a small hourglass (a cross in a box) that
    sits inside a space without touching its lines; the model reads it as a semiminim or fusa
    rest. A rest stroke is thin (about 0.3 spaces here) and stands on or hangs from a line, or
    fills a space from line to line. -> the space (0 = top) or None."""
    if not (sh.width >= 0.48 and 0.45 <= sh.height <= 0.8):
        return None
    k = int(np.floor(sh.top))
    if not (0 <= k <= 3):
        return None
    if sh.top - k >= 0.1 and (k + 1) - sh.bottom >= 0.08:
        return k
    return None


def is_x_sharp(sh: RestShape) -> bool:
    """This print's sharp as an X filling a space: about twice as wide as a rest stroke all the
    way down, with no flag, or with ink on both sides alike (the X's arms; a rest's flag is on
    one side)."""
    if not (sh.ok and sh.body_width >= 0.42 and sh.height <= 1.1):
        return False
    noflag = sh.hook_right < 0.25 and sh.hook_left < 0.25
    both = min(sh.hook_right, sh.hook_left) >= 0.2 and min(sh.hook_right, sh.hook_left) >= 0.5 * max(sh.hook_right, sh.hook_left)
    return (noflag and sh.width >= 0.36) or both


def classify(shape: RestShape, model_cls: str) -> tuple[str, str, bool]:
    """-> (class, reason, sure). Only the short rests (breve and below) are decided here; for
    long and maxima rests the model's class is kept. When the shape fits no rule clearly, the
    model's class is kept and `sure` is False."""
    if not shape.ok:
        return model_cls, "the rest's shape could not be measured", False
    if model_cls in ("rest.maxima", "rest.longa.perfecta", "rest.longa.imperfecta"):
        return model_cls, "long rests are not checked", False
    sharp = _sharp_in_space(shape)
    if sharp is not None:
        return "accid.sharp", (f"not a rest: a sign {shape.width:.2f} spaces wide and {shape.height:.2f} tall "
                               f"standing free in space {sharp} (counted from the top), the shape of this "
                               "print's sharp"), True
    if is_x_sharp(shape):
        return "accid.sharp", (f"not a rest: a sign {shape.body_width:.2f} spaces wide all the way down "
                               f"(a rest stroke is about 0.3) and {shape.height:.2f} tall, with no flag: "
                               "the shape of this print's sharp, an X filling a space"), True
    hang = _hanging(shape)
    if shape.hook_right >= 0.25 and shape.hook_right >= 2 * shape.hook_left and hang is None:
        return "rest.semiminima", f"a stroke with a flag to the right ({shape.hook_right:.2f} spaces)", True
    if shape.hook_left >= 0.25 and shape.hook_left >= 2 * shape.hook_right and hang is None:
        return "rest.fusa", f"a stroke with a flag to the left ({shape.hook_left:.2f} spaces)", shape.hook_left >= 0.35
    if shape.height >= 2.7:
        return ("rest.longa.perfecta", f"a stroke {shape.height:.2f} spaces tall, across three spaces",
                shape.height <= 3.4)
    if shape.height >= 1.75:
        return ("rest.longa.imperfecta", f"a stroke {shape.height:.2f} spaces tall, across two spaces",
                shape.height <= 2.7)
    if shape.height >= 1.4:
        return "rest.brevis", f"a block {shape.height:.2f} spaces tall, filling a space", shape.height <= 2.3
    fill = _filling(shape)
    if fill is not None:
        return "rest.brevis", f"a block filling the space below line {5 - fill} (counted from the bottom)", True
    if hang is not None:
        return "rest.semibrevis", f"a block hanging from line {5 - hang} (counted from the bottom)", True
    if _standing(shape):
        return "rest.minima", f"a plain stroke standing on line {5 - round(shape.bottom)} (counted from the bottom)", True
    return model_cls, "the shape fits no rest clearly", False
