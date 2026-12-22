"""Helper for the hand-tagged symbol set (tests/fixtures/symbols/).

The person tagging reads each symbol's class and a slightly loose box by eye from 4x zoomed
crops with a pixel ruler (``hand.json``). This tool only tightens each box to the ink of the
symbol: it takes the dark pixels inside the hand box (plus a small margin), leaves out the
staff lines (taken from the hand-marked staff ground truth) and returns their bounding box. It uses the raw grey
image only, none of Lodovico's detection code. Boxes that move by more than a few pixels are
listed so the person can look at them again.

    python tools/refine_symbol_boxes.py HAND.json IMAGE_ROOT OUT.json [OVERLAY_DIR]

A hand.json page may also hold boxes flagged "mapped": they were carried over from another
copy of the same printed page through a fitted homography and are kept as they are.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

MARGIN = 4


def _symbol_ink(g: np.ndarray, staves: list[dict]) -> np.ndarray:
    """Dark pixels, without the staff lines. The lines come from the hand-marked staff ground
    truth (tests/fixtures/staffgt/): a pixel within 2 px of a marked line is dropped unless the
    ink carries on above and below it (a stem or a note head crossing the line)."""
    paper = float(np.percentile(g, 90))
    ink = g < paper - 70
    H, W = ink.shape
    out = ink.copy()
    for st in staves:
        for ln in st["lines"]:
            if len(ln) < 2:
                continue
            xs = np.array([p[0] for p in ln], float)
            ys = np.array([p[1] for p in ln], float)
            for x in range(max(0, int(st["x0"]) - 2), min(W, int(st["x1"]) + 3)):
                y = float(np.interp(x, xs, ys))
                a, b = int(round(y)) - 2, int(round(y)) + 2
                if a - 2 < 0 or b + 2 >= H:
                    continue
                crossing = ink[a - 2, x] and ink[b + 2, x]
                if not crossing:
                    out[a:b + 1, x] = False
    return out


def refine(ink: np.ndarray, box: list[int]) -> list[int]:
    """Bounding box of the ink pieces that reach into the middle of the hand box."""
    import cv2
    x, y, w, h = box
    H, W = ink.shape
    a, b = max(0, y - MARGIN), min(H, y + h + MARGIN)
    c, d = max(0, x - MARGIN), min(W, x + w + MARGIN)
    sub = ink[a:b, c:d].astype(np.uint8)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(sub, 8)
    ix0, iy0 = x - c + w // 4, y - a + h // 4
    ix1, iy1 = x - c + w - w // 4, y - a + h - h // 4
    keep = np.zeros_like(sub, dtype=bool)
    for i in range(1, n):
        m = lab == i
        if m[iy0:iy1 + 1, ix0:ix1 + 1].any() or stats[i, 4] >= 0.2 * sub.sum():
            # pieces inside the hand box itself are kept too (a dot, the end of a stem)
            keep |= m
        else:
            hx, hy, hw, hh = stats[i, 0], stats[i, 1], stats[i, 2], stats[i, 3]
            if hx >= x - c and hy >= y - a and hx + hw <= x - c + w and hy + hh <= y - a + h:
                keep |= m
    ys, xs = np.nonzero(keep)
    if len(xs) < 4:
        return box
    return [int(c + xs.min()), int(a + ys.min()), int(xs.max() - xs.min() + 1), int(ys.max() - ys.min() + 1)]


def main(argv: list[str]) -> int:
    hand = json.loads(Path(argv[0]).read_text(encoding="utf-8"))
    root = Path(argv[1])
    gt_dir = root / "staffgt"
    out = {"pages": {}}
    moved = []
    for page, spec in hand.items():
        g = np.asarray(Image.open(root / page).convert("L")).astype(np.float32)
        gt = json.loads((gt_dir / (Path(page).stem + ".json")).read_text(encoding="utf-8"))
        ink = _symbol_ink(g, gt["staves"])
        rows = []
        for item in spec["symbols"]:
            cls, box, flags = item[0], [int(v) for v in item[1:5]], item[5:]
            nb = box if ("hand" in flags or "mapped" in flags) else refine(ink, box)
            # "hand": the hand-read box is final; "mapped": carried over from another copy of the
            # same page through a fitted homography (see symbols/README.md), final as well
            if max(abs(nb[0] - box[0]), abs(nb[1] - box[1]), abs(nb[0] + nb[2] - box[0] - box[2]),
                   abs(nb[1] + nb[3] - box[1] - box[3])) > MARGIN - 1:
                moved.append((page, cls, box, nb))
                nb = box          # too different: keep the hand-read box, and look again
            rows.append({"cls": cls, "box": nb, "hand_box": box, "unsure": "unsure" in flags})
        out["pages"][page] = {"staves": spec.get("staves", []), "symbols": rows}
        if len(argv) > 3:
            im = Image.open(root / page).convert("RGB")
            dr = ImageDraw.Draw(im)
            for i, r in enumerate(rows):
                x, y, w, h = r["box"]
                dr.rectangle([x, y, x + w - 1, y + h - 1], outline=(255, 140, 0) if r["unsure"] else (220, 0, 0))
                dr.text((x, y + h + 1 if i % 2 else y - 11), r["cls"].replace("note.", ""), fill=(0, 0, 200))
            Path(argv[3]).mkdir(parents=True, exist_ok=True)
            im.save(Path(argv[3]) / (page.replace("/", "_") + ".png"))
    Path(argv[2]).write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    for m in moved:
        print("look again:", *m)
    print(sum(len(p["symbols"]) for p in out["pages"].values()), "symbols")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
