"""Helper for hand-marking staff ground truth (used to make tests/fixtures/staffgt/*.json).

The person marking reads, from zoomed crops of the page, each staff's left and right end
and the approximate height of its five lines at both ends (the "seeds" in the JSON), plus
optional heights in between ("mid") where a staff curves with the paper.
This tool only refines those hand-read heights to the darkest row nearby, at columns
where the raw grey profile shows the five lines cleanly (no notes or text in the way).
It uses the raw grey image only, none of the detector's code, so the result stays
independent of what it is used to test.

    python tools/mark_staff_gt.py SEEDS.json PAGE.png OUT.json
"""
from __future__ import annotations

import json
import sys

import numpy as np
from PIL import Image


def refine(g: np.ndarray, seed: dict, step: int = 10, half: int = 2, win: int = 4) -> dict:
    x0, x1 = seed["x0"], seed["x1"]
    L, R = seed["left"], seed["right"]
    # optional hand-read heights in between, for curved staves: [{"x": 700, "y": [5 heights]}, ...]
    kx = [x0, *[m["x"] for m in seed.get("mid", [])], x1]
    ky = [L, *[m["y"] for m in seed.get("mid", [])], R]
    lines: list[list[list[float]]] = [[] for _ in range(5)]
    h, w = g.shape
    for x in range(int(x0) + 4, int(x1) - 3, step):
        guess = [float(np.interp(x, kx, [k[i] for k in ky])) for i in range(5)]
        col = g[:, max(0, x - half):min(w, x + half + 1)].mean(axis=1)
        band = col[max(0, int(min(guess)) - 20):int(max(guess)) + 21]
        paper = float(np.percentile(band, 90))
        ys, ok = [], True
        for gy in guess:
            a, b = int(round(gy)) - win, int(round(gy)) + win + 1
            seg = col[a:b]
            if len(seg) == 0 or seg.min() > paper - 60:
                ok = False
                break
            yi = a + int(np.argmin(seg))
            lo, hi = yi - 2, yi + 3
            d = 255.0 - col[lo:hi]
            ys.append(float((np.arange(lo, hi) * d).sum() / max(1e-6, d.sum())))
        if not ok:
            continue
        # the spaces between the lines must be clear: otherwise a note sits in this column
        gaps = [col[int(round((ys[i] + ys[i + 1]) / 2)) - 1:int(round((ys[i] + ys[i + 1]) / 2)) + 2].min()
                for i in range(4)]
        if min(gaps) < paper - 35:
            continue
        sp = np.diff(ys)
        if sp.max() - sp.min() > 3:
            continue
        for i in range(5):
            lines[i].append([float(x), round(ys[i], 2)])
    return {"x0": x0, "x1": x1, "lines": lines}


def main(argv: list[str]) -> int:
    seeds = json.load(open(argv[0], encoding="utf-8"))
    g = np.asarray(Image.open(argv[1]).convert("L")).astype(np.float32)
    out = dict(seeds)
    win = int(seeds.get("window", 4))
    out["staves"] = [refine(g, s, win=win) for s in seeds["seeds"]]
    for s, st in zip(seeds["seeds"], out["staves"]):
        print(f"staff x {s['x0']}..{s['x1']}: {len(st['lines'][0])} clean columns")
    json.dump(out, open(argv[2], "w", encoding="utf-8"), indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
