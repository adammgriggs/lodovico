"""Staff and layout detection for early printed music (classical image processing).

Written from scratch for Lodovico. Steps:

1. Find the paper (ignore dark scan borders, covers, the neighbouring page).
2. Normalise the background and binarise (ink = 1).
3. Estimate staff-line thickness and staff spacing from vertical run lengths.
4. Estimate the skew from projection profiles of long horizontal strokes.
5. In vertical strips, find staff-line candidates and fit five-line groups
   (one missing or faint line is filled in); link strips into staves so a
   staff may curve gently (e.g. towards the gutter).
6. Find each staff's left and right ends, group staves into systems.
7. Suggest regions: music (staves), lyrics and text lines, initials,
   ornaments/woodcuts, page furniture (running heads, folio numbers,
   signatures, catchwords), custos areas and rotated voice labels.

All coordinates returned are in the page image's own pixels. Every step is
bounded in time and memory: large pages are analysed at a reduced size, and
the whole analysis runs in a helper process with a time limit.
"""

from __future__ import annotations

import logging
import math
import time
from dataclasses import asdict, dataclass, field

import numpy as np

VERSION = "layout-2"
WORK_SIDE = 2600          # longest side analysed (pixels); larger pages are scaled down
MIN_SIDE = 48             # smaller pages are not analysed
MAX_REGIONS = 300
_log = logging.getLogger("lodovico.layout")


@dataclass
class Staff:
    lines: list[list[tuple[float, float]]]     # 5 polylines (top to bottom), points (x, y)
    x0: float
    x1: float
    spacing: float
    thickness: float
    confidence: float
    filled_lines: int = 0                       # lines interpolated where they were too faint

    def __post_init__(self):
        # Height lookups used to rebuild these lists on every call. Keep the
        # x and y of each line ready, so a later lookup only interpolates.
        self._xs = [np.asarray([p[0] for p in ln], float) for ln in self.lines]
        self._ys = [np.asarray([p[1] for p in ln], float) for ln in self.lines]

    def bbox(self) -> tuple[float, float, float, float]:
        ys = [p[1] for ln in self.lines for p in ln]
        return self.x0, min(ys), self.x1, max(ys)

    def y_at(self, line: int, x: float) -> float:
        return float(np.interp(x, self._xs[line], self._ys[line]))


@dataclass
class LayoutResult:
    version: str
    width: int
    height: int
    scale: float                      # analysis pixels per page pixel
    skew_deg: float
    line_thickness: float | None
    staff_space: float | None         # distance between neighbouring staff lines (centre to centre)
    page_box: tuple[int, int, int, int]
    staves: list[Staff] = field(default_factory=list)
    systems: list[list[int]] = field(default_factory=list)
    regions: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    timings: dict = field(default_factory=dict)
    # 0 when the page looks upright, 180 when it looks upside down, None when unsure;
    # the page is never turned automatically (see _orientation)
    orientation: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        d = asdict(self)
        return d


# ---------------------------------------------------------------- helpers

def _gray(img) -> np.ndarray:
    """Turn a page into a 2-D float32 grey picture.

    Ordinary scans are converted straight to float32. Only values too large
    for float32 take the slower float64 path, so colour and odd number types
    still work and a 16-megapixel page does not need a 128 MB copy.
    """
    a = np.asarray(img)
    if a.dtype == bool:
        a = a.astype(np.uint8) * 255
    if a.dtype.kind not in "biuf":
        return np.zeros((0, 0), np.float32)
    # float64 only when a value would not fit in float32 (the old overflow path).
    wide = a.dtype == np.float64 and a.size and (
        np.nanmax(a) > 3e38 or np.nanmin(a) < -3e38)
    a = a.astype(np.float64 if wide else np.float32)
    if a.ndim == 3:
        if a.shape[2] >= 3:
            weights = np.array([0.299, 0.587, 0.114], dtype=a.dtype)
            a = a[..., :3] @ weights
        elif a.shape[2] >= 1:
            a = a[..., 0]
        else:
            return np.zeros((0, 0), np.float32)
    if a.ndim != 2:
        return np.zeros((0, 0), np.float32)
    if not np.isfinite(a).all():
        fin = np.isfinite(a)
        fill = float(a[fin].max()) if fin.any() else 255.0
        a = np.where(fin, a, fill)
    lo, hi = (float(a.min()), float(a.max())) if a.size else (0.0, 0.0)
    if hi > 3e38 or lo < -3e38:          # values beyond float32: rescale to 0..255 first
        if a.dtype != np.float64:
            a = a.astype(np.float64)
        half = a * 0.5 - lo * 0.5        # halved, so that hi - lo cannot overflow
        a = half * (255.0 / max(hi * 0.5 - lo * 0.5, 1e-300))
    return a.astype(np.float32)


def _normalise(g: np.ndarray) -> np.ndarray:
    """Stretch the grey levels to 0..255 (faded or oddly scaled scans) and calm heavy noise."""
    import cv2
    if g.size and float(g.max()) <= 1.0 and float(g.min()) >= 0.0:
        g = g * 255.0           # a 0..1 float image
    lo, hi = np.percentile(g, 0.5), np.percentile(g, 99.5)
    if hi - lo < 4:
        return np.clip(g, 0, 255).astype(np.uint8) if hi <= 255 else np.full(g.shape, 255, np.uint8)
    out = np.clip((g - lo) * (255.0 / (hi - lo)), 0, 255).astype(np.uint8)
    noise = float(np.median(np.abs(out.astype(np.int16) - cv2.medianBlur(out, 3).astype(np.int16))))
    if noise > 25:
        out = cv2.medianBlur(out, 5)
    elif noise > 10:
        out = cv2.medianBlur(out, 3)
    return out


def _paper_box(g: np.ndarray) -> tuple[int, int, int, int]:
    """Bounding box of the page's paper: the largest bright area (scan borders and covers are dark)."""
    import cv2
    h, w = g.shape
    small_scale = 400 / max(h, w)
    sm = cv2.resize(g, (max(8, int(w * small_scale)), max(8, int(h * small_scale))), interpolation=cv2.INTER_AREA)
    hi = np.percentile(sm, 90)
    lo = np.percentile(sm, 5)
    if hi - lo < 25:            # flat image: all paper
        return 0, 0, w, h
    thr = lo + 0.55 * (hi - lo)
    mask = (sm > thr).astype(np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    n, lab, stats, _ = cv2.connectedComponentsWithStats(mask, 4)
    if n <= 1:
        return 0, 0, w, h
    i = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    x, y, bw, bh, area = stats[i]
    if area < 0.2 * sm.size:
        return 0, 0, w, h
    # the paper's own box, trimmed of the rows/columns that are mostly not paper
    comp = lab == i
    cols = comp.mean(axis=0)
    rows = comp.mean(axis=1)
    xs = np.where(cols > 0.5 * cols.max())[0]
    ys = np.where(rows > 0.5 * rows.max())[0]
    x0, x1 = xs.min(), xs.max() + 1
    y0, y1 = ys.min(), ys.max() + 1
    f = 1 / small_scale
    return int(x0 * f), int(y0 * f), min(w, int(math.ceil(x1 * f))), min(h, int(math.ceil(y1 * f)))


def _binarise(g: np.ndarray) -> np.ndarray:
    """Ink = 1. Background is flattened first so yellowed paper and uneven light don't matter."""
    import cv2
    h, w = g.shape
    k = max(15, (min(h, w) // 25) | 1)
    bg = cv2.morphologyEx(g, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (k, k)))
    bg = cv2.GaussianBlur(bg, (0, 0), k / 4)
    norm = np.clip(g / np.maximum(bg, 1.0) * 255.0, 0, 255).astype(np.uint8)
    t, _ = cv2.threshold(norm, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    # Otsu on a mostly-white page can set the threshold too close to white: cap it.
    t = min(t, 200)
    ink = (norm <= t).astype(np.uint8)   # <=: Otsu puts the threshold on the dark level of a two-level image
    if ink.mean() > 0.5:        # inverted or almost black page
        ink = np.zeros_like(ink)
    return ink


def _run_stats(ink: np.ndarray) -> tuple[float | None, float | None]:
    """Most common vertical black run (line thickness) and black+white pair (staff period)."""
    h, w = ink.shape
    step = max(1, w // 400)
    cols = ink[:, ::step]
    black_hist = np.zeros(h + 2, np.int64)
    pair_hist = np.zeros(2 * h + 2, np.int64)
    for c in cols.T:
        d = np.diff(np.concatenate(([0], c.astype(np.int8), [0])))
        starts = np.where(d == 1)[0]
        ends = np.where(d == -1)[0]
        if len(starts) < 2:
            continue
        b = ends - starts
        np.add.at(black_hist, np.minimum(b, h), 1)
        # period: start of one black run to start of the next
        per = starts[1:] - starts[:-1]
        np.add.at(pair_hist, np.minimum(per, 2 * h), 1)
    if black_hist.sum() < 50:
        return None, None
    black_hist[0] = 0
    T = int(np.argmax(black_hist[: max(3, h // 20)]))
    pair_hist[: max(3, 2 * T + 1)] = 0
    lim = max(6, h // 6)
    seg = pair_hist[:lim].astype(np.float64)
    if seg.sum() < 50:
        return float(T), None
    seg = np.convolve(seg, [0.25, 0.5, 0.25], mode="same")
    P = int(np.argmax(seg))
    if seg[P] < 20:
        return float(T), None
    return float(max(1, T)), float(P)


def _line_mask(ink: np.ndarray, S: float, T: float | None = None) -> np.ndarray:
    """Long horizontal strokes. Short gaps (broken or faded lines, worn type) are bridged first.

    One-pixel lines on a slightly tilted page are staircases: each step can be shorter than
    the opening, so no row holds a long run (from two pixels up, each row is covered by two
    steps, which is long enough). For those the strokes are thickened by a pixel up and down
    to find the long bands, and only the original ink in those bands is kept (so the
    measured thickness does not change)."""
    import cv2
    c = int(max(3, 0.6 * S))
    L = int(max(8, 2.5 * S))
    bridged = cv2.morphologyEx(ink, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (c, 1)))
    opened = cv2.morphologyEx(bridged, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (L, 1)))
    if T is None or T >= 1.5:
        return opened
    thick = cv2.dilate(bridged, cv2.getStructuringElement(cv2.MORPH_RECT, (1, 3)))
    band = cv2.morphologyEx(thick, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (L, 1)))
    return np.maximum(opened, band & bridged)


def _skew(lines_mask: np.ndarray, max_deg: float = 6.0, steps=None) -> float:
    """Angle (degrees, positive = clockwise) that makes horizontal strokes horizontal."""
    import cv2
    h, w = lines_mask.shape
    s = min(1.0, 1000 / max(h, w))
    m = cv2.resize(lines_mask * 255, (max(4, int(w * s)), max(4, int(h * s))), interpolation=cv2.INTER_AREA)
    m = m.astype(np.float32)
    if m.sum() == 0:
        return 0.0
    c = (m.shape[1] / 2, m.shape[0] / 2)

    def score(a):
        R = cv2.getRotationMatrix2D(c, a, 1.0)
        r = cv2.warpAffine(m, R, (m.shape[1], m.shape[0]), flags=cv2.INTER_LINEAR)
        prof = r.sum(axis=1)
        return float((prof ** 2).sum())
    best, best_s = 0.0, score(0.0)
    for step, span in (steps or ((0.5, max_deg), (0.1, 0.5), (0.02, 0.1))):
        centre = best
        for a in np.arange(centre - span, centre + span + 1e-9, step):
            sc = score(float(a))
            if sc > best_s:
                best, best_s = float(a), sc
    return -best   # rotating the image by -angle undoes a skew of +angle


def _peaks(profile: np.ndarray, min_dist: int, min_height: float) -> np.ndarray:
    from scipy.signal import find_peaks
    idx, _ = find_peaks(profile, height=min_height, distance=max(1, min_dist))
    return idx


def _line_width(prof: np.ndarray, y: float, S: float) -> tuple[float, float]:
    """Height and width-at-half-height of the profile peak at y."""
    n = len(prof)
    yi = int(round(y))
    if not 0 <= yi < n:
        return 0.0, 1e9
    top = float(prof[max(0, yi - 1):yi + 2].max())
    half = 0.5 * top
    a = yi
    while a > 0 and prof[a - 1] > half and yi - a < S:
        a -= 1
    b = yi
    while b < n - 1 and prof[b + 1] > half and b - yi < S:
        b += 1
    return top, float(b - a + 1)


def _five_line_groups(peaks: np.ndarray, prof: np.ndarray, S: float, T: float) -> list[tuple[list[float], int, float]]:
    """Find groups of five equally spaced, thin peaks (one may be missing and is filled in).

    Every start peak is tried; the best-scoring groups that do not overlap are kept.
    Returns (five y positions, number filled, regularity 0..1).
    """
    P = [int(p) for p in peaks]
    n = len(P)
    if n < 4:
        return []
    tol = 0.25 * S
    max_w = max(2.6 * T, 0.35 * S) + 1
    info = {p: _line_width(prof, p, S) for p in P}
    cands = []
    for i in range(n):
        if info[P[i]][1] > max_w:
            continue
        for allow_fill in (False, True):
            ys: list = [float(P[i])]
            used = [P[i]]
            filled = 0
            expect = P[i] + S
            ok = True
            while len(ys) < 5:
                last = max(u for u in ys if u is not None)
                near = [p for p in P if abs(p - expect) <= tol and p > last]
                near = [p for p in near if info[p][1] <= max_w]
                if near:
                    q = min(near, key=lambda p: abs(p - expect))
                    ys.append(float(q))
                    used.append(q)
                    expect = q + S
                elif allow_fill and filled == 0 and 0 < len(ys) < 4:
                    ys.append(None)
                    filled = 1
                    expect = expect + S
                else:
                    ok = False
                    break
            if not ok or ys[-1] is None:
                continue
            for t in range(5):
                if ys[t] is None:
                    ys[t] = (ys[t - 1] + ys[t + 1]) / 2
            gaps = np.diff(ys)
            reg = float(max(0.0, 1.0 - np.std(gaps) / max(1.0, float(np.mean(gaps))) * 3))
            strengths = np.array([info[u][0] for u in used])
            even = float(strengths.min() / max(1e-6, strengths.max()))
            score = (0.5 + 0.5 * reg) * (0.5 + 0.5 * even) * float(strengths.mean()) * (0.75 if filled else 1.0)
            cands.append((score, ys, filled, reg))
            if not filled:
                break
    cands.sort(key=lambda c: -c[0])
    out = []
    for score, ys, filled, reg in cands:
        if any(not (ys[4] < o[0][0] - 0.5 * S or ys[0] > o[0][4] + 0.5 * S) for o in out):
            continue
        out.append((ys, filled, reg))
    return out


# ------------------------------------------------------------- main entry

def analyse(img, *, deadline_s: float = 60.0) -> LayoutResult:
    """Analyse a page image (PIL image or array). Never raises for odd content; returns warnings instead."""
    import cv2
    t_start = time.monotonic()
    timings: dict = {}

    def lap(name):
        timings[name] = round(time.monotonic() - t_start, 3)
        if time.monotonic() - t_start > deadline_s:
            raise TimeoutError(name)

    g0 = _gray(img)
    H, W = g0.shape
    res = LayoutResult(VERSION, W, H, 1.0, 0.0, None, None, (0, 0, W, H))
    if min(H, W) < MIN_SIDE:
        res.warnings.append("The page image is too small to analyse.")
        return res
    scale = min(1.0, WORK_SIDE / max(H, W))
    g = cv2.resize(g0, (max(1, int(W * scale)), max(1, int(H * scale))), interpolation=cv2.INTER_AREA) \
        if scale < 1 else g0
    res.scale = scale
    g = _normalise(g).astype(np.float32)
    px0, py0, px1, py1 = _paper_box(g)
    res.page_box = (int(px0 / scale), int(py0 / scale), int(px1 / scale), int(py1 / scale))
    lap("paper")
    ink_full = _binarise(g)
    ink = np.zeros_like(ink_full)
    ink[py0:py1, px0:px1] = ink_full[py0:py1, px0:px1]
    lap("binarise")
    if ink.sum() < 50 and float(g[py0:py1, px0:px1].mean()) < 110:
        # light ink on a dark ground (a negative or an inverted scan): analyse it inverted
        g = 255 - g
        ink_full = _binarise(g)
        ink = np.zeros_like(ink_full)
        ink[py0:py1, px0:px1] = ink_full[py0:py1, px0:px1]
        if ink.sum() >= 50:
            res.warnings.append("The page looks like a negative (light ink on dark); it was analysed inverted.")
    if ink.sum() < 50:
        res.warnings.append("The page looks blank.")
        res.timings = timings
        return res
    T, S = _run_stats(ink[py0:py1, px0:px1])
    lap("runs")
    if S is None or T is None or S < 3:
        res.warnings.append("No staff lines were found (no regular line spacing).")
        res.timings = timings
        return res
    # Long horizontal strokes: staff lines (and some text baselines / borders).
    h, w = ink.shape
    centre = (w / 2, h / 2)
    # A strongly tilted page breaks the horizontal line filter: straighten it roughly first.
    coarse = _skew(ink, max_deg=15.0, steps=((1.0, 15.0), (0.25, 1.0)))
    if abs(coarse) > 1.0:
        R0 = cv2.getRotationMatrix2D(centre, -coarse, 1.0)
        ink_pre = cv2.warpAffine(ink, R0, (w, h), flags=cv2.INTER_NEAREST)
        if abs(coarse) > 4.5:
            res.warnings.append(f"The page is tilted by about {abs(coarse):.0f} degrees; "
                                "it was straightened for analysis.")
    else:
        coarse, ink_pre = 0.0, ink
    horiz = _line_mask(ink_pre, S, T)
    skew = coarse + _skew(horiz)
    res.skew_deg = round(skew, 3)
    lap("skew")
    if abs(skew) > 0.05:
        R = cv2.getRotationMatrix2D(centre, -skew, 1.0)
        ink_r = cv2.warpAffine(ink, R, (w, h), flags=cv2.INTER_NEAREST)
        horiz_r = _line_mask(ink_r, S, T) if coarse else cv2.warpAffine(horiz, R, (w, h), flags=cv2.INTER_NEAREST)
        Rinv = cv2.getRotationMatrix2D(centre, skew, 1.0)
    else:
        ink_r, horiz_r, Rinv = ink, horiz, None
    # Refine the spacing using the line mask only (text no longer interferes).
    T2, S2 = _run_stats(horiz_r[py0:py1, px0:px1])
    if S2 and 0.6 * S < S2 < 1.5 * S:
        S = S2
    if T2:
        T = max(1.0, T2)
    S_period = S                       # line-to-line period, centre to centre
    lap("lines")

    staves = _find_staves(horiz_r, ink_r, S_period, T, (px0, py0, px1, py1))
    lap("staves")
    if not staves:
        # Maybe the page is turned 90 degrees.
        Tt, St = _run_stats(ink[py0:py1, px0:px1].T)
        if St and St >= 3:
            hz = _line_mask(ink.T.copy(), St, Tt)
            alt = _find_staves(hz, ink.T.copy(), St, Tt or 1.0, (py0, px0, py1, px1))
            if len(alt) >= 2:
                res.warnings.append("The page seems to be turned by 90 degrees; turn it upright to analyse it.")
        if not res.warnings:
            res.warnings.append("No staves were found on this page.")
    res.line_thickness = round(T / scale, 2)
    res.staff_space = round(S_period / scale, 2)

    # back to page coordinates (undo rotation and scaling)
    def to_page(x, y):
        if Rinv is not None:
            x, y = Rinv[0, 0] * x + Rinv[0, 1] * y + Rinv[0, 2], Rinv[1, 0] * x + Rinv[1, 1] * y + Rinv[1, 2]
        return round(x / scale, 1), round(y / scale, 1)

    out_staves = []
    for st in staves:
        lines = [[to_page(x, y) for x, y in ln] for ln in st["lines"]]
        x0p, _ = to_page(st["x0"], st["lines"][2][0][1])
        x1p, _ = to_page(st["x1"], st["lines"][2][-1][1])
        out_staves.append(Staff(lines=lines, x0=x0p, x1=x1p, spacing=round(S_period / scale, 2),
                                thickness=round(T / scale, 2), confidence=round(st["confidence"], 3),
                                filled_lines=st["filled"]))
    res.staves = out_staves
    res.systems = _systems(staves, ink_r, S_period)
    lap("systems")
    try:
        res.regions = _suggest_regions(ink_r, staves, S_period, T, (px0, py0, px1, py1), to_page, scale, W, H)
    except TimeoutError:
        raise
    except Exception as e:  # noqa: BLE001 - suggestions are optional; staves are still useful
        _log.warning("region suggestions failed: %r", e, exc_info=True)
        res.warnings.append("Regions could not be suggested for this page; the staves are still usable.")
    try:
        _split_joined_labels(g, res.regions, scale, S_period)
        _label_directions(g, res.regions, scale, S_period)
    except Exception as e:  # noqa: BLE001 - only a hint
        _log.warning("label direction check failed: %r", e)
    try:
        res.orientation = _orientation(staves, ink_r, horiz_r, S_period, T, g, res.regions, scale)
    except Exception as e:  # noqa: BLE001 - only a hint
        _log.warning("orientation check failed: %r", e)
        res.orientation = {"suggest": None}
    if res.orientation.get("suggest") == 180:
        res.warnings.append("This page may be upside down. If so, turn it by 180 degrees and find the staves "
                            "again (Lodovico does not turn pages by itself).")
    if len(res.regions) > MAX_REGIONS:
        res.regions.sort(key=lambda r: -r["confidence"])
        del res.regions[MAX_REGIONS:]
        res.warnings.append(f"Only the {MAX_REGIONS} most likely regions are suggested (the page is very busy or noisy).")
    lap("regions")
    res.timings = timings
    return res


def _find_staves(horiz: np.ndarray, ink: np.ndarray, S: float, T: float, box) -> list[dict]:
    px0, py0, px1, py1 = box
    h, w = horiz.shape
    strip_w = int(max(4 * S, min(12 * S, (px1 - px0) / 8)))
    strips = list(range(px0, max(px0 + 1, px1 - strip_w // 2), max(1, strip_w // 2)))
    found = []   # per strip: list of (centre_x, ys, filled, reg)
    for sx in strips:
        ex = min(px1, sx + strip_w)
        if ex - sx < 4:
            continue
        prof = horiz[py0:py1, sx:ex].sum(axis=1).astype(np.float32)
        if prof.max() <= 0:
            continue
        prof = np.convolve(prof, np.ones(max(1, int(round(T)))) / max(1, int(round(T))), mode="same")
        # lines are long: a line peak covers a good share of the strip width
        pk = _peaks(prof, int(max(2, 0.55 * S)), min_height=0.25 * (ex - sx))
        if len(pk) < 4:
            continue
        groups = _five_line_groups(pk, prof, S, T)
        cx = (sx + ex) / 2
        for ys, filled, reg in groups:
            if not _thin_lines(prof, ys, S, T):
                continue
            found.append((cx, [y + py0 for y in ys], filled, reg, ex - sx))
    if not found:
        return []
    # Link strip groups into staves: same staff if the centre line is within ~S of the track.
    tracks: list[dict] = []

    def predict(tr, x):
        pts = tr["pts"][-4:]
        if len(pts) < 2:
            return pts[-1][1][2]
        xs_ = np.array([p[0] for p in pts])
        ys_ = np.array([p[1][2] for p in pts])
        a, b = np.polyfit(xs_, ys_, 1)
        a = float(np.clip(a, -0.05, 0.05))      # a staff never climbs more than ~3 degrees
        return a * x + (ys_.mean() - a * xs_.mean())
    for cx, ys, filled, reg, sw in sorted(found, key=lambda f: f[0]):
        best = None
        for tr in tracks:
            lx = tr["pts"][-1][0]
            if cx - lx > 6 * strip_w:
                continue
            d = abs(predict(tr, cx) - ys[2])
            if d < 0.6 * S and (best is None or d < best[0]):
                best = (d, tr)
        if best and best[1]["pts"][-1][0] != cx:
            best[1]["pts"].append((cx, ys, filled, reg))
        else:
            tracks.append({"pts": [(cx, ys, filled, reg)]})
    staves = []
    span = px1 - px0
    # Convert the page masks once. Tracing each staff used to copy them again.
    horiz_f = horiz.astype(np.float32)
    ink_f = ink.astype(np.float32)
    for tr in tracks:
        pts = tr["pts"]
        if len(pts) < 3:
            continue
        xs = np.array([p[0] for p in pts])
        if xs.max() - xs.min() < max(10 * S, 0.12 * span):
            continue
        Y = np.array([p[1] for p in pts])           # n x 5
        # robust smoothing: fit each line with a low-order polynomial in x (allows gentle curvature)
        # robust fit: straight line first, drop outlying strips, then allow gentle curvature
        mid = Y.mean(axis=1)
        keep = np.ones(len(xs), bool)
        for _ in range(3):
            c1 = np.polyfit(xs[keep], mid[keep], 1)
            res1 = np.abs(np.polyval(c1, xs) - mid)
            new = res1 < max(1.0, 0.3 * S)
            if new.sum() < 3 or (new == keep).all():
                break
            keep = new
        if keep.sum() < 3:
            continue
        xs, Y = xs[keep], Y[keep]
        pts = [p for p, k in zip(pts, keep) if k]
        deg = 2 if len(xs) >= 8 and xs.max() - xs.min() > 30 * S else 1
        lines = []
        for li in range(5):
            coef = np.polyfit(xs, Y[:, li], deg)
            if deg == 2:
                lin = np.polyfit(xs, Y[:, li], 1)
                # keep the curve only if it bends less than a staff space over the staff
                bend = np.max(np.abs(np.polyval(coef, xs) - np.polyval(lin, xs)))
                if bend > 0.8 * S:
                    coef = np.concatenate(([0.0], lin))
            else:
                coef = np.concatenate(([0.0], coef))
            lines.append(coef)
        thick = _band_thickness(horiz, lines, xs.min(), xs.max())
        if thick > max(2.4 * T, 0.32 * S) + 1:
            continue      # thick bands: lines of text with staff-like spacing, not staff lines
        on, off = _line_contrast(ink, lines, xs.min(), xs.max(), T)
        if on < 0.35 or on < 1.6 * off:
            continue      # rows "on the lines" are not much darker than between them: text, not a staff
        try:
            traced = _trace_staff(horiz_f, ink_f, lines, S, T, xs.min(), xs.max(), (px0, px1))
        except Exception as e:  # noqa: BLE001 - the smooth fit below is always available
            _log.warning("staff tracing failed, using the smooth fit: %r", e)
            traced = None
        if traced is not None:
            x0, x1, polylines = traced
        else:
            x0, x1 = _staff_extent(ink, lines, S, T, xs.min(), xs.max(), (px0, px1))
            sample_x = np.linspace(x0, x1, max(3, min(40, int((x1 - x0) / (2 * S)) + 1)))
            polylines = [[(float(x), float(np.polyval(c, x))) for x in sample_x] for c in lines]
        filled = int(np.mean([p[2] for p in pts]) > 0.5)
        reg = float(np.mean([p[3] for p in pts]))
        cover = (xs.max() - xs.min()) / max(1.0, x1 - x0)
        conf = max(0.05, min(0.99, 0.45 * reg + 0.35 * min(1.0, cover) + 0.2 * min(1.0, len(pts) / 6)))
        staves.append({"lines": polylines, "coef": lines, "x0": float(x0), "x1": float(x1),
                       "confidence": conf, "filled": filled})
    # drop staves that overlap a stronger one (duplicates from noise)
    staves.sort(key=lambda s: -s["confidence"])
    kept = []
    for s in staves:
        mid = (s["x0"] + s["x1"]) / 2
        yc = float(np.polyval(s["coef"][2], mid))
        clash = False
        for k in kept:
            if k["x1"] < s["x0"] or s["x1"] < k["x0"]:
                continue
            m2 = min(max(mid, k["x0"]), k["x1"])
            if abs(float(np.polyval(k["coef"][2], m2)) - yc) < 4.5 * S:
                clash = True
                break
        if not clash:
            kept.append(s)
    kept.sort(key=lambda s: float(np.polyval(s["coef"][0], (s["x0"] + s["x1"]) / 2)))
    try:
        _bridge_occlusions(kept, ink, S, T)
    except Exception as e:  # noqa: BLE001 - the staves as traced are still good
        _log.warning("bridging occluded staff starts failed: %r", e)
    return kept


def _line_band(ink: np.ndarray, y: float, r: int):
    """Rows around one staff line: the line itself, and the paper two pixels further out."""
    h = ink.shape[0]
    yi = int(round(y))
    if yi - r - 2 < 0 or yi + r + 2 >= h:
        return None
    return yi


def _clean_line_share(ink: np.ndarray, ys, xa: int, xb: int, r: int) -> list[float]:
    """How each line looks in columns [xa, xb).

    A clean staff line has ink on its own row and paper just above and below.
    The returned number is the share of those columns that look like that.
    Callers then apply their own cut-off: a woodcut bridge wants at least half
    the columns clean; a trace wants most of the band to look like a thin line.
    """
    h, w = ink.shape
    xa, xb = max(0, xa), min(w, xb)
    out = []
    if xb - xa < 2:
        return [0.0] * len(ys)
    cols = ink[:, xa:xb] > 0
    for y in ys:
        yi = _line_band(ink, y, r)
        if yi is None:
            out.append(0.0)
            continue
        on = cols[yi - r:yi + r + 1].any(axis=0)
        thick = cols[yi - r - 2] & cols[yi + r + 2]
        out.append(float((on & ~thick).mean()))
    return out


def _lines_clean_count(ink: np.ndarray, ys, x: int, hw: int, r: int) -> int:
    """How many of the five lines look like staff lines in the band around x."""
    h = ink.shape[0]
    cols = ink[:, x - hw:x + hw + 1] > 0
    n = 0
    for y in ys:
        yi = _line_band(ink, y, r)
        if yi is None:
            continue
        on = cols[yi - r:yi + r + 1].any(axis=0)
        thick = cols[yi - r - 2].astype(bool) & cols[yi + r + 2].astype(bool)
        if on.mean() >= 0.7 and (on & ~thick).sum() >= 0.6 * max(1, on.sum()):
            n += 1
    return n


def _line_hits(ink: np.ndarray, x: int, ys, r: int) -> int:
    """How many of the given line heights have ink in this one column."""
    h, w = ink.shape
    if not 0 <= x < w:
        return 0
    n = 0
    for y in ys:
        yi = int(round(y))
        if 0 <= yi < h and ink[max(0, yi - r):yi + r + 1, x].any():
            n += 1
    return n


def _blank_run(ink: np.ndarray, xa: int, xb: int, ys_a, ys_b, r: int, max_hits: int) -> int:
    """Longest run of columns between two places where at most max_hits lines have ink.

    Staff lines are never all broken at once, so a long empty run means the
    staff has ended, or that a stretch is blank paper rather than a woodcut.
    """
    h, w = ink.shape
    xs = np.arange(min(xa, xb), max(xa, xb) + 1)
    if xs.size == 0:
        return 0
    t = (xs - xa) / (xb - xa) if xb != xa else np.zeros(xs.size)
    hits = np.zeros(xs.size, dtype=np.int16)
    ink_on = np.asarray(ink) > 0
    ya = np.asarray(ys_a, float)
    yb = np.asarray(ys_b, float)
    in_page = (xs >= 0) & (xs < w)
    for i in range(len(ya)):
        y = np.round(ya[i] + t * (yb[i] - ya[i])).astype(int)
        line_hit = np.zeros(xs.size, dtype=bool)
        for dy in range(-r, r + 1):
            yy = y + dy
            ok = in_page & (y >= 0) & (y < h) & (yy >= 0) & (yy < h)
            if ok.any():
                line_hit[ok] |= ink_on[yy[ok], xs[ok]]
        hits += line_hit.astype(np.int16)
    blank = hits <= max_hits
    best = run = 0
    for flag in blank:
        run = run + 1 if flag else 0
        if run > best:
            best = run
    return best


def _bridge_occlusions(staves: list[dict], ink: np.ndarray, S: float, T: float) -> None:
    """A woodcut initial printed over the start of a staff hides its lines, so the trace stops at the
    woodcut. When the other staves on the page start further left (a common margin) and the lines
    show again near that margin, at the heights where the staff's own lines lead, the staff is
    extended through the woodcut. Conservative: the lines must show cleanly (at least three of five)
    near the margin, and the stretch must be covered by ink (an occluder), never by blank paper."""
    if len(staves) < 3:
        return
    r = int(max(1, round(T)))
    x0s = sorted(st["x0"] for st in staves)
    margin = float(np.median(x0s))
    win = int(max(6, round(2 * S)))
    for st in staves:
        x0 = st["x0"]
        if x0 - margin < 2 * S or x0 - margin > 15 * S:
            continue
        pts = [ln for ln in st["lines"]]
        # heights the staff's lines lead to: straight on from the first part of the trace
        def y_at(li, x):
            a = pts[li][0]
            b = next((q for q in pts[li][1:] if q[0] - a[0] >= 3 * S), pts[li][-1])
            slope = (b[1] - a[1]) / max(1.0, b[0] - a[0])
            slope = float(np.clip(slope, -0.05, 0.05))
            return a[1] + slope * (x - a[0])
        best = None
        x = int(round(margin - S))
        while x + win < x0 - S:
            ys = [y_at(i, x + win / 2) for i in range(5)]
            share = _clean_line_share(ink, ys, x, x + win, r)
            if sum(1 for v in share if v >= 0.5) >= 3:
                best = x
                break
            x += max(1, win // 4)
        if best is None:
            continue
        # the stretch between must be ink-covered (a woodcut), not paper: no column with all lines blank
        xa_b, xb_b = best + win, int(x0) - 1
        if xb_b >= xa_b:
            ys_a = [y_at(i, xa_b) for i in range(5)]
            ys_b = [y_at(i, xb_b) for i in range(5)]
            blank = _blank_run(ink, xa_b, xb_b, ys_a, ys_b, r, 0)
        else:
            blank = 0
        if blank >= max(3, 0.3 * S):
            continue
        # where the lines first show: walk the window's columns
        start = best
        while start < best + win and sum(1 for v in _clean_line_share(ink, [y_at(i, start) for i in range(5)],
                                                                         start, start + 3, r) if v > 0) < 3:
            start += 1
        for i in range(5):
            st["lines"][i] = [(float(start), float(y_at(i, start)))] + list(st["lines"][i])
        st["x0_traced"] = st["x0"]
        st["x0"] = float(start)
        st["occluded_start"] = True


def _split_joined_labels(g: np.ndarray, regions: list[dict], scale: float, S: float) -> None:
    """Two sideways labels one above the other can be found as one, the capital of the lower word
    (the "A" of ALTUS) joined to the end of the upper one. Where a label has a clear blank gap near
    its end and another label starts just below, the piece after the gap goes to that label."""
    h, w = g.shape[:2]
    side = [r for r in regions if r.get("kind") == "text" and r.get("rotate") in (90, 270)]
    Sp = S / max(scale, 1e-6)
    for rg in side:
        x, y, bw, bh = rg["box"]
        if bh < 6 * Sp:
            continue
        below = [o for o in side if o is not rg and 0 <= o["box"][1] - (y + bh) < 1.5 * Sp
                 and min(x + bw, o["box"][0] + o["box"][2]) - max(x, o["box"][0]) > 0.4 * min(bw, o["box"][2])]
        if not below:
            continue
        X, Y, BW, BH = (int(round(v * scale)) for v in rg["box"])
        crop = g[max(0, Y):min(h, Y + BH), max(0, X):min(w, X + BW)]
        if crop.size == 0:
            continue
        ink = crop < (np.percentile(crop, 95) - 60)
        rows = ink.any(axis=1)
        # the last blank run of at least 0.4 S that leaves 3 S above it and 2-5 S below it
        cut = None
        k = len(rows) - 1
        while k > 0:
            if not rows[k]:
                j = k
                while j > 0 and not rows[j - 1]:
                    j -= 1
                below_len = (len(rows) - 1 - k) / scale
                if (k - j + 1) >= 0.4 * S and j / scale >= 3 * Sp and 2 * Sp <= below_len <= 5 * Sp:
                    cut = (j, k)
                    break
                k = j - 1
            else:
                k -= 1
        if cut is None:
            continue
        top_end = y + int(round(cut[0] / scale))
        piece_y = y + int(round((cut[1] + 1) / scale))
        o = below[0]
        ox, oy, ow, oh = o["box"]
        nx0, nx1 = min(ox, x), max(ox + ow, x + bw)
        o["box"] = [nx0, piece_y, nx1 - nx0, oy + oh - piece_y]
        rg["box"] = [x, y, bw, max(2, top_end - y)]


def _label_directions(g: np.ndarray, regions: list[dict], scale: float, S: float) -> None:
    """Sideways voice labels: which way do they read? In the prints checked (Petrucci 1504) they
    read downwards (turned a quarter clockwise, 90). Turned upright that way, Latin type has more ink
    above its x-height than below; only when that is clearly the other way round is 270 suggested."""
    h, w = g.shape[:2]
    for rg in regions:
        if rg.get("kind") != "text" or rg.get("rotate") not in (90, 270):
            continue
        x, y, bw, bh = (int(round(v * scale)) for v in rg["box"])
        crop = g[max(0, y):min(h, y + bh), max(0, x):min(w, x + bw)]
        rg["rotate"] = 90
        if crop.size == 0 or bh < 3 * S:
            continue
        ink = crop < (np.percentile(crop, 95) - 60)
        prof = np.rot90(ink, 1).sum(axis=1).astype(np.float64)
        if prof.max() <= 0:
            continue
        rows = np.where(prof > 0.02 * prof.max())[0]
        seg = prof[rows.min():rows.max() + 1]
        core = np.where(seg >= 0.5 * seg.max())[0]
        a, d = float(seg[:core.min()].sum()), float(seg[core.max() + 1:].sum())
        if a + d > 0 and (a - d) / (a + d) < -0.3:
            rg["rotate"] = 270


def _text_asymmetry(g: np.ndarray, regions: list[dict], scale: float, S: float) -> tuple[float, int]:
    """Latin type has more ink above the x-height (ascenders, capitals) than below it (descenders).

    Returns the mean over the page's text lines of (above - below) / (above + below), and the
    number of lines measured. Each line counts once, whatever its length. Wide blocks are
    measured in narrow columns, because columns of verse side by side rarely share baselines.
    Staff lines near lyrics are removed first, or they would be taken for the x-height band."""
    import cv2
    total = 0.0
    n = 0
    h, w = g.shape
    L = int(max(10, 1.5 * S))
    strip = int(max(4 * S, 12 * S))
    for rg in regions:
        if rg.get("kind") not in ("lyrics", "text", "furniture") or rg.get("rotate"):
            continue
        x, y, bw, bh = (int(round(v * scale)) for v in rg["box"])
        if bw < 2 * S or bh < 0.5 * S:
            continue
        pad = int(0.5 * S)
        crop = g[max(0, y - pad):min(h, y + bh + pad), max(0, x):min(w, x + bw)]
        if crop.size == 0:
            continue
        ink = (crop < (np.percentile(crop, 95) - 60)).astype(np.uint8)
        if ink.shape[1] > L:
            lines = cv2.morphologyEx(ink, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (L, 1)))
            ink = ink & ~(cv2.dilate(lines, cv2.getStructuringElement(cv2.MORPH_RECT, (1, 3))) > 0)
        for sx in range(0, ink.shape[1], strip):
            part = ink[:, sx:sx + strip]
            if part.shape[1] < 2 * S:
                continue
            prof = part.sum(axis=1).astype(np.float64)
            if prof.max() <= 0:
                continue
            rows = prof > 0.02 * prof.max()
            k = 0
            while k < len(prof) and n < 400:
                if not rows[k]:
                    k += 1
                    continue
                j = k
                while j < len(prof) and rows[j]:
                    j += 1
                seg = prof[k:j]
                if 0.6 * S <= len(seg) <= 2.5 * S and seg.sum() >= 2 * S:
                    core = np.where(seg >= 0.5 * seg.max())[0]
                    up, down = float(seg[:core.min()].sum()), float(seg[core.max() + 1:].sum())
                    if up + down > 0:
                        total += (up - down) / (up + down)
                        n += 1
                k = j
    return (total / n if n else 0.0), n


def _orientation(staves, ink, horiz, S, T, g, regions, scale) -> dict:
    """Does the page look upside down? Three cues, each signed (+ upright, - upside down):

    * indent: the first staff of a piece starts later (an initial, a woodcut, a space for one);
      the right ends of staves are flush. Upside down, the short staff is at the right.
    * clef: every staff starts with a clef (and often a bar); its end has only a small custos.
    * text: Latin type has more ink above its x-height than below.

    Only a clear, agreeing verdict suggests turning the page; otherwise the answer is 'unsure'."""
    cues: dict = {}
    score = 0.0
    if len(staves) >= 2:
        x0 = np.array([st.get("x0_traced", st["x0"]) for st in staves])
        x1 = np.array([st["x1"] for st in staves])
        li = max(0.0, float((x0 - np.median(x0)).max())) / S
        ri = max(0.0, float((np.median(x1) - x1).max())) / S
        indent = float(np.clip(li - ri, -3, 3))
        cues["indent"] = round(indent, 2)
        h, w = ink.shape
        a = b = 0.0
        for st in staves:
            xs, xe = int(st["x0"]), int(st["x1"])
            yt = int(np.polyval(st["coef"][0], (xs + xe) / 2))
            yb = int(np.polyval(st["coef"][4], (xs + xe) / 2))
            if yt < 0 or yb >= h or xe - xs < 6 * S:
                continue
            body = (ink[yt:yb + 1] > 0) & ~(horiz[yt:yb + 1] > 0)
            wn = int(2.5 * S)
            a += float(body[:, xs:xs + wn].mean())
            b += float(body[:, xe - wn:xe].mean())
        clef = (a - b) / (a + b) if a + b > 0 else 0.0
        cues["clef"] = round(clef, 3)
        score += indent + 2.0 * clef
    t, n = _text_asymmetry(g, regions, scale, S)
    cues["text"], cues["text_lines"] = round(t, 3), n
    score += 2.0 * t * min(1.0, n / 10)
    cues["score"] = round(score, 2)
    suggest = None
    if len(staves) >= 2:
        # Each cue votes only when it is clear. The indent cue is the least reliable (the last
        # staff of a piece is often short too), so a verdict needs the cues to agree; two
        # agreeing cues, one of them clear text, may outvote a lone indent. Otherwise: unsure.
        votes = {}
        if abs(cues["indent"]) >= 1.0:
            votes["indent"] = 1 if cues["indent"] > 0 else -1
        if abs(cues["clef"]) >= 0.05:
            votes["clef"] = 1 if cues["clef"] > 0 else -1
        if n >= 10 and abs(t) >= 0.15:
            votes["text"] = 1 if t > 0 else -1
        up = {k for k, v in votes.items() if v > 0}
        down = {k for k, v in votes.items() if v < 0}
        clear_text = n >= 10 and abs(t) >= 0.25
        if len(down) >= 2 and not up:
            suggest = 180
        elif up and not down:
            suggest = 0
        elif clear_text and len(down) == 2 and "text" in down and up == {"indent"}:
            suggest = 180
        elif clear_text and len(up) == 2 and "text" in up and down == {"indent"}:
            suggest = 0
    elif n >= 15:
        suggest = 180 if t < -0.2 else (0 if t > 0.2 else None)
    return {"suggest": suggest, **cues}


def _thin_lines(prof: np.ndarray, ys, S: float, T: float) -> bool:
    """Staff lines are thin peaks with nearly empty rows between them (unlike text or woodcuts)."""
    n = len(prof)
    widths = []
    peaks = []
    for y in ys:
        yi = int(round(y))
        if not 0 <= yi < n:
            return False
        top = prof[max(0, yi - 1):yi + 2].max()
        peaks.append(top)
        half = 0.5 * top
        a = yi
        while a > 0 and prof[a - 1] > half and yi - a < S:
            a -= 1
        b = yi
        while b < n - 1 and prof[b + 1] > half and b - yi < S:
            b += 1
        widths.append(b - a + 1)
    if np.median(widths) > max(2.6 * T, 0.35 * S) + 1:
        return False
    gaps = [prof[int(round((ys[i] + ys[i + 1]) / 2))] for i in range(4)]
    return float(np.median(gaps)) < 0.45 * float(np.median(peaks))


def _line_contrast(ink, coefs, xa, xb, T) -> tuple[float, float]:
    """Ink density along the fitted lines and along the middles of the spaces between them."""
    h, w = ink.shape
    xs = np.arange(int(max(0, xa)), int(min(w - 1, xb)) + 1, 1)
    if len(xs) == 0:
        return 0.0, 1.0
    r = max(1, int(round(T / 2)))
    on, off = [], []
    ys_lines = [np.round(np.polyval(c, xs)).astype(int) for c in coefs]
    for yl in ys_lines:
        acc = np.zeros(len(xs), bool)
        for dy in range(-r, r + 1):
            yy = np.clip(yl + dy, 0, h - 1)
            acc |= ink[yy, xs] > 0
        on.append(acc.mean())
    for a, b in zip(ys_lines, ys_lines[1:]):
        m = np.clip((a + b) // 2, 0, h - 1)
        off.append((ink[m, xs] > 0).mean())
    return float(np.median(on)), float(np.median(off))


def _band_thickness(mask, coefs, xa, xb) -> float:
    """Median vertical run length of the line mask through the fitted lines."""
    h, w = mask.shape
    runs = []
    for x in np.linspace(xa, xb, 25):
        xi = int(round(x))
        if not 0 <= xi < w:
            continue
        col = mask[:, xi]
        for c in coefs:
            y = int(round(np.polyval(c, x)))
            if not 0 <= y < h or not col[y]:
                continue
            a = y
            while a > 0 and col[a - 1] and y - a < 200:
                a -= 1
            b = y
            while b < h - 1 and col[b + 1] and b - y < 200:
                b += 1
            runs.append(b - a + 1)
    return float(np.median(runs)) if runs else 0.0


def _measure(prof: np.ndarray, pred: list[float], R: int, r: int, need: float):
    """Best common vertical shift of the five predicted lines within +-R rows of `prof` (a row profile
    of one narrow column band), then each line's own centre near there. Returns (ys, lines_with_ink)."""
    n = len(prof)
    yi = np.round(np.asarray(pred)).astype(int)
    if yi.min() - R - r < 0 or yi.max() + R + r >= n:
        return None, 0
    sm = np.convolve(prof, [0.25, 0.5, 0.25], mode="same")
    best, best_dy = -1.0, 0
    for dy in sorted(range(-R, R + 1), key=abs):        # ties go to the smallest shift
        sc = float(sm[yi + dy].sum())
        if sc > best:
            best, best_dy = sc, dy
    ys, ok = [], 0
    for y, p in zip(yi + best_dy, pred):
        seg = prof[y - r:y + r + 1]
        if seg.max() >= need:
            ok += 1
            wts = np.maximum(seg - 0.5 * seg.max(), 0)
            c = float(y - r + (np.arange(len(seg)) * wts).sum() / max(1e-6, wts.sum()))
            # a note head on the line pulls the centre: a line may move only a little on its own
            ys.append(float(np.clip(c, p + best_dy - 1.0, p + best_dy + 1.0)))
        else:
            ys.append(float(p + best_dy))
    return ys, ok


def _trace_staff(horiz, ink, coefs, S, T, xa, xb, xlim):
    """Follow the five lines of a staff along the page, so that staves which curve with the paper
    (often more steeply near the gutter or the edge) are followed to their real ends.
    Returns (x0, x1, polylines) or None when the staff cannot be traced (the smooth fit is used then)."""
    h, w = ink.shape
    hw = int(max(2, round(0.75 * S)))           # half width of the column band measured at each step
    step = int(max(2, round(S / 2)))
    r = int(max(1, round(T)))
    band = 2 * hw + 1
    need = 0.45 * band
    # The caller already converted these masks once for the whole page.
    hz = horiz if horiz.dtype == np.float32 else horiz.astype(np.float32)
    ik = ink if ink.dtype == np.float32 else ink.astype(np.float32)
    lo_lim, hi_lim = int(max(xlim[0], hw)), int(min(xlim[1], w) - hw - 1)
    xa, xb = int(max(lo_lim, xa)), int(min(hi_lim, xb))
    if xb - xa < 4 * step:
        return None

    def col_prof(mask, x):
        return mask[:, x - hw:x + hw + 1].sum(axis=1)

    pts: dict[int, list[float]] = {}
    for x in range(xa, xb + 1, step):                 # inside the part found by the strips
        pred = [float(np.polyval(c, x)) for c in coefs]
        ys, ok = _measure(col_prof(hz, x), pred, int(max(2, round(0.4 * S))), r, need)
        if ys is not None and ok >= 3 and max(np.diff(ys)) - min(np.diff(ys)) < 0.35 * S:
            pts[x] = ys
    if len(pts) < 3:
        return None

    def gaps_clear(x, ys):
        cols = ik[:, x - hw:x + hw + 1]
        dark = 0
        for a, b in zip(ys, ys[1:]):
            m = int(round((a + b) / 2))
            if 0 <= m < h and cols[m].mean() > 0.5:
                dark += 1
        return dark <= 1

    def gaps_empty(x, ys):
        cols = ik[:, x - hw:x + hw + 1]
        for a, b in zip(ys, ys[1:]):
            m = int(round((a + b) / 2))
            if not 0 <= m < h or cols[max(0, m - 1):m + 2].mean() > 0.05:
                return False
        return True

    def lines_clean(x, ys):
        """How many of the five lines look like staff line here: ink along most of the band, thin
        (paper just above and below), unlike letters, woodcuts or a sideways voice label."""
        return _lines_clean_count(ink, ys, x, hw, r)

    def blank_run(xa_, xb_, ys_a, ys_b):
        """Longest run of columns between two positions where (almost) no line has ink: a staff's
        lines are never all broken at once, so such a gap means the staff has ended."""
        return _blank_run(ink, xa_, xb_, ys_a, ys_b, r, 1)

    def extend(direction):
        xs_ = sorted(pts)
        x = xs_[0] if direction < 0 else xs_[-1]
        miss, max_miss = 0, int(max(2, round(2.0 * S / step)))
        pending: list = []
        while True:
            x += direction * step
            if x < lo_lim or x > hi_lim:
                break
            known = sorted(pts)
            near = known[:3] if direction < 0 else known[-3:]
            last = pts[near[0] if direction < 0 else near[-1]]
            if len(near) >= 2:
                xa_, xb_ = near[0], near[-1]
                slope = [(pts[xb_][i] - pts[xa_][i]) / max(1, xb_ - xa_) for i in range(5)]
                slope = [float(np.clip(sl, -0.2, 0.2)) for sl in slope]
            else:
                slope = [0.0] * 5
            ref = near[0] if direction < 0 else near[-1]
            pred = [last[i] + slope[i] * (x - ref) for i in range(5)]
            back = x - direction * 2 * step           # overlapping windows: a gap is never split
            if blank_run(back, x, [last[i] + slope[i] * (back - ref) for i in range(5)],
                         pred) >= max(3, 0.2 * S):
                break
            ys, ok = _measure(col_prof(ik, x), pred, int(max(1, round(0.12 * S))), r, need)
            good = False
            if ys is not None and ok >= 3 and max(np.diff(ys)) - min(np.diff(ys)) < 0.35 * S:
                clean = lines_clean(x, ys)
                # four clear lines; or, where the staff is empty, three (worn type fades at the ends)
                good = (ok >= 4 and clean >= 4 and gaps_clear(x, ys)) or (clean >= 3 and gaps_empty(x, ys))
            if good and miss == 0:
                pts[x] = ys
            elif good:
                # after a gap (a clef, a barline, notes) the lines must show again twice in a row:
                # a single look-alike in a label or a woodcut does not carry the staff on
                pending.append((x, ys))
                if len(pending) >= 2:
                    for px_, py_ in pending:
                        pts[px_] = py_
                    pending.clear()
                    miss = 0
            else:
                miss += 1 + len(pending)
                pending.clear()
                if miss > max_miss:
                    break
    # the strips can reach into a sideways label or an initial beside the staff: trim the ends
    # back to where the lines look like staff lines
    known = sorted(pts)
    while len(known) > 3 and lines_clean(known[0], pts[known[0]]) < 4:
        del pts[known.pop(0)]
    while len(known) > 3 and lines_clean(known[-1], pts[known[-1]]) < 4:
        del pts[known.pop()]
    extend(-1)
    extend(1)
    xs_ = np.array(sorted(pts), float)
    Y = np.array([pts[int(x)] for x in xs_])          # n x 5
    # Smooth the five lines as one staff: a centre curve and a slowly changing
    # line spacing. First drop single bad measurements with a short median, as
    # before. Then fit the staff shape. A note head sitting on one line can
    # still move that line by at most about 1 px on its own.
    if len(xs_) >= 5:
        Ys = Y.copy()
        for k in range(len(xs_)):
            a, b = max(0, k - 2), min(len(xs_), k + 3)
            Ys[k] = np.median(Y[a:b], axis=0)
        centre = Ys.mean(axis=1)
        spacing = np.diff(Ys, axis=1).mean(axis=1)
        c_s, s_s = centre.copy(), spacing.copy()
        for k in range(len(xs_)):
            a, b = max(0, k - 2), min(len(xs_), k + 3)
            c_s[k] = np.median(centre[a:b])
            s_s[k] = np.median(spacing[a:b])
        staff = np.stack([c_s + (i - 2) * s_s for i in range(5)], axis=1)
        Y_staff = staff + np.clip(Ys - staff, -1.0, 1.0)
        # Keep the new staff shape, but do not move a traced line by a whole pixel.
        Y = Ys + np.clip(Y_staff - Ys, -0.49, 0.49)
    # where exactly the lines end: walk column by column past the outermost good sample
    def cover(x, ys):
        return _line_hits(ink, int(x) if isinstance(x, (int, np.integer)) else int(round(x)), ys, r)
    x0, x1 = int(xs_[0]), int(xs_[-1])
    for _ in range(hw + step):
        if cover(x0 - 1, Y[0]) >= 4:
            x0 -= 1
        else:
            break
    for _ in range(hw + step):
        if cover(x1 + 1, Y[-1]) >= 4:
            x1 += 1
        else:
            break
    # thin the polyline to at most ~60 points, always keeping both ends
    idx = np.unique(np.round(np.linspace(0, len(xs_) - 1, min(len(xs_), 60))).astype(int))
    px = [float(x0), *[float(xs_[k]) for k in idx[1:-1]], float(x1)] if len(idx) >= 2 else [float(x0), float(x1)]
    py = [Y[0], *[Y[k] for k in idx[1:-1]], Y[-1]] if len(idx) >= 2 else [Y[0], Y[-1]]
    polylines = [[(px[k], float(py[k][i])) for k in range(len(px))] for i in range(5)]
    return float(x0), float(x1), polylines


def _staff_extent(ink, coefs, S, T, xa, xb, xlim) -> tuple[float, float]:
    """Where the staff lines actually start and end: walk outwards while most lines have ink."""
    h, w = ink.shape
    r = max(1, int(round(T)))

    def cover(x):
        xi = int(round(x))
        if xi < 0 or xi >= w:
            return 0
        n = 0
        ys = []
        for c in coefs:
            y = int(round(np.polyval(c, x)))
            ys.append(y)
            if 0 <= y < h and ink[max(0, y - r):min(h, y + r + 1), xi].any():
                n += 1
        # the spaces between the lines must be mostly white (not a solid woodcut or letter)
        dark_gaps = 0
        for a, b in zip(ys, ys[1:]):
            m = (a + b) // 2
            if 0 <= m < h and ink[m, xi]:
                dark_gaps += 1
        return n if dark_gaps <= 2 else 0
    max_gap = int(max(3, 1.5 * S))

    def walk(x, step, limit):
        last_good = x
        gap = 0
        while (step < 0 and x > limit) or (step > 0 and x < limit):
            x += step
            if cover(x) >= 4:
                last_good = x
                gap = 0
            else:
                gap += 1
                if gap > max_gap:
                    break
        return last_good
    x0 = walk(float(xa), -1, xlim[0])
    x1 = walk(float(xb), 1, xlim[1] - 1)
    return x0, x1


def _systems(staves: list[dict], ink, S) -> list[list[int]]:
    """Staves joined by a vertical stroke (brace, barline) through the gap form one system;
    otherwise (as in Petrucci's part-books and choirbooks) each staff is its own system."""
    if not staves:
        return []
    h, w = ink.shape
    systems = [[0]]
    for i in range(1, len(staves)):
        a, b = staves[i - 1], staves[i]
        lo, hi = max(a["x0"], b["x0"]), min(a["x1"], b["x1"])
        joined = False
        if hi - lo > 4 * S:
            for x in (lo + 1, lo + 0.5 * S, hi - 0.5 * S, hi - 1):
                xi = int(round(x))
                ya = int(np.polyval(a["coef"][4], x)) + 2
                yb = int(np.polyval(b["coef"][0], x)) - 2
                if yb - ya < 2 or not 0 <= xi < w:
                    continue
                col = ink[max(0, ya):min(h, yb), max(0, xi - 1):min(w, xi + 2)].any(axis=1)
                d = int(max(3, 0.6 * S))
                side = np.concatenate([ink[max(0, ya):min(h, yb), max(0, xi - d - 1):max(0, xi - d + 1)].ravel(),
                                       ink[max(0, ya):min(h, yb), min(w, xi + d):min(w, xi + d + 2)].ravel()])
                thin = side.size == 0 or side.mean() < 0.5
                if col.size and col.mean() > 0.95 and thin and (yb - ya) < 6 * S:
                    joined = True
                    break
        if joined:
            systems[-1].append(i)
        else:
            systems.append([i])
    return systems


def _suggest_regions(ink, staves, S, T, box, to_page, scale, W, H) -> list[dict]:
    import cv2
    px0, py0, px1, py1 = box
    h, w = ink.shape
    out: list[dict] = []

    def add(kind, x0, y0, x1, y1, conf, label="", rotate=0):
        # map the 4 corners back and take the bounding box (rotation of the deskew)
        pts = [to_page(x, y) for x, y in ((x0, y0), (x1, y0), (x0, y1), (x1, y1))]
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        bx0, by0 = max(0, min(xs)), max(0, min(ys))
        bx1, by1 = min(W, max(xs)), min(H, max(ys))
        if bx1 - bx0 < 2 or by1 - by0 < 2:
            return
        out.append({"kind": kind, "box": [round(bx0), round(by0), round(bx1 - bx0), round(by1 - by0)],
                    "confidence": round(float(max(0.01, min(0.99, conf))), 2), "label": label,
                    "rotate": rotate})

    # remove the staves' own pixels (and everything inside them) to find the rest
    rest = ink.copy()
    staff_mask = np.zeros_like(ink)
    for st in staves:
        top = [(x, y - 1.0 * S) for x, y in st["lines"][0]]
        bot = [(x, y + 1.0 * S) for x, y in st["lines"][4]]
        top = [(top[0][0] - 0.6 * S, top[0][1])] + top + [(top[-1][0] + 2.5 * S, top[-1][1])]
        bot = [(bot[0][0] - 0.6 * S, bot[0][1])] + bot + [(bot[-1][0] + 2.5 * S, bot[-1][1])]
        poly = np.array(top + bot[::-1], np.int32)
        cv2.fillPoly(staff_mask, [poly], 1)
        x0, x1 = st["x0"], st["x1"]
        y0 = min(y for _, y in st["lines"][0]) - 1.0 * S
        y1 = max(y for _, y in st["lines"][4]) + 1.0 * S
        add("music", x0 - 0.5 * S, y0, x1 + 0.5 * S, y1, st["confidence"], "")
        # custos area: the last ~2.5 spaces of the staff, if there is ink there that is not just lines
        cx0 = x1 - 2.5 * S
        sub = ink[int(max(0, y0)):int(min(h, y1)), int(max(0, cx0)):int(min(w, x1 + 0.5 * S))]
        if sub.size and sub.mean() > 0.12:
            add("custos", cx0, y0, x1 + 0.5 * S, y1, 0.3, "custos area")
    # initials and woodcuts often overlap the staff band: look for them first, on the ink
    # without the long horizontal lines, as dense blobs much bigger than any note
    k_line = cv2.getStructuringElement(cv2.MORPH_RECT, (int(max(8, 2.5 * S)), 1))
    no_lines = cv2.subtract(ink, cv2.morphologyEx(ink, cv2.MORPH_OPEN, k_line))
    blob_mask = np.zeros_like(ink)
    eb = max(3, 0.012 * (px1 - px0))
    for close_f in (0.35, 0.8):
        k_close = cv2.getStructuringElement(cv2.MORPH_RECT, (max(1, int(close_f * S)), max(1, int(close_f * S))))
        blobs = cv2.morphologyEx(no_lines, cv2.MORPH_CLOSE, k_close)
        nb, labb, statb, _ = cv2.connectedComponentsWithStats(blobs, 8)
        for i in range(1, nb):
            x, y, bw, bh, area = (int(v) for v in statb[i])
            if bw < 3 * S or bh < 3 * S or bw > 0.6 * (px1 - px0) or bh > 0.6 * (py1 - py0):
                continue
            if x <= px0 + eb or y <= py0 + eb or x + bw >= px1 - eb or y + bh >= py1 - eb:
                continue
            if not (0.5 < bw / bh < 2.0):
                continue      # initials and woodcuts are roughly square; labels and text lines are not
            if blob_mask[y:y + bh, x:x + bw].mean() > 0.3:
                continue      # already found
            dens = float(no_lines[y:y + bh, x:x + bw].mean())
            near = False
            inside = 0.0
            for st in staves:
                top = min(yy for _, yy in st["lines"][0])
                bot = max(yy for _, yy in st["lines"][4])
                xt = st.get("x0_traced", st["x0"])        # where the lines are seen, not bridged
                ov = min(y + bh, bot) - max(y, top)
                outside = (top - y) > 1.0 * S or (xt - x) > 1.0 * S
                starts_near = st["x0"] - 8 * S < x < st["x0"] + 3 * S
                ends_at_staff = abs(x + bw - xt) < 3 * S    # a big woodcut that the staff starts after
                if (starts_near or ends_at_staff) and ov > 0.3 * min(bh, bot - top) and outside:
                    near = True
                # how much of the blob is plain staff: notes and clefs merged together, not an initial
                ix = max(0.0, min(x + bw, st["x1"]) - max(x, xt + 1.0 * S))
                iy = max(0.0, min(y + bh, bot) - max(y, top))
                inside += ix * iy
            if inside > 0.35 * bw * bh:
                continue
            if near and dens >= 0.15:
                kind, conf = "initial", 0.7 + 0.1 * (dens > 0.35) - 0.15 * (close_f > 0.5)
            elif close_f < 0.5 and bw >= 8 * S and bh >= 8 * S and dens >= 0.4:
                kind, conf = "ornament", 0.5
            else:
                continue
            add(kind, x, y, x + bw, y + bh, conf)
            blob_mask[y:y + bh, x:x + bw] = 1
    # the frame of a woodcut can stick out a little: clear a thin margin round each one too
    rest[cv2.dilate(blob_mask, cv2.getStructuringElement(cv2.MORPH_RECT, (3, max(3, int(0.6 * S) | 1)))) > 0] = 0
    rest[staff_mask > 0] = 0
    touch = cv2.dilate(staff_mask, cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3)))
    # connected components of what is left
    n, lab, stats, cents = cv2.connectedComponentsWithStats(rest, 8)
    comps = []
    ex, ey = max(3, 0.012 * (px1 - px0)), max(3, 0.012 * (py1 - py0))
    for i in range(1, n):
        x, y, bw, bh, area = stats[i]
        if area < max(4, 0.15 * T * T) or bw * bh == 0:
            continue
        # things touching the edge of the paper: scan borders, binding shadow, the next page
        if x <= px0 + ex or y <= py0 + ey or x + bw >= px1 - ex or y + bh >= py1 - ey:
            continue
        # pieces cut off the staff band (stems, flags, high notes) belong to the music
        if (touch[y:y + bh, x:x + bw] & (lab[y:y + bh, x:x + bw] == i)).any():
            continue
        comps.append((x, y, bw, bh, area))
    staff_h = 4 * S
    first_top = min((min(y for _, y in st["lines"][0]) for st in staves), default=None)
    last_bot = max((max(y for _, y in st["lines"][4]) for st in staves), default=None)
    big, small = [], []
    for c in comps:
        x, y, bw, bh, area = c
        if (bh > 2.2 * staff_h and bw > 1.2 * staff_h) or (bh > 1.6 * staff_h and bw > 1.6 * staff_h):
            big.append(c)
        elif bh <= 1.6 * staff_h:
            small.append(c)
        elif bh > 3 * bw and bw < 1.6 * staff_h and bh < 2.5 * staff_h:
            small.append(c)        # tall narrow: letters of a rotated label
        # anything else tall and thin (creases, rules, the gutter) is left out
    # initials and woodcuts: big blobs; an initial sits at the left of a staff
    big_mask = np.zeros_like(rest)
    for x, y, bw, bh, area in big:
        near_staff = any(abs(x + bw - st["x0"]) < 3 * S and y < max(yy for _, yy in st["lines"][4]) + S
                         and y + bh > min(yy for _, yy in st["lines"][0]) - S for st in staves)
        density = area / float(bw * bh)
        kind = "initial" if near_staff or (bw < 4 * staff_h and bh < 4 * staff_h) else "ornament"
        add(kind, x, y, x + bw, y + bh, 0.55 + 0.25 * near_staff + 0.1 * (density > 0.2))
        big_mask[y:y + bh, x:x + bw] = 1
    # text lines: merge small components horizontally
    tm = np.zeros_like(rest)
    for x, y, bw, bh, area in small:
        if big_mask[y + bh // 2, x + bw // 2]:
            continue
        tm[y:y + bh, x:x + bw] = 1
    # rotated voice labels in the margin left of the staves: merge letters vertically
    if staves and tm.any():
        left_edge = int(min(st["x0"] for st in staves) - 0.5 * S)
        if left_edge > px0 + 2:
            margin = tm[:, :max(0, left_edge)].copy()
            vm = cv2.dilate(margin, cv2.getStructuringElement(cv2.MORPH_RECT, (max(1, int(0.3 * S)),
                                                                                 int(max(3, 1.2 * S)))))
            n3, lab3, st3, _ = cv2.connectedComponentsWithStats(vm, 8)
            for i in range(1, n3):
                x, y, bw, bh, area = st3[i]
                if bh > 2.5 * bw and bh > 4 * S:
                    add("text", x, y, x + bw, y + bh, 0.55, "voice label", 270)
                    tm[y:y + bh, x:x + bw] = 0
    if tm.any():
        kx = int(max(3, 1.6 * S))
        ky = max(1, int(0.3 * S))
        merged = cv2.dilate(tm, cv2.getStructuringElement(cv2.MORPH_RECT, (kx, ky)))
        n2, lab2, st2, _ = cv2.connectedComponentsWithStats(merged, 8)
        lines = []
        for i in range(1, n2):
            x, y, bw, bh, area = st2[i]
            inner = tm[y:y + bh, x:x + bw]
            if inner.sum() < 3 * T * T:
                continue
            lines.append((int(x), int(y), int(bw), int(bh)))
        for x, y, bw, bh in lines:
            cx, cy = x + bw / 2, y + bh / 2
            if bh > 0.4 * (py1 - py0):
                continue
            # rotated voice labels (e.g. TENOR printed upwards in the margin)
            if bh > 2.5 * bw and bh > 2.5 * S:
                add("text", x, y, x + bw, y + bh, 0.45, "voice label", 270)
                continue
            above = [st for st in staves if max(yy for _, yy in st["lines"][4]) <= cy
                     and st["x0"] - 2 * S < cx < st["x1"] + 2 * S]
            gap = min((cy - max(yy for _, yy in st["lines"][4]) for st in above), default=None)
            if gap is not None and gap < 4.5 * S and bh < 3.5 * S:
                add("lyrics", x, y, x + bw, y + bh, 0.6 if gap < 3.2 * S else 0.45)
            elif first_top is not None and cy < first_top and (cy - py0) < 0.12 * (py1 - py0) and bh < 3 * S:
                label = "folio number" if bw < 3 * S else "running head"
                add("furniture", x, y, x + bw, y + bh, 0.55, label)
            elif cy > py0 + 0.85 * (py1 - py0) and bw < 0.25 * (px1 - px0) and bh < 3 * S \
                    and (last_bot is None or cy > last_bot):
                label = "signature or catchword"
                add("furniture", x, y, x + bw, y + bh, 0.4, label)
            else:
                add("text", x, y, x + bw, y + bh, 0.5)
    left_page = None
    if staves:
        sx = min(staves, key=lambda st: st["x0"])
        left_page = to_page(sx["x0"], sx["lines"][2][0][1])[0]
    centres = [to_page(st["x0"], st["lines"][2][0][1])[1] for st in staves]
    return _merge_margin_labels(out, S / max(scale, 1e-6), left_page, centres)


def _overlap_of_smaller(a, b) -> float:
    ix = max(0, min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1]))
    m = min(a[2] * a[3], b[2] * b[3])
    return ix * iy / m if m > 0 else 0.0


def _merge_margin_labels(out: list[dict], S: float, left: float | None, centres: list[float]) -> list[dict]:
    """Sideways voice labels in the left margin (TENOR, ALTUS printed upwards) are often found
    in pieces: a large decorated capital (the "A" of ALTUS) taken for an initial, and the rest of
    the word cut where it comes close to the staff. Pieces in one column, one above the other
    with small gaps, are offered as a single label reading upwards."""
    if left is None:
        return out
    cand = [i for i, r in enumerate(out)
            if r["kind"] in ("text", "initial") and r["box"][0] + r["box"][2] <= left + 1.5 * S
            and r["box"][2] < 5 * S and r["box"][3] < 14 * S
            and (r["kind"] == "text" or (r["box"][2] < 5 * S and r["box"][3] < 5 * S))]
    cand.sort(key=lambda i: out[i]["box"][1])

    def staff_of(i):        # a voice label names one part: the staff nearest its middle
        y = out[i]["box"][1] + out[i]["box"][3] / 2
        return min(range(len(centres)), key=lambda k: abs(centres[k] - y)) if centres else 0

    def whole(i):           # already a complete sideways word
        return out[i].get("rotate") == 270 and out[i]["box"][3] > 4 * S

    groups: list[list[int]] = []
    for i in cand:
        x, y, w, h = out[i]["box"]
        for g in groups:
            if staff_of(g[0]) != staff_of(i):
                continue
            if whole(i) and any(whole(j) and _overlap_of_smaller(out[i]["box"], out[j]["box"]) < 0.3 for j in g):
                continue        # two complete words: two labels, unless they are the same one found twice
            gx0 = min(out[j]["box"][0] for j in g)
            gx1 = max(out[j]["box"][0] + out[j]["box"][2] for j in g)
            gy1 = max(out[j]["box"][1] + out[j]["box"][3] for j in g)
            xo = min(x + w, gx1) - max(x, gx0)
            if xo > 0.25 * min(w, gx1 - gx0) and y - gy1 < 3.0 * S:
                g.append(i)
                break
        else:
            groups.append([i])
    drop: set[int] = set()
    new: list[dict] = []
    for g in groups:
        if len(g) < 2:
            continue
        x0 = min(out[j]["box"][0] for j in g)
        y0 = min(out[j]["box"][1] for j in g)
        x1 = max(out[j]["box"][0] + out[j]["box"][2] for j in g)
        y1 = max(out[j]["box"][1] + out[j]["box"][3] for j in g)
        if (y1 - y0) < 2.0 * (x1 - x0) or (y1 - y0) < 3 * S:
            continue
        drop.update(g)
        new.append({**out[g[0]], "kind": "text", "box": [x0, y0, x1 - x0, y1 - y0], "label": "voice label",
                    "rotate": 270, "confidence": round(max(out[j]["confidence"] for j in g), 2)})
    return [r for i, r in enumerate(out) if i not in drop] + new


# ------------------------------------------------- helper-process entry

def analyse_file(*, emit, src: str, limits: dict, deadline_s: float = 90.0) -> dict:
    """Runs in the helper process (see worker.run_isolated)."""
    from PIL import Image

    from .limits import Limits
    lim = Limits.from_dict(limits)
    Image.MAX_IMAGE_PIXELS = lim.max_pixels
    with Image.open(src) as im:
        if im.width * im.height > lim.max_pixels:
            from .errors import TooLarge
            raise TooLarge("The page image is larger than the pixel limit.")
        emit("start", 1)
        if max(im.size) > 2 * WORK_SIDE:
            im.draft("L", (im.width // 2, im.height // 2))
        full_w, full_h = Image.open(src).size
        g = np.asarray(im.convert("L"))
    try:
        res = analyse(g, deadline_s=deadline_s)
    except TimeoutError:
        from .errors import LimitExceeded
        raise LimitExceeded(f"Finding the staves took longer than the time limit ({deadline_s:.0f} s), "
                            "so Lodovico stopped.", "The page may be unusually large or complex.") from None
    if (res.width, res.height) != (full_w, full_h):   # draft mode reduced the size: rescale results
        f = full_w / res.width
        res = _rescale(res, f, full_w, full_h)
    emit("page", 1)
    return res.to_dict()


def _rescale(res: LayoutResult, f: float, W: int, H: int) -> LayoutResult:
    for st in res.staves:
        st.lines = [[(x * f, y * f) for x, y in ln] for ln in st.lines]
        st.x0 *= f
        st.x1 *= f
        st.spacing *= f
        st.thickness *= f
    for r in res.regions:
        x, y, w, h = r["box"]
        r["box"] = [round(x * f), round(y * f), round(w * f), round(h * f)]
    res.page_box = tuple(int(v * f) for v in res.page_box)
    res.line_thickness = res.line_thickness * f if res.line_thickness else None
    res.staff_space = res.staff_space * f if res.staff_space else None
    res.width, res.height = W, H
    return res


# ------------------------------------------------------------- overlays

KIND_COLOURS = {"music": (31, 119, 180), "lyrics": (44, 160, 44), "text": (255, 127, 14), "initial": (214, 39, 40),
                "ornament": (148, 103, 189), "furniture": (140, 86, 75), "custos": (227, 119, 194),
                "voice": (23, 190, 207), "staff": (31, 119, 180), "symbol": (188, 189, 34), "ignore": (127, 127, 127)}


def render_overlay(img, result: dict, *, regions: bool = True, truth: dict | None = None, scale: float = 1.0):
    """Draw detected staff lines (red), ground truth (green) and suggested regions on the page image."""
    from PIL import Image, ImageDraw
    base = img.convert("RGB")
    if scale != 1.0:
        base = base.resize((max(1, int(base.width * scale)), max(1, int(base.height * scale))))
    d = ImageDraw.Draw(base, "RGBA")
    s = scale
    if regions:
        for r in result.get("regions", []):
            x, y, w, h = r["box"]
            col = KIND_COLOURS.get(r["kind"], (0, 0, 0))
            d.rectangle([x * s, y * s, (x + w) * s, (y + h) * s], outline=col + (255,), width=2)
            d.text((x * s + 2, y * s + 1), f"{r['kind']} {r.get('confidence', 0):.2f}", fill=col + (255,))
    if truth:
        for st in truth.get("staves", []):
            for ln in st["lines"]:
                d.line([(x * s, y * s) for x, y in ln], fill=(0, 170, 0, 200), width=max(1, int(2 * s)))
    for st in result.get("staves", []):
        for ln in st["lines"]:
            d.line([(x * s, y * s) for x, y in ln], fill=(230, 0, 0, 170), width=1)
    return base
