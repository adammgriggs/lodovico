"""Period shapes for mensuration signs and accidentals, drawn by our own code.

Bravura has one drawing of each sign. Sixteenth-century type does not: a cut C may
be a thin semicircle with a vertical stroke, a flat may have a round or a square
bowl, and a sharp may be an hourglass lattice, a plain X, or the modern hash.
These masks are the extra shapes the synthetic staves use. Nothing here is copied
from another optical-music program.
"""
from __future__ import annotations

import cv2
import numpy as np

MENSUR = (
    "mensur.C", "mensur.C.slash", "mensur.C.dot", "mensur.C.reversed", "mensur.C.reversed.slash",
    "mensur.O", "mensur.O.slash", "mensur.O.dot",
)
PROPORT = ("proport.3", "proport.3_2", "proport.2")
ACCID = ("accid.flat", "accid.sharp", "accid.natural")


def period_mask(cls: str, S: float, rng, historical: bool = False) -> np.ndarray | None:
    """A float mask (0..1) of a period shape, or None to use the music font instead."""
    if cls in MENSUR:
        return _mensur(cls, S, rng)
    if cls in PROPORT:
        return _figure({"proport.3": "3", "proport.3_2": "3/2", "proport.2": "2"}[cls], S, rng)
    if cls == "accid.sharp":
        return _sharp(S, rng, historical=historical)
    if cls == "accid.flat":
        return _flat(S, rng)
    if cls == "accid.natural":
        return _natural(S, rng, historical=historical)
    return None


def _canvas(S, w_spaces, h_spaces):
    h = max(8, int(round(S * h_spaces)))
    w = max(6, int(round(S * w_spaces)))
    return np.zeros((h, w), np.float32)


def _ink(m, t):
    return max(1, int(round(t)))


def _mensur(cls: str, S: float, rng) -> np.ndarray:
    tall = float(rng.uniform(2.15, 3.15))
    wide = tall * float(rng.uniform(0.72, 1.05))
    m = _canvas(S, wide + 0.4, tall + 0.55)
    H, W = m.shape
    t = _ink(m, S * float(rng.uniform(0.07, 0.16)))
    circle = cls.startswith("mensur.O")
    cx, cy = W // 2, H // 2
    ax = max(3, int(S * wide * 0.42))
    ay = max(3, int(S * tall * 0.42))
    if circle:
        cv2.ellipse(m, (cx, cy), (ax, ay), 0, 0, 360, 1, t)
    else:
        # a C opens to the right; a reversed C is this shape turned over afterwards
        cv2.ellipse(m, (cx, cy), (ax, ay), 0, 50, 310, 1, t)
    if cls.endswith(".slash") or cls.endswith(".reversed.slash") or ".slash" in cls:
        tilt = int(rng.integers(-8, 9))
        x = cx + int(rng.integers(-max(1, ax // 6), max(2, ax // 6 + 1)))
        # Some type cuts the sign with a stroke only a little longer than the letter.
        # Some, especially cut C, run the stroke through the whole staff.
        extra = float(rng.uniform(0.05, 0.45))
        if rng.random() < 0.55:
            extra = float(rng.uniform(0.8, 1.6))
        y0 = int(cy - ay - S * extra)
        y1 = int(cy + ay + S * extra)
        # the canvas has to hold a staff-high stroke
        if y0 < 0 or y1 >= H:
            pad_top = max(0, -y0)
            pad_bot = max(0, y1 - (H - 1))
            m = np.pad(m, ((pad_top, pad_bot), (0, 0)))
            cy += pad_top
            y0 += pad_top
            y1 += pad_top
            H = m.shape[0]
        cv2.line(m, (x, max(0, y0)), (x + tilt, min(H - 1, y1)), 1, max(1, t - 1))
    if cls.endswith(".dot"):
        r = max(1, int(S * float(rng.uniform(0.10, 0.18))))
        cv2.circle(m, (cx, cy), r, 1, -1)
    if "reversed" in cls:
        m = m[:, ::-1]
    if rng.random() < 0.35:  # a second impression, a hair to one side
        m = np.maximum(m, np.roll(m, 1, axis=1))
    return np.clip(m, 0, 1)


def _figure(text: str, S: float, rng) -> np.ndarray:
    wide = 1.15 if len(text) == 1 else 1.7
    m = _canvas(S, wide, 1.7)
    H, W = m.shape
    t = _ink(m, S * float(rng.uniform(0.07, 0.13)))
    if text == "3":
        _three(m, t, rng)
    elif text == "2":
        _two(m, t)
    else:
        _three(m, t, rng)
        # a short bar, then a 2 in the right half
        mid = H // 2
        cv2.line(m, (int(W * 0.08), mid), (int(W * 0.42), mid), 1, t)
        sub = np.zeros_like(m)
        _two(sub, t)
        sub = sub[:, : W // 2]
        x = int(W * 0.48)
        m[:, x:x + sub.shape[1]] = np.maximum(m[:, x:x + sub.shape[1]], sub[:, : m.shape[1] - x])
    return np.clip(m, 0, 1)


def _three(m, t, rng):
    H, W = m.shape
    a = (int(W * 0.62), int(H * 0.28))
    b = (int(W * 0.62), int(H * 0.72))
    cv2.ellipse(m, a, (max(2, W // 3), max(2, H // 5)), 0, 300, 120, 1, t)
    cv2.ellipse(m, b, (max(2, W // 3), max(2, H // 5)), 0, 250, 100, 1, t)


def _two(m, t):
    H, W = m.shape
    cv2.ellipse(m, (int(W * 0.5), int(H * 0.32)), (max(2, W // 3), max(2, H // 5)), 0, 200, 40, 1, t)
    cv2.line(m, (int(W * 0.7), int(H * 0.48)), (int(W * 0.22), int(H * 0.82)), 1, t)
    cv2.line(m, (int(W * 0.18), int(H * 0.84)), (int(W * 0.82), int(H * 0.84)), 1, t)


def _sharp(S: float, rng, historical: bool = False) -> np.ndarray:
    style = int(rng.integers(0, 2 if historical else 3))  # 0 hourglass lattice, 1 early cross, 2 modern hash
    m = _canvas(S, 1.35, 2.15)
    H, W = m.shape
    t = _ink(m, S * float(rng.uniform(0.06, 0.12)))
    if style == 1:
        cx, cy = W // 2, H // 2
        arm = int(min(W, H) * float(rng.uniform(0.38, 0.48)))
        angles = (0, 60, 120) if rng.random() < 0.5 else (45, 135)
        for ang in angles:
            rad = np.deg2rad(ang)
            dx, dy = int(np.cos(rad) * arm), int(np.sin(rad) * arm)
            cv2.line(m, (cx - dx, cy - dy), (cx + dx, cy + dy), 1, t)
        return np.clip(m, 0, 1)
    x0, x1 = int(W * 0.32), int(W * 0.68)
    if style == 0:
        y0, y1 = int(H * 0.12), int(H * 0.88)
        cv2.line(m, (x0, y0), (x0, y1), 1, t)
        cv2.line(m, (x1, y0), (x1, y1), 1, t)
        cv2.line(m, (int(W * 0.12), int(H * 0.30)), (int(W * 0.88), int(H * 0.70)), 1, t)
        cv2.line(m, (int(W * 0.12), int(H * 0.70)), (int(W * 0.88), int(H * 0.30)), 1, t)
    else:
        cv2.line(m, (x0, int(H * 0.08)), (x0, int(H * 0.92)), 1, t)
        cv2.line(m, (x1, int(H * 0.08)), (x1, int(H * 0.92)), 1, t)
        cv2.line(m, (int(W * 0.12), int(H * 0.38)), (int(W * 0.88), int(H * 0.30)), 1, max(1, t))
        cv2.line(m, (int(W * 0.12), int(H * 0.68)), (int(W * 0.88), int(H * 0.60)), 1, max(1, t))
    return np.clip(m, 0, 1)


def _flat(S: float, rng) -> np.ndarray:
    square = rng.random() < 0.45
    m = _canvas(S, 1.05, 2.35)
    H, W = m.shape
    t = _ink(m, S * float(rng.uniform(0.06, 0.12)))
    x = int(W * 0.34)
    cv2.line(m, (x, int(H * 0.06)), (x, int(H * 0.92)), 1, t)
    if square:
        y0, y1 = int(H * 0.48), int(H * 0.86)
        cv2.rectangle(m, (x, y0), (int(W * 0.82), y1), 1, t)
    else:
        cv2.ellipse(m, (x, int(H * 0.68)), (max(2, int(W * 0.38)), max(2, int(H * 0.20))),
                    0, 300, 80, 1, t)
    return np.clip(m, 0, 1)


def _natural(S: float, rng, historical: bool = False) -> np.ndarray:
    m = _canvas(S, 1.15, 2.2)
    H, W = m.shape
    t = _ink(m, S * float(rng.uniform(0.06, 0.11)))
    x0, x1 = int(W * 0.30), int(W * 0.70)
    cv2.line(m, (x0, int(H * 0.22)), (x0, int(H * 0.92)), 1, t)
    cv2.line(m, (x1, int(H * 0.08)), (x1, int(H * 0.78)), 1, t)
    cv2.line(m, (x0, int(H * 0.38)), (x1, int(H * 0.28)), 1, t)
    cv2.line(m, (x0, int(H * 0.74)), (x1, int(H * 0.64)), 1, t)
    if historical:
        # Sixteenth-century natural signs were square printed forms. Draw a
        # square middle with level crossbars and extend the two uprights well
        # beyond it: the left one upward and the right one downward. The uprights
        # are parallel and thick, unlike the slanted, compressed modern sign.
        m = _canvas(S, 1.35, 3.4)
        H, W = m.shape
        t = max(1, int(round(S * float(rng.uniform(0.10, 0.16)))))
        left = int(round(W * 0.22))
        right = left + max(3, int(round(S * float(rng.uniform(0.80, 0.95)))))
        right = min(right, W - t - 1)
        side = right - left
        top = int(round((H - side) / 2))
        bottom = top + side
        upper = max(t, top - int(round(S * float(rng.uniform(0.85, 1.15)))))
        lower = min(H - t - 1, bottom + int(round(S * float(rng.uniform(0.85, 1.15)))))
        cv2.line(m, (left, upper), (left, bottom), 1, t)
        cv2.line(m, (right, top), (right, lower), 1, t)
        cv2.line(m, (left, top), (right, top), 1, t)
        cv2.line(m, (left, bottom), (right, bottom), 1, t)
        # Small printer's ends on the two long uprights.
        cv2.line(m, (left, upper), (min(W - 1, left + t), upper), 1, t)
        cv2.line(m, (max(0, right - t), lower), (right, lower), 1, t)
    return np.clip(m, 0, 1)
