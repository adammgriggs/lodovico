"""Where on the staff a symbol sits.

Staff positions count diatonic steps up from the bottom line: 0 = bottom line, 1 = the first
space, 2 = the second line, ... 8 = the top line; -1 is the space below the staff, 9 the space
above it, and so on (ledger lines alike).
"""
from __future__ import annotations

import numpy as np

STEMMED = {"note.longa", "note.maxima", "note.minima", "note.semiminima", "note.fusa", "note.semifusa",
           "note.longa.colored", "note.maxima.colored", "note.minima.colored"}
NARROW = 0.75          # a stemmed note's box narrower than this (in spaces) is widened for the head


def _otsu(a: np.ndarray) -> int:
    hist = np.bincount(a.ravel(), minlength=256).astype(float)
    tot = hist.sum()
    w = np.cumsum(hist)
    mu = np.cumsum(hist * np.arange(256))
    with np.errstate(divide="ignore", invalid="ignore"):
        b = (mu[-1] * w / tot - mu) ** 2 / (w * (tot - w))
    b[~np.isfinite(b)] = 0
    return int(np.argmax(b))


def head_y(gray: np.ndarray | None, cls: str, box, space: float, line_ys=None) -> tuple[float, str]:
    """The y of the note head (or the reference point of a sign), and how it was found.
    line_ys (top first) lets the staff lines be taken out before the head is looked for."""
    x, y, w, h = (float(v) for v in box)
    cy = y + h / 2
    if cls == "accid.flat":
        # The bowl sits on the flat's own line or space. A fixed fraction of the
        # box is only a fallback: a box shifted up the stem reads the flat too high.
        if gray is not None:
            found = flat_bowl_y(gray, box, space, line_ys)
            if found is not None:
                return found, "the bowl of the flat"
        return y + 0.72 * h, "the bowl of the flat"
    if cls not in STEMMED or gray is None or h < 1.6 * space:
        return cy, "the middle of the box"
    if w < NARROW * space:
        # a box narrower than a head has probably cut it (Iubilemus Cantus m57: a 12 px box on
        # a 16 px diamond, its top 8 px cut off, read a step high): measure in a box one space
        # wide around the stem, half a space longer at both ends
        x, w = x + w / 2 - space / 2, space
        y, h = y - space / 2, h + space
    X0, X1 = int(max(0, x)), int(min(gray.shape[1], x + w))
    Y0, Y1 = int(max(0, y)), int(min(gray.shape[0], y + h))
    if X1 - X0 < 3 or Y1 - Y0 < 3:
        return cy, "the middle of the box"
    big = gray[max(0, Y0 - int(space)):Y1 + int(space), max(0, X0 - int(space)):X1 + int(space)]
    ink = gray[Y0:Y1, X0:X1] <= _otsu(big)   # otsu: class 0 is <= t
    line_extent = {}            # staff-line row -> the head's extent there, from the rows around it
    if line_ys is not None:
        th = max(1, int(round(0.12 * space)))
        for ly in line_ys:
            r = int(round(ly - Y0))
            a, b = r - th, r + th
            if b < 0 or a >= ink.shape[0]:
                continue
            up = ink[a - 1] if a - 1 >= 0 else np.zeros(ink.shape[1], bool)
            dn = ink[b + 1] if b + 1 < ink.shape[0] else np.zeros(ink.shape[1], bool)
            ink[max(0, a):min(ink.shape[0], b + 1)] = (up & dn)[None, :]
            # a diamond's slanted edges are at other columns above and below the line, so
            # up & dn can lose them (Iubilemus Octavus m112: a head centred on a line split in two
            # and read a step high); when it keeps less than half of both rows' extent, the
            # extent there is the mean of the rows around it
            cu, cd, cb = np.where(up)[0], np.where(dn)[0], np.where(up & dn)[0]
            both = cb.max() - cb.min() + 1 if len(cb) else 0
            if len(cu) and len(cd) and both < 0.5 * min(cu.max() - cu.min() + 1, cd.max() - cd.min() + 1):
                ext = ((cu.min() + cd.min()) / 2, (cu.max() + cd.max()) / 2)
                for rr in range(max(0, a), min(ink.shape[0], b + 1)):
                    line_extent[rr] = ext
    if cls.startswith(("note.longa", "note.maxima")):
        # a square (often hollow) head on a stem: the rows whose ink spans most of the box
        span = np.zeros(ink.shape[0])
        for r in range(ink.shape[0]):
            cols = np.where(ink[r])[0]
            if len(cols):
                span[r] = cols.max() - cols.min() + 1
        wide = span >= 0.6 * ink.shape[1]
        best, cur, start = (0, 0, 0), 0, 0
        for r, v in enumerate(list(wide) + [False]):
            if v:
                if cur == 0:
                    start = r
                cur += 1
            else:
                if cur > best[0]:
                    best = (cur, start, r - 1)
                cur = 0
        if best[0] >= max(2, int(0.4 * space)):
            return Y0 + (best[1] + best[2] + 1) / 2, "the square head (rows spanning the box)"
    # a diamond head (hollow or black): the block of rows whose ink spans more than half the
    # widest row; its middle is the head's middle (an outline's thick edge does not pull it)
    span = np.zeros(ink.shape[0])
    for r in range(ink.shape[0]):
        cols = np.where(ink[r])[0]
        if r in line_extent:
            lo, hi = line_extent[r]
            span[r] = hi - lo + 1
        elif len(cols):
            span[r] = cols.max() - cols.min() + 1
    if span.max() >= 0.5 * space:
        wide = span >= 0.55 * span.max()
        runs, cur, start = [], 0, 0
        for r, v in enumerate(list(wide) + [False]):
            if v:
                if cur == 0:
                    start = r
                cur += 1
            else:
                if cur:
                    runs.append((cur, start, r - 1))
                cur = 0
        runs = [t for t in runs if 0.3 * space <= t[0] <= 1.6 * space]
        if runs:
            # a fusa's flag is a block as wide as a head at the other end of the stem, but only
            # to the right of it (Iubilemus Septimus m50: the flag read as the head, d5 for e4);
            # a head reaches left of the stem too
            stem = int(np.argmax(ink.sum(0)))

            def left_reach(t):
                lo = []
                for rr in range(t[1], t[2] + 1):
                    if rr in line_extent:
                        lo.append(line_extent[rr][0])
                    else:
                        c = np.where(ink[rr])[0]
                        if len(c):
                            lo.append(c.min())
                return stem - min(lo) if lo else 0
            heads = [t for t in runs if left_reach(t) >= 0.25 * space] if len(runs) > 1 else runs
            best = max(heads or runs)
            return Y0 + (best[1] + best[2] + 1) / 2, "the note head (rows wider than the stem)"
    # the head is the part much wider than the stem: ink count per row, in a window one
    # head tall; the best window is the head
    cnt = ink.sum(1).astype(float)
    win = max(2, int(round(0.8 * space)))
    if len(cnt) <= win:
        return cy, "the middle of the box"
    sm = np.convolve(cnt, np.ones(win), "valid")
    r0 = int(np.argmax(sm))
    rows = np.arange(r0, r0 + win)
    wts = cnt[r0:r0 + win]
    if wts.sum() <= 0:
        return cy, "the middle of the box"
    return Y0 + float((rows * wts).sum() / wts.sum()) + 0.5, "the note head (densest part of the ink)"


def flat_bowl_y(gray: np.ndarray, box, space: float, line_ys=None) -> float | None:
    """The height of a flat's bowl, from the ink.

    A flat is a stem with a round or square bowl. The bowl is the wide part.
    Its middle is the staff step the flat names. Staff lines are left out so a
    line crossing the bowl does not pull the reading. The search reaches a
    little past the box, because a detector box can sit high on the stem and
    still cover the bowl. Returns None when the bowl cannot be seen.
    """
    if gray is None or not (space and space > 1):
        return None
    x, y, w, h = (float(v) for v in box)
    pad_x, pad_y = 0.25 * space, 0.55 * space
    X0 = int(max(0, x - pad_x))
    X1 = int(min(gray.shape[1], x + w + pad_x))
    Y0 = int(max(0, y - pad_y))
    Y1 = int(min(gray.shape[0], y + h + pad_y))
    if X1 - X0 < 3 or Y1 - Y0 < 4:
        return None
    big = gray[max(0, Y0 - int(space)):min(gray.shape[0], Y1 + int(space)),
               max(0, X0 - int(space)):min(gray.shape[1], X1 + int(space))]
    if big.size == 0:
        return None
    ink = gray[Y0:Y1, X0:X1] <= _otsu(big)
    rows = np.arange(Y0, Y1)
    on_line = np.zeros(len(rows), bool)
    if line_ys is not None:
        thick = max(1, int(round(0.12 * space)))
        for ly in line_ys:
            on_line |= np.abs(rows - float(ly)) <= thick
    width = np.zeros(len(rows))
    for i in range(len(rows)):
        if on_line[i]:
            continue
        xs = np.where(ink[i])[0]
        if len(xs):
            width[i] = xs[-1] - xs[0] + 1
    # Bridge the rows a staff line hid, so a bowl crossed by a line stays one shape.
    for i in np.where(on_line)[0]:
        above = width[i - 1] if i else 0.0
        below = width[i + 1] if i + 1 < len(width) else 0.0
        width[i] = max(above, below)
    if width.max() < 0.28 * space:
        return None
    wide = width >= max(0.32 * space, 0.55 * float(width.max()))
    idx = np.where(wide)[0]
    if len(idx) < 2:
        return None
    # A square bowl is wide only on its top and bottom bars. Join wide rows
    # that belong to the same bowl, then take the tallest group.
    runs: list[tuple[int, int]] = []
    start = prev = int(idx[0])
    gap = max(2, int(round(0.45 * space)))
    for i in list(map(int, idx[1:])) + [None]:
        if i is None or i > prev + gap:
            runs.append((start, prev))
            if i is not None:
                start = i
        if i is not None:
            prev = i
    tall = [r for r in runs if r[1] - r[0] + 1 >= max(3, int(round(0.35 * space)))] or runs
    a, b = max(tall, key=lambda r: (r[1] - r[0], r[1]))
    weights = width[a:b + 1]
    centres = np.arange(a, b + 1)
    if weights.sum() <= 0:
        return None
    return float(Y0 + (centres * weights).sum() / weights.sum())


def staff_position(y: float, line_ys: list[float]) -> tuple[int, float]:
    """y -> (nearest staff position, the distance from it in steps). line_ys: top line first."""
    ys = np.asarray(line_ys, float)
    bottom, top = ys[4], ys[0]
    step = (bottom - top) / 8.0
    if not step > 0:
        raise ValueError("bad staff lines")
    p = (bottom - y) / step
    n = int(round(p))
    return n, abs(p - n)


def c_clef_line(gray: np.ndarray | None, box, line_ys: list[float], space: float,
                prefer: int | None = None) -> tuple[int | None, str]:
    """The line of a C clef (or of an F clef, whose square blocks and rhombs sit the same way):
    the staff line with a solid block of ink filling the space just above it and the space
    just below it. Each space is measured over its middle 60 %, so a clef frame's cap or a
    smudge just outside the staff does not count as a block (an F clef and a tall C clef
    frame both reach beyond the staff). Returns (line index 0 = top .. 4 = bottom, or None).

    prefer: the line of the same clef on the staff before. When it has blocks on both sides too
    and is within 0.15 of the best, it is kept: a part's clef seldom changes, and a smudge filling
    the space next to the clef raises the line beside it (Iubilemus Quintus page 27 staff 5 read C4 for
    C3, 23 pitches a third low)."""
    if gray is None:
        return None, "no image"
    x, y, w, h = (float(v) for v in box)
    X0, X1 = int(max(0, x)), int(min(gray.shape[1], x + w))
    if X1 - X0 < 3:
        return None, "box too small"
    big = gray[int(max(0, y - space)):int(min(gray.shape[0], y + h + space)), X0:X1]
    if big.size == 0:
        return None, "box outside the page"
    thr = _otsu(big)
    ext = [line_ys[0] - space] + [float(v) for v in line_ys] + [line_ys[4] + space]

    def fill(a, b):
        r0, r1 = int(max(0, a + 0.2 * (b - a))), int(min(gray.shape[0], a + 0.8 * (b - a)))
        if r1 <= r0:
            return 0.0
        return float((gray[r0:r1, X0:X1] <= thr).mean())
    sp = [fill(a, b) for a, b in zip(ext[:-1], ext[1:])]     # above the staff, 4 spaces, below
    scores = []
    for i, ly in enumerate(line_ys):
        if not (y - 0.3 * space <= ly <= y + h + 0.3 * space):
            continue
        scores.append((min(sp[i], sp[i + 1]), i))
    if not scores:
        return None, "no staff line inside the clef's box"
    scores.sort(reverse=True)
    score, best = scores[0]
    if prefer is not None and prefer != best and score >= 0.4:
        alt = next((sc for sc, i in scores if i == prefer), None)
        if alt is not None and alt >= 0.4 and score - alt < 0.15:
            return prefer, (f"blocks on both sides of line {prefer + 1} (ink {alt:.2f}) and of line {best + 1} "
                            f"({score:.2f}); kept line {prefer + 1}, the clef's line on the staff before")
    if score < 0.4:
        return None, f"no line with a block on both sides (best {score:.2f})"
    if len(scores) > 1 and score - scores[1][0] < 0.05:
        return None, (f"two lines have blocks on both sides (lines {best + 1} and {scores[1][1] + 1} "
                      f"from the top, ink {score:.2f} / {scores[1][0]:.2f})")
    return best, f"blocks fill the spaces on both sides of the line (ink {score:.2f})"
