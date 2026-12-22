"""Staff-detection accuracy against hand-marked ground truth.

Ground truth files (tests/fixtures/staffgt/*.json) hold, per staff, its left and right end
(x0, x1) and, for each of the five lines, points (x, y) measured at clean columns.

A detected staff matches a true staff when, over the true staff's measured points, its five
lines are on average less than half a staff space away, and the two horizontal extents
overlap by at least half of the true staff's length. Matching is one-to-one (closest first).

Reported per page and overall:
  precision, recall, F1                    staff level
  line MAE / max (pixels, staff spaces)    over all measured points of matched staves
  extent IoU                               mean over matched staves
  spacing error                            mean |detected spacing - true spacing| (pixels)
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np


def _line_y(points, x):
    pts = np.asarray(points, float)
    if len(pts) == 0:
        return np.full(np.shape(x), np.nan)
    order = np.argsort(pts[:, 0])
    return np.interp(x, pts[order, 0], pts[order, 1])


def _true_spacing(st) -> float:
    ys = []
    for i in range(4):
        a, b = np.asarray(st["lines"][i], float), np.asarray(st["lines"][i + 1], float)
        if len(a) and len(b):
            ys.append(float(np.mean(_line_y(b, a[:, 0]) - a[:, 1])))
    return float(np.mean(ys)) if ys else float("nan")


def compare_page(detected: dict, truth: dict) -> dict:
    """detected: LayoutResult.to_dict(); truth: a ground-truth dict for the same image size."""
    det = detected.get("staves", [])
    gt = truth.get("staves", [])
    S = float(truth.get("staff_space") or detected.get("staff_space") or 10.0)
    pairs = []
    for gi, g in enumerate(gt):
        for di, d in enumerate(det):
            errs = []
            for li in range(5):
                pts = np.asarray(g["lines"][li], float)
                if len(pts) == 0:
                    continue
                errs.extend(np.abs(_line_y(d["lines"][li], pts[:, 0]) - pts[:, 1]).tolist())
            if not errs:
                continue
            ov = max(0.0, min(g["x1"], d["x1"]) - max(g["x0"], d["x0"]))
            union = max(g["x1"], d["x1"]) - min(g["x0"], d["x0"])
            mean = float(np.mean(errs))
            if mean < S / 2 and ov >= 0.5 * (g["x1"] - g["x0"]):
                pairs.append((mean, gi, di, errs, ov / max(1e-9, union)))
    pairs.sort(key=lambda p: p[0])
    used_g, used_d, matched = set(), set(), []
    for p in pairs:
        if p[1] in used_g or p[2] in used_d:
            continue
        used_g.add(p[1])
        used_d.add(p[2])
        matched.append(p)
    tp = len(matched)
    prec = tp / len(det) if det else (1.0 if not gt else 0.0)
    rec = tp / len(gt) if gt else 1.0
    f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
    errs = [e for p in matched for e in p[3]]
    sp_err = [abs(float(det[p[2]].get("spacing", np.nan)) - _true_spacing(gt[p[1]])) for p in matched]
    return {
        "true_staves": len(gt), "detected_staves": len(det), "matched": tp,
        "precision": round(prec, 4), "recall": round(rec, 4), "f1": round(f1, 4),
        "line_points": len(errs),
        "line_mae_px": round(float(np.mean(errs)), 3) if errs else None,
        "line_max_px": round(float(np.max(errs)), 3) if errs else None,
        "line_mae_spaces": round(float(np.mean(errs)) / S, 4) if errs else None,
        "within_quarter_space": round(float(np.mean(np.asarray(errs) < S / 4)), 4) if errs else None,
        "extent_iou": round(float(np.mean([p[4] for p in matched])), 4) if matched else None,
        "spacing_err_px": round(float(np.nanmean(sp_err)), 3) if sp_err else None,
        "staff_space": S,
    }


def summarise(per_page: list[dict]) -> dict:
    gt = sum(p["true_staves"] for p in per_page)
    det = sum(p["detected_staves"] for p in per_page)
    tp = sum(p["matched"] for p in per_page)
    prec = tp / det if det else (1.0 if not gt else 0.0)
    rec = tp / gt if gt else 1.0
    pts = sum(p["line_points"] for p in per_page)

    def wmean(key):
        vals = [(p[key], p["line_points"]) for p in per_page if p.get(key) is not None and p["line_points"]]
        tot = sum(n for _, n in vals)
        return round(sum(v * n for v, n in vals) / tot, 4) if tot else None
    ious = [p["extent_iou"] for p in per_page if p.get("extent_iou") is not None]
    return {"pages": len(per_page), "true_staves": gt, "detected_staves": det, "matched": tp,
            "precision": round(prec, 4), "recall": round(rec, 4),
            "f1": round(2 * prec * rec / (prec + rec), 4) if prec + rec else 0.0,
            "line_points": pts, "line_mae_px": wmean("line_mae_px"), "line_mae_spaces": wmean("line_mae_spaces"),
            "within_quarter_space": wmean("within_quarter_space"),
            "line_max_px": max((p["line_max_px"] for p in per_page if p.get("line_max_px") is not None), default=None),
            "extent_iou": round(float(np.mean(ious)), 4) if ious else None}


def evaluate_dir(gt_dir: Path, image_root: Path, overlay_dir: Path | None = None) -> dict:
    from PIL import Image

    from . import layout
    rows = []
    for f in sorted(Path(gt_dir).glob("*.json")):
        if f.name.endswith("_seeds.json"):
            continue
        truth = json.loads(f.read_text(encoding="utf-8"))
        img_path = Path(image_root) / truth["image"]
        with Image.open(img_path) as im:
            im.load()
            res = layout.analyse(im).to_dict()
            if overlay_dir is not None:
                Path(overlay_dir).mkdir(parents=True, exist_ok=True)
                layout.render_overlay(im, res, regions=False, truth=truth).save(Path(overlay_dir) / (f.stem + ".png"))
        r = compare_page(res, truth)
        r["page"] = f.stem
        r["seconds"] = res.get("timings", {}).get("regions")
        rows.append(r)
    return {"pages": rows, "overall": summarise(rows)}
