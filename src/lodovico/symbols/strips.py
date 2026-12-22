"""Cut one staff out of a page as a straight strip at a fixed scale, and map boxes back.

The strip follows the staff's middle line, so curved or tilted staves come out straight.
One staff space becomes ``SPACE`` pixels (10), and the strip covers ``ABOVE`` spaces above
the top line and ``BELOW`` spaces below the bottom line. That makes it 100 px high, with the
middle line at row 50. Columns run at a single scale (``k`` page pixels per strip pixel),
so a box in the strip maps back to the page through the middle line at the box's x.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

SPACE = 10
ABOVE = 3
BELOW = 3
HEIGHT = SPACE * (4 + ABOVE + BELOW)     # 100
MID = HEIGHT // 2                        # row of the middle line
MARGIN_SPACES = 1.5                      # extra width left and right of the staff


@dataclass
class Strip:
    image: np.ndarray        # uint8, HEIGHT x width, dark ink on light paper
    x_start: float           # page x of strip column 0
    k: float                 # page pixels per strip pixel
    mid_x: np.ndarray        # page x of the middle-line samples
    mid_y: np.ndarray        # page y of the middle line at those x

    def mid_at(self, x):
        return np.interp(x, self.mid_x, self.mid_y)

    def to_page(self, u, v):
        x = self.x_start + np.asarray(u, float) * self.k
        return x, self.mid_at(x) + (np.asarray(v, float) - MID) * self.k

    def box_to_page(self, box):
        """(x, y, w, h) in the strip -> (x, y, w, h) on the page (upright box)."""
        u, v, w, h = box
        xs, ys = self.to_page([u, u + w, u, u + w], [v, v, v + h, v + h])
        return float(xs.min()), float(ys.min()), float(xs.max() - xs.min()), float(ys.max() - ys.min())

    def page_to_strip_box(self, box):
        x, y, w, h = box
        u0, u1 = (x - self.x_start) / self.k, (x + w - self.x_start) / self.k
        cx = x + w / 2
        m = float(self.mid_at(cx))
        v0, v1 = (y - m) / self.k + MID, (y + h - m) / self.k + MID
        return u0, v0, u1 - u0, v1 - v0


def _line(staff, i):
    """Points of line i: a layout.Staff, or a dict with 'lines'."""
    pts = staff.lines[i] if hasattr(staff, "lines") else staff["lines"][i]
    a = np.asarray(pts, float)
    order = np.argsort(a[:, 0])
    return a[order, 0], a[order, 1]


def staff_geometry(staff):
    """x range, spacing and middle line of a staff (layout.Staff or its dict form)."""
    x0 = float(staff.x0 if hasattr(staff, "x0") else staff["x0"])
    x1 = float(staff.x1 if hasattr(staff, "x1") else staff["x1"])
    tx, ty = _line(staff, 0)
    bx, by = _line(staff, 4)
    mx, my = _line(staff, 2)
    xs = np.linspace(x0, x1, max(2, int((x1 - x0) // 8) + 2))
    space = float(np.median((np.interp(xs, bx, by) - np.interp(xs, tx, ty)) / 4.0))
    return x0, x1, space, mx, my


def extract(gray: np.ndarray, staff, *, margin_spaces: float = MARGIN_SPACES) -> Strip:
    """gray: page as uint8 (H x W). Returns the straightened strip of one staff."""
    import cv2
    H, W = gray.shape
    x0, x1, space, mx, my = staff_geometry(staff)
    if not space > 1:
        raise ValueError("staff spacing too small")
    k = space / SPACE
    xs0 = x0 - margin_spaces * space
    xs1 = x1 + margin_spaces * space
    width = max(8, int(np.ceil((xs1 - xs0) / k)))
    width = int(np.ceil(width / 8) * 8)          # the detector needs a multiple of 8
    # extend the middle line flat beyond its traced ends
    ext_x = np.concatenate(([xs0 - 1], mx, [xs0 + width * k + 1]))
    ext_y = np.concatenate(([my[0]], my, [my[-1]]))
    u = np.arange(width, dtype=np.float32)
    px = (xs0 + u * k).astype(np.float32)
    py_mid = np.interp(px, ext_x, ext_y).astype(np.float32)
    v = np.arange(HEIGHT, dtype=np.float32)
    map_x = np.repeat(px[None, :], HEIGHT, axis=0)
    map_y = (py_mid[None, :] + (v[:, None] - MID) * k).astype(np.float32)
    interp = cv2.INTER_AREA if k > 1.5 else cv2.INTER_LINEAR
    if k > 1.5:     # shrink first so the sampling does not alias
        f = 1.0 / k * 1.25
        small = cv2.resize(gray, (max(1, int(W * f)), max(1, int(H * f))), interpolation=cv2.INTER_AREA)
        img = cv2.remap(small, map_x * f, map_y * f, cv2.INTER_LINEAR, borderValue=255)
    else:
        img = cv2.remap(gray, map_x, map_y, interp if interp != cv2.INTER_AREA else cv2.INTER_LINEAR,
                        borderValue=255)
    return Strip(image=img, x_start=float(xs0), k=float(k), mid_x=ext_x, mid_y=ext_y)
