"""Synthetic staff strips for training the symbol detector and the whole-staff reader.

Clean-room: our own drawing code, glyphs from Bravura (SMuFL, OFL) and lyrics in
Cormorant Garamond (OFL). No page from MODE, JRP, SEILS or IMSLP is drawn here.

    make_strip(seed, width=512) -> (image uint8 [100 x width], [(class_index, x, y, w, h), ...])
    make_labelled(seed, width=512) -> (image, boxes, agnostic tokens)

A strip looks like what lodovico.symbols.strips.extract cuts from a page: one staff
straightened, 10 px per staff space, the middle line at row 50. Everything is decided by the
seed, so a strip can always be made again. Symbols are drawn at a larger size (11-22 px per
space), the page is aged (paper, show-through, ink spread, broken lines, tilt, curvature,
specks, blur), and the strip is then reduced to 10 px per space, sometimes thresholded to
black and white, sometimes JPEG-compressed. The boxes are the symbols' own ink after all of
that, so they are as tight as the hand-tagged ones.

The whole-staff reader is also shown four kinds of strip that the Sinfonie 1610 trial
got wrong: a fusa flag beside a minim head, runs of rests, a coloured (filled) breve,
and a breve sitting next to a sharp. Those strips are still ordinary synthetic drawings;
they just make the confusing pairs common enough to learn.
"""
from __future__ import annotations

import io
import sys
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(ROOT / "src"))
import period  # noqa: E402
from lodovico.symbols.agnostic import takes_position, token_for  # noqa: E402
from lodovico.symbols.classes import CLASSES, INDEX  # noqa: E402
from lodovico.symbols.strips import HEIGHT, MID, SPACE  # noqa: E402

ASSETS = Path(__file__).resolve().parent / "assets"

# glyph choices per class: (codepoint, vertical-flip allowed)
G = {
    "note.maxima": [(0xE95C, False)], "note.longa": [(0xE95D, True)],
    "note.brevis": [(0xE95E, False), (0xE937, False), (0xE935, False)],
    "note.semibrevis": [(0xE962, False), (0xE939, False), (0xE93C, False)],
    "note.minima": [(0xE95F, True)], "note.semiminima": [(0xE960, True)], "note.fusa": [(0xE961, True)],
    "note.maxima.colored": [(0xE950, True)], "note.longa.colored": [(0xE951, True)],
    "note.brevis.colored": [(0xE952, False), (0xE934, False)],
    "note.semibrevis.colored": [(0xE953, False), (0xE938, False), (0xE93D, False)],
    "note.minima.colored": [(0xE954, True)],
    "rest.maxima": [(0xE9F0, False)], "rest.longa.perfecta": [(0xE9F1, False)],
    "rest.longa.imperfecta": [(0xE9F2, False)], "rest.brevis": [(0xE9F3, False)],
    "rest.semibrevis": [(0xE9F4, False)], "rest.minima": [(0xE9F5, False)],
    "rest.semiminima": [(0xE9F6, False)], "rest.fusa": [(0xE9F7, False)],
    "clef.C": [(0xE907, False), (0xE908, False), (0xE909, False), (0xE90A, False), (0xE90B, False), (0xE906, False)],
    "clef.F": [(0xE904, False), (0xE903, False)], "clef.G": [(0xE901, False), (0xE900, False)],
    "mensur.O": [(0xE911, False)], "mensur.O.dot": [(0xE910, False)], "mensur.C": [(0xE915, False)],
    "mensur.C.dot": [(0xE914, False)], "mensur.O.slash": [(0xE912, False)],
    "mensur.C.slash": [(0xE918, False), (0xE917, False)], "mensur.C.reversed": [(0xE916, False)],
    "accid.flat": [(0xE9E0, False), (0xE9E4, False)], "accid.sharp": [(0xE9E3, False)],
    "accid.natural": [(0xE9E2, False), (0xE9E5, False)],
    "custos": [(0xEA02, False), (0xEA03, False)],
}
# how often each kind of symbol appears in the body of a staff (roughly as in the prints).
# Rests, fusae and coloured breves are a little more common than a raw count of one
# page, so the reader sees the shapes the Sinfonie trial missed.
BODY = {
    "note.minima": 26, "note.semiminima": 12, "note.semibrevis": 14, "note.brevis": 6, "note.longa": 2,
    "note.maxima": 0.5, "note.fusa": 5, "note.minima.colored": 1, "note.semibrevis.colored": 2,
    "note.brevis.colored": 3.2, "note.longa.colored": 0.8, "note.maxima.colored": 0.3,
    "rest.minima": 5, "rest.semibrevis": 5, "rest.brevis": 4.5, "rest.semiminima": 2.4, "rest.fusa": 1.2,
    "rest.longa.perfecta": 1.0, "rest.longa.imperfecta": 1.6, "rest.maxima": 0.4,
    "accid.flat": 2.4, "accid.sharp": 2.8, "accid.natural": 0.7, "barLine": 1.0,
    "mensur.C.slash": 1.3, "mensur.O": 0.7, "mensur.C": 0.8, "mensur.O.slash": 0.45,
    "mensur.C.dot": 0.35, "mensur.O.dot": 0.35, "mensur.C.reversed": 0.4,
    "mensur.C.reversed.slash": 0.35, "proport.3": 0.45, "proport.3_2": 0.3, "proport.2": 0.25,
    "clef.C": 0.4, "clef.F": 0.15,
}
NOTES = {c for c in BODY if c.startswith("note.")}
LETTERS = "aaabcdeeefghiiilmmnnoopqrrssttuuuv"
WORDS = ["Iubilemus", "singuli", "dies", "festu", "celebrantes", "honore", "beati", "Marci", "Euangelistae",
         "Ah", "partiale", "cruda", "morte", "Chi", "te", "brama", "fugge", "Alma", "Anchor", "cieca", "tu",
         "dormi", "Kyrie", "eleison", "Gloria", "Amen", "et", "in", "terra", "pax", "hominibus", "ij"]


@lru_cache(maxsize=64)
def _font(name: str, size: int):
    return ImageFont.truetype(str(ASSETS / name), size)


def _glyph_mask(cp: int, size: int, flip: bool) -> tuple[np.ndarray, int, int]:
    """Glyph as a float mask, and the offset of its origin (left, baseline) inside the mask."""
    f = _font("Bravura.otf", size)
    pad = size
    im = Image.new("L", (size * 3, size * 3), 0)
    ImageDraw.Draw(im).text((pad, 2 * size), chr(cp), font=f, fill=255, anchor="ls")
    a = np.asarray(im, np.float32) / 255.0
    ox, oy = pad, 2 * size
    if flip:   # turn the stem the other way: flip around the notehead (the baseline)
        a = a[::-1]
        oy = a.shape[0] - 1 - oy
    return a, ox, oy


def _paste(canvas, ids, mask, x, y, sid, thr=0.35):
    """Add mask at (x, y) (top-left) into canvas (max) and mark its pixels with sid."""
    H, W = canvas.shape
    h, w = mask.shape
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(W, x + w), min(H, y + h)
    if x1 <= x0 or y1 <= y0:
        return
    m = mask[y0 - y:y1 - y, x0 - x:x1 - x]
    np.maximum(canvas[y0:y1, x0:x1], m, out=canvas[y0:y1, x0:x1])
    if sid is not None:
        sel = m > thr
        ids[y0:y1, x0:x1][sel] = sid


def _trim(a):
    ys, xs = np.where(a > 0.05)
    if not len(xs):
        return a, 0, 0
    return a[ys.min():ys.max() + 1, xs.min():xs.max() + 1], int(xs.min()), int(ys.min())


def make_strip(seed: int, width: int = 512, *, age: bool = True):
    img, boxes, _tokens = _staff(seed, width, age=age)
    return img, boxes


def make_labelled(seed: int, width: int = 512, *, age: bool = True, focus: str | None = None):
    """The strip, the boxes, and the agnostic token sequence (shape and staff position).

    The tokens are in left-to-right order and use the position the symbol was
    drawn at, not the centre of a box that also contains a stem.

    ``focus`` asks for one of the Sinfonie trial's hard cases:
    ``fusa``, ``rests``, ``colored_breve``, or ``breve_sharp``. ``None`` draws
    an ordinary staff, which still includes those shapes at the BODY rates.
    """
    return _staff(seed, width, age=age, focus=focus)


def _note_mask(cls: str, S: float, rng, flip: bool) -> np.ndarray | None:
    """A hand-drawn note, used when the trial showed the font glyph was too easy to mix up.

    A minim is a void diamond on a plain stem. A fusa is the same diamond with a
    clear hooked flag, so the flag cannot be read as a second notehead. A breve
    is a void rectangle with short side ticks; a coloured breve is the same
    rectangle filled in. Returning None leaves the music font in charge.
    """
    if cls not in ("note.minima", "note.fusa", "note.brevis", "note.brevis.colored",
                   "note.semiminima", "note.semibrevis"):
        return None
    void = "colored" not in cls and cls != "note.semiminima"
    head_w = S * float(rng.uniform(0.95, 1.25))
    head_h = S * float(rng.uniform(0.72, 0.95))
    stem_h = S * float(rng.uniform(2.6, 3.4))
    flag = cls == "note.fusa"
    breve = cls.startswith("note.brevis")
    pad = int(S * 0.4) + 2
    if breve:
        w = int(head_w + S * 0.55) + 2 * pad
        h = int(head_h + S * 0.35) + 2 * pad
        m = np.zeros((h, w), np.float32)
        x0, y0 = pad, pad
        x1, y1 = int(pad + head_w), int(pad + head_h)
        t = max(1, int(round(S * rng.uniform(0.08, 0.14))))
        if cls.endswith(".colored"):
            cv2.rectangle(m, (x0, y0), (x1, y1), 1, -1)
        else:
            cv2.rectangle(m, (x0, y0), (x1, y1), 1, t)
        tick = max(2, int(S * 0.28))
        cv2.line(m, (x0, y0 - tick // 2), (x0, y1 + tick // 2), 1, t)
        cv2.line(m, (x1, y0 - tick // 2), (x1, y1 + tick // 2), 1, t)
        return np.clip(m, 0, 1)
    w = int(head_w + (S * 1.15 if flag else S * 0.35)) + 2 * pad
    h = int(stem_h + head_h) + 2 * pad
    m = np.zeros((h, w), np.float32)
    cx = pad + int(head_w / 2)
    cy = pad + int(stem_h + head_h / 2) if not flip else pad + int(head_h / 2)
    diamond = np.array([
        [cx, int(cy - head_h / 2)],
        [int(cx + head_w / 2), cy],
        [cx, int(cy + head_h / 2)],
        [int(cx - head_w / 2), cy],
    ], np.int32)
    t = max(1, int(round(S * rng.uniform(0.08, 0.14))))
    if void:
        cv2.polylines(m, [diamond], True, 1, t)
    else:
        cv2.fillConvexPoly(m, diamond, 1)
    stem_x = int(cx + head_w / 2) - t
    if flip:
        y_a, y_b = cy, min(h - 1, cy + int(stem_h))
    else:
        y_a, y_b = max(0, cy - int(stem_h)), cy
    cv2.line(m, (stem_x, y_a), (stem_x, y_b), 1, t)
    if flag:
        # The flag hooks away from the stem and stays thinner than a notehead,
        # which is the distinction the Sinfonie trial lost.
        hook = int(S * rng.uniform(0.7, 1.05))
        yf = y_b if flip else y_a
        direction = 1 if not flip else -1
        pts = np.array([
            [stem_x, yf],
            [stem_x + hook, yf + direction * int(S * 0.15)],
            [stem_x + int(hook * 0.7), yf + direction * int(S * 0.55)],
        ], np.int32)
        cv2.polylines(m, [pts], False, 1, max(1, t - 1 if t > 1 else 1))
    if flip:
        m = m[::-1]
    return np.clip(m, 0, 1)


def _staff(seed: int, width: int = 512, *, age: bool = True, focus: str | None = None):
    rng = np.random.default_rng(seed)
    S = float(rng.uniform(11, 22))                 # render scale: pixels per staff space
    R = S / SPACE
    H, W = int(round(HEIGHT * R)), int(round(width * R))
    ink = np.zeros((H, W), np.float32)             # music + text ink (0..1)
    ids = np.zeros((H, W), np.int32)               # which symbol each pixel belongs to (0 = none)
    mid = MID * R

    def line_y(i):       # i = 0 (bottom) .. 4 (top)
        return mid + (2 - i) * S

    def pos_y(p):        # p = staff position in half spaces: 0 = bottom line, 8 = top line
        return mid + (4 - p) * S / 2

    T = max(1.0, S * float(rng.uniform(0.07, 0.16)))
    # staff lines: slightly wavy, broken here and there, ends inside the strip
    xa = int(rng.uniform(0.6, 1.8) * S) if rng.random() < 0.7 else 0
    xb = W - (int(rng.uniform(0.6, 1.8) * S) if rng.random() < 0.7 else 0)
    xs = np.arange(W)
    wave = (rng.uniform(0, 0.12) * S) * np.sin(xs / W * np.pi * rng.uniform(0.5, 2) + rng.uniform(0, 6))
    for i in range(5):
        yy = line_y(i) + wave + rng.normal(0, 0.15)
        darkness = rng.uniform(0.85, 1.0)
        x = xa
        while x < xb:
            seg = int(rng.uniform(3, 14) * S) if rng.random() < 0.5 else xb - x
            x2 = min(xb, x + seg)
            for xx in range(x, x2):
                yc = yy[xx]
                t = T * rng.uniform(0.85, 1.15) if rng.random() < 0.05 else T
                y0, y1 = int(np.floor(yc - t / 2)), int(np.ceil(yc + t / 2))
                ink[max(0, y0):max(0, y1), xx] = np.maximum(ink[max(0, y0):max(0, y1), xx], darkness)
            x = x2 + (int(rng.uniform(0.05, 0.6) * S) if rng.random() < 0.4 else 0)

    boxes_src = []          # (sid, class, staff position or None)
    sid = 0

    def place(cls, p, x, scale=1.0, flip=False, darkness=1.0):
        nonlocal sid
        drawn = None
        # Period shapes most of the time; the music font still appears, so both are learned.
        if cls.startswith("note.") and rng.random() < 0.72:
            drawn = _note_mask(cls, S * scale, rng, flip)
        if drawn is None and (rng.random() < 0.8 or cls not in G):
            drawn = period.period_mask(cls, S * scale, rng)
        if drawn is not None and drawn.size:
            a = drawn
            if flip and cls not in ("note.minima", "note.fusa", "note.brevis", "note.brevis.colored",
                                    "note.semiminima", "note.semibrevis"):
                a = a[::-1]
            centered = True
        else:
            cp, can_flip = G[cls][rng.integers(len(G[cls]))]
            size = max(8, int(round(4 * S * scale)))
            a, ox, oy = _glyph_mask(cp, size, flip and can_flip)
            a, tx, ty = _trim(a)
            centered = False
        if not a.size:
            return x
        if rng.random() < 0.5:   # type is never quite even: stretch a little
            fx, fy = rng.uniform(0.8, 1.15), rng.uniform(0.9, 1.15)
            a = cv2.resize(a, (max(1, int(a.shape[1] * fx)), max(1, int(a.shape[0] * fy))))
            if not centered:
                tx, ty, ox, oy = tx * fx, ty * fy, ox * fx, oy * fy
        sid += 1
        if centered:
            top = int(round(pos_y(p) - a.shape[0] / 2))
        else:
            top = int(round(pos_y(p) - (oy - ty)))
        _paste(ink, ids, a * darkness, int(x), top, sid)
        boxes_src.append((sid, cls, int(p) if takes_position(cls) else None))
        return x + a.shape[1]

    def place_dot(x, p):
        nonlocal sid
        r = S * rng.uniform(0.14, 0.24)
        d = int(2 * r + 3)
        yy, xx = np.mgrid[0:d, 0:d]
        m = (((xx - d / 2) ** 2 + (yy - d / 2) ** 2) <= r * r).astype(np.float32)
        sid += 1
        _paste(ink, ids, m, int(x), int(pos_y(p) - d / 2), sid)
        boxes_src.append((sid, "dot", int(p) if takes_position("dot") else None))
        return x + d

    def place_bar(x, kind):
        nonlocal sid
        th = max(1, int(T * rng.uniform(1.3, 2.6)))
        full = rng.random() < 0.6
        yt, yb = (line_y(4), line_y(0)) if full else (line_y(3), line_y(1))
        if kind == "barLine":
            sid += 1
            m = np.ones((int(yb - yt) + 1, th), np.float32)
            _paste(ink, ids, m, int(x), int(yt), sid)
            boxes_src.append((sid, "barLine", None))
            return x + th
        if kind == "barLine.double":
            gap = int(S * rng.uniform(0.2, 0.5))
            m = np.zeros((int(yb - yt) + 1, 2 * th + gap), np.float32)
            m[:, :th] = 1
            m[:, th + gap:] = 1
            sid += 1
            _paste(ink, ids, m, int(x), int(yt), sid)
            boxes_src.append((sid, "barLine.double", None))
            return x + m.shape[1]
        # repeat sign: dots in the spaces either side of the middle line
        sid += 1
        r = S * rng.uniform(0.15, 0.25)
        d = int(2 * r + 3)
        n = 2 if rng.random() < 0.75 else 4
        ps = [3, 5] if n == 2 else [1, 3, 5, 7]
        top = int(pos_y(max(ps)) - d / 2)
        m = np.zeros((int(pos_y(min(ps)) - pos_y(max(ps))) + 2 * d, d), np.float32)
        yy, xx = np.mgrid[0:d, 0:d]
        dot = (((xx - d / 2) ** 2 + (yy - d / 2) ** 2) <= r * r).astype(np.float32)
        for p in ps:
            o = int(pos_y(p) - d / 2) - top
            m[o:o + d] = np.maximum(m[o:o + d], dot)
        _paste(ink, ids, m, int(x), top, sid)
        boxes_src.append((sid, "repeat.sign", None))
        return x + d

    # ---- the music, left to right
    x = xa + S * rng.uniform(0.2, 0.8)
    if rng.random() < 0.85:
        c = "clef.C" if rng.random() < 0.8 else ("clef.F" if rng.random() < 0.7 else "clef.G")
        x = place(c, int(rng.choice([2, 4, 6, 8])) if c == "clef.C" else int(rng.choice([4, 6])), x) + S * rng.uniform(0.3, 1.0)
        if rng.random() < 0.62:  # a key signature, on the signature's own steps
            nsig = 1 if rng.random() < 0.72 else 2
            steps = [5, 3, 7] if rng.random() < 0.8 else [6, 3]
            kind = "accid.flat" if steps[0] == 5 else "accid.sharp"
            for p in steps[:nsig]:
                x = place(kind, int(p), x) + S * rng.uniform(0.15, 0.45)
        if rng.random() < 0.9:
            m = rng.choice(
                ["mensur.C.slash", "mensur.C", "mensur.O", "mensur.O.slash", "mensur.C.dot",
                 "mensur.O.dot", "mensur.C.reversed", "mensur.C.reversed.slash"],
                p=[.34, .16, .12, .08, .07, .06, .09, .08])
            x = place(str(m), 4, x) + S * rng.uniform(0.15, 0.55)
            if rng.random() < 0.28:
                fig = rng.choice(["proport.3", "proport.3_2", "proport.2"], p=[.5, .3, .2])
                x = place(str(fig), 4, x) + S * rng.uniform(0.25, 0.8)
    names = list(BODY)
    probs = np.array([BODY[n] for n in names], float)
    probs /= probs.sum()
    end = xb - S * (2.5 if rng.random() < 0.6 else 0.5)
    dense = rng.uniform(0.8, 2.0)
    # Focused strips put the confusing pair on the staff first, then fill the rest as usual.
    if focus == "fusa":
        for _ in range(int(rng.integers(3, 6))):
            p = int(rng.integers(-1, 10))
            cls = "note.fusa" if rng.random() < 0.55 else "note.minima"
            x = place(cls, p, x, scale=rng.uniform(0.95, 1.15),
                      flip=rng.random() < 0.4) + S * rng.uniform(0.25, 0.7)
    elif focus == "rests":
        nrest = int(rng.integers(3, 7))
        rest_kinds = ["rest.minima", "rest.semibrevis", "rest.brevis", "rest.semiminima",
                      "rest.longa.imperfecta", "rest.fusa"]
        for _ in range(nrest):
            cls = str(rng.choice(rest_kinds))
            dark = float(rng.uniform(0.45, 1.0))  # faint and heavy rests both appear
            x = place(cls, int(rng.choice([2, 4, 6])), x, darkness=dark) + S * rng.uniform(0.2, 0.55)
    elif focus == "colored_breve":
        for _ in range(int(rng.integers(2, 5))):
            p = int(rng.integers(0, 9))
            cls = "note.brevis.colored" if rng.random() < 0.7 else "note.brevis"
            x = place(cls, p, x) + S * rng.uniform(0.3, 0.8)
    elif focus == "breve_sharp":
        for _ in range(int(rng.integers(3, 6))):
            p = int(rng.integers(0, 9))
            if rng.random() < 0.5:
                x = place("note.brevis", p, x) + S * rng.uniform(0.15, 0.4)
                x = place("accid.sharp", p, x) + S * rng.uniform(0.2, 0.5)
            else:
                x = place("accid.sharp", p, x) + S * rng.uniform(0.15, 0.4)
                x = place("note.brevis", p, x) + S * rng.uniform(0.2, 0.5)
    while x < end - 1.5 * S:
        # a run of rests, which the Sinfonie trial often skipped
        if focus != "rests" and rng.random() < 0.08 and x > xa + 4 * S:
            for _ in range(int(rng.integers(2, 5))):
                if x >= end - 1.5 * S:
                    break
                cls = str(rng.choice(["rest.minima", "rest.semibrevis", "rest.brevis",
                                      "rest.semiminima", "rest.longa.imperfecta"]))
                x = place(cls, int(rng.choice([2, 4, 6])), x,
                          darkness=float(rng.uniform(0.5, 1.0))) + S * rng.uniform(0.15, 0.5)
            continue
        # a breve next to a sharp, so the two rectangles are not treated as one shape
        if focus != "breve_sharp" and rng.random() < 0.06 and x > xa + 3 * S:
            p = int(rng.integers(0, 9))
            x = place("note.brevis", p, x) + S * rng.uniform(0.12, 0.35)
            x = place("accid.sharp", int(np.clip(p + int(rng.integers(-1, 2)), -1, 10)), x)
            x += S * rng.uniform(0.2, 0.6)
            continue
        # a sign in the middle of a staff, not only at the start
        if rng.random() < 0.05 and x > xa + 6 * S:
            sign = str(rng.choice(
                ["mensur.C.slash", "mensur.C", "mensur.O", "proport.3", "proport.3_2", "mensur.C.reversed"],
                p=[.28, .18, .14, .18, .12, .10]))
            x = place(sign, 4, x) + S * rng.uniform(0.3, 0.9)
            continue
        cls = str(rng.choice(names, p=probs))
        if cls in NOTES:
            p = int(rng.integers(-3, 12))
            flip = cls in ("note.minima", "note.semiminima", "note.fusa", "note.longa", "note.minima.colored",
                           "note.longa.colored", "note.maxima.colored") and \
                rng.random() < (0.55 if p >= 6 else 0.12)
            x0 = x
            if rng.random() < 0.16 and cls in ("note.minima", "note.semiminima", "note.semibrevis", "note.fusa", "note.brevis"):
                acc = str(rng.choice(["accid.sharp", "accid.flat", "accid.natural"], p=[.5, .38, .12]))
                x = place(acc, p, x) + S * rng.uniform(0.05, 0.25)
                x0 = x
            x = place(cls, p, x, scale=rng.uniform(0.9, 1.2), flip=flip)
            if rng.random() < 0.12:
                x = place_dot(x + S * rng.uniform(0.15, 0.5), p if p % 2 else p + 1)
            # ledger lines below or above the staff (not a class: just ink)
            if p <= -2 or p >= 10:
                for q in (range(-2, p - 1, -2) if p <= -2 else range(10, p + 1, 2)):
                    yy = int(pos_y(q))
                    ink[max(0, yy - int(T / 2)):yy + int(np.ceil(T / 2)) + 1,
                        int(max(0, x0 - 0.3 * S)):int(min(W, x + 0.3 * S))] = 1.0
        elif cls.startswith("rest."):
            p = int(rng.choice([2, 4, 6]))
            x = place(cls, p, x)
        elif cls.startswith("accid."):
            # before a note, and sometimes up on a ledger, the way a signature accidental sits
            x = place(cls, int(rng.integers(-1, 10)), x)
        elif cls.startswith("mensur.") or cls.startswith("proport."):
            x = place(cls, 4, x)
        elif cls == "barLine":
            x = place_bar(x, "barLine")
        else:
            x = place(cls, 4 if cls.startswith("mensur") else int(rng.choice([2, 4, 6, 8])), x)
        x += S * rng.uniform(0.15, 1.6) / dense
    # the end of the staff: custos, or a double bar with repeat signs
    r = rng.random()
    if r < 0.45:
        place("custos", int(rng.integers(1, 9)), min(x, xb - 1.2 * S))
    elif r < 0.65:
        xx = min(x, xb - 1.5 * S)
        if rng.random() < 0.5:
            xx = place_bar(xx, "repeat.sign") + S * 0.2
        xx = place_bar(xx, "barLine.double") + S * 0.2
        if rng.random() < 0.4:
            place_bar(xx, "repeat.sign")
    # ---- what is not music: lyrics, a woodcut, show-through
    text = np.zeros_like(ink)
    if rng.random() < 0.75:
        for band in (["below"] + (["above"] if rng.random() < 0.4 else [])):
            size = int(S * rng.uniform(1.4, 2.2))
            f = _font("CormorantGaramond.ttf", size)
            im = Image.new("L", (W, H), 0)
            d = ImageDraw.Draw(im)
            y = line_y(0) + S * rng.uniform(1.4, 2.6) if band == "below" else line_y(4) - S * rng.uniform(1.2, 2.2)
            xx = rng.uniform(0, 3 * S)
            while xx < W:
                w = str(rng.choice(WORDS)) if rng.random() < 0.7 else "".join(rng.choice(list(LETTERS), rng.integers(2, 6)))
                d.text((xx, y), w, font=f, fill=255, anchor="ls")
                xx += d.textlength(w, font=f) + S * rng.uniform(0.8, 4)
            text = np.maximum(text, np.asarray(im, np.float32) / 255.0)
    if rng.random() < 0.12:      # a piece of a woodcut initial at the left
        wd = int(S * rng.uniform(1.5, 4))
        blob = (rng.random((H, wd)) < rng.uniform(0.25, 0.5)).astype(np.float32)
        blob = cv2.GaussianBlur(blob, (0, 0), S * 0.15)
        blob = (blob > 0.35).astype(np.float32)
        text[:, :wd] = np.maximum(text[:, :wd], blob)
        ids[:, :wd][blob > 0] = 0
    ink = np.maximum(ink, text)
    # ---- ageing. age=False keeps a clean strip (used for the first part of CTC training).
    if age and rng.random() < 0.7:      # ink spread or thinning
        k = rng.uniform(0.0, 0.12) * S
        if k > 0.3:
            ink = cv2.GaussianBlur(ink, (0, 0), k)
            ink = np.clip((ink - rng.uniform(0.15, 0.4)) * rng.uniform(2.5, 5), 0, 1)
    # a symbol that ageing has nearly wiped out is removed altogether, so that nothing faint
    # is left unlabelled. A clean strip keeps every symbol that still has ink.
    keep = []
    for s_, cls, pos in boxes_src:
        sel = ids == s_
        n = int(sel.sum())
        if n == 0:
            continue
        if age and float((ink[sel] > 0.5).mean()) < 0.5:
            ink[cv2.dilate(sel.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0] *= 0.0
            ids[sel] = 0
            continue
        keep.append((s_, cls, pos))
    boxes_src = keep
    if age:
        paper = rng.uniform(170, 245)
        tex = cv2.GaussianBlur(rng.normal(0, 1, (H // 8 + 1, W // 8 + 1)).astype(np.float32), (0, 0), 2)
        tex = cv2.resize(tex, (W, H)) * rng.uniform(2, 14)
        grain = rng.normal(0, rng.uniform(1, 7), (H, W)).astype(np.float32)
        img = paper + tex + grain
        if rng.random() < 0.5:      # show-through from the other side of the leaf
            other, _ = make_backside(rng, H, W, S)
            img -= other * rng.uniform(10, 60)
        inkness = rng.uniform(150, 230)
        img = img - ink * (img - (paper - inkness)).clip(0, None) * rng.uniform(0.85, 1.0)
        for _ in range(int(rng.integers(0, 25))):
            cy, cx = rng.integers(0, H), rng.integers(0, W)
            rr = rng.uniform(0.3, 1.5) * R
            cv2.circle(img, (int(cx), int(cy)), max(1, int(rr)), float(paper - inkness * rng.uniform(0.3, 1)), -1)
        ang = rng.normal(0, 0.35)
        M = cv2.getRotationMatrix2D((W / 2, H / 2), ang, 1.0)
        curve = rng.uniform(-0.25, 0.25) * S
        mapx = np.tile(np.arange(W, dtype=np.float32), (H, 1))
        mapy = np.tile(np.arange(H, dtype=np.float32)[:, None], (1, W)) + \
            (curve * np.sin(np.arange(W) / W * np.pi * rng.uniform(0.5, 1.5)))[None, :].astype(np.float32)
        img = cv2.warpAffine(img.astype(np.float32), M, (W, H), flags=cv2.INTER_LINEAR, borderValue=float(paper))
        img = cv2.remap(img, mapx, mapy, cv2.INTER_LINEAR, borderValue=float(paper))
        idw = cv2.warpAffine(ids.astype(np.float32), M, (W, H), flags=cv2.INTER_NEAREST)
        idw = cv2.remap(idw, mapx, mapy, cv2.INTER_NEAREST).astype(np.int32)
        if rng.random() < 0.4:
            img = cv2.GaussianBlur(img, (0, 0), rng.uniform(0.3, 1.0) * R)
    else:
        paper = 232.0
        img = np.clip(paper - ink * 200.0, 0, 255)
        idw = ids
    # ---- down to 10 px per space
    out = cv2.resize(img, (width, HEIGHT), interpolation=cv2.INTER_AREA)
    if age and rng.random() < 0.2:      # a low-resolution scan, enlarged again
        f = rng.uniform(0.45, 0.8)
        out = cv2.resize(cv2.resize(out, (int(width * f), int(HEIGHT * f)), interpolation=cv2.INTER_AREA),
                         (width, HEIGHT), interpolation=cv2.INTER_LINEAR)
    out = np.clip(out, 0, 255).astype(np.uint8)
    if age and rng.random() < 0.35:     # thresholded to black and white (as many online scans)
        if rng.random() < 0.5:
            _, out = cv2.threshold(out, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        else:
            t = np.percentile(out, rng.uniform(8, 25))
            out = np.where(out > t + rng.uniform(-10, 25), 255, 0).astype(np.uint8)
    if age and rng.random() < 0.4:
        ok, enc = cv2.imencode(".jpg", out, [cv2.IMWRITE_JPEG_QUALITY, int(rng.integers(35, 92))])
        out = cv2.imdecode(enc, cv2.IMREAD_GRAYSCALE)
    if age and rng.random() < 0.5:      # contrast and brightness
        a, b = rng.uniform(0.7, 1.2), rng.uniform(-25, 25)
        out = np.clip(out.astype(np.float32) * a + b, 0, 255).astype(np.uint8)
    # ---- boxes from the warped symbol pixels, and the agnostic tokens in reading order
    boxes = []
    labelled = []
    for s, cls, pos in boxes_src:
        ys, xs_ = np.where(idw == s)
        if len(xs_) < 3:
            continue
        x0, x1 = xs_.min() / R, (xs_.max() + 1) / R
        y0, y1 = ys.min() / R, (ys.max() + 1) / R
        full_w = x1 - x0
        cx0, cx1 = max(0.0, x0), min(float(width), x1)
        cy0, cy1 = max(0.0, y0), min(float(HEIGHT), y1)
        if cx1 - cx0 < 0.6 * full_w or cy1 - cy0 < 2 or cx1 - cx0 < 2:
            continue
        boxes.append((INDEX[cls], float(cx0), float(cy0), float(cx1 - cx0), float(cy1 - cy0)))
        tok = token_for(cls, pos)
        if tok:
            labelled.append((float(cx0), tok))
    labelled.sort()
    return out, boxes, [tok for _x, tok in labelled]


def make_backside(rng, H, W, S):
    """Faint mirrored music for show-through: lines and blobs, blurred."""
    m = np.zeros((H, W), np.float32)
    off = rng.uniform(-2, 2) * S
    for i in range(5):
        y = int(H / 2 + off + (i - 2) * S)
        if 0 <= y < H:
            m[y:y + max(1, int(S * 0.1)), :] = 1
    for _ in range(int(W / S * 0.6)):
        cx, cy = int(rng.uniform(0, W)), int(H / 2 + off + rng.uniform(-3, 3) * S)
        cv2.ellipse(m, (cx, cy), (int(S * 0.45), int(S * 0.5)), 45, 0, 360, 1, -1)
        cv2.line(m, (cx, cy), (cx, int(cy - 3 * S)), 1, max(1, int(S * 0.08)))
    return cv2.GaussianBlur(m, (0, 0), S * rng.uniform(0.15, 0.5)), None


def preview(n: int, path: str, width: int = 512, seed0: int = 0):
    rows = []
    for i in range(n):
        img, boxes = make_strip(seed0 + i, width)
        c = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
        for k, x, y, w, h in boxes:
            cv2.rectangle(c, (int(x), int(y)), (int(x + w), int(y + h)), (0, 0, 255), 1)
        rows.append(c)
        rows.append(np.full((4, width, 3), 128, np.uint8))
    cv2.imwrite(path, np.vstack(rows))


if __name__ == "__main__":
    preview(int(sys.argv[2]) if len(sys.argv) > 2 else 8, sys.argv[1] if len(sys.argv) > 1 else "synth.png")
