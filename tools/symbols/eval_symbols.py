"""Measure the symbol detector on the hand-tagged pages (tests/fixtures/symbols/).

    python tools/symbols/eval_symbols.py MODEL.onnx [--split eval|train|all] [--json OUT] [--overlays DIR]

The pipeline is the app's own: layout detection finds the staves, each tagged staff is cut
out and straightened, the model runs on the strip, and boxes are mapped back to the page.
Scoring, per page:

* Only the tagged parts of a staff are scored. A staff tagged in pieces (Frottole 28v: its
  start and its end) is split into spans wherever tagged symbols are more than 6 staff spaces
  apart; each span reaches 1 space past its outer symbols. A detection counts only when its
  centre is inside a span of a tagged staff.
* Detection: a detection matches a tagged symbol (any class) at IoU >= 0.5 (and, as a second
  figure, >= 0.3, since dots and rests are only a few pixels wide).
* Classes: per class, precision = right-class matches / detections of that class, recall =
  right-class matches / tagged symbols of that class. Symbols marked unsure count for
  detection only; a detection on an unsure symbol is left out of the class figures.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from collections import defaultdict
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from lodovico import layout  # noqa: E402
from lodovico.symbols import detector  # noqa: E402
from lodovico.symbols.dots import check_dots, find_dots  # noqa: E402
from lodovico.symbols.heads import find_square_heads  # noqa: E402
from lodovico.symbols.reststrokes import recover_rests  # noqa: E402
from lodovico.symbols.strips import extract  # noqa: E402

FIX = ROOT / "tests" / "fixtures"


def iou(a, b):
    return detector._iou(a, b)


def spans_of(symbols, S):
    xs = sorted((s["box"][0], s["box"][0] + s["box"][2]) for s in symbols)
    spans = []
    for a, b in xs:
        if spans and a - spans[-1][1] <= 6 * S:
            spans[-1][1] = max(spans[-1][1], b)
        else:
            spans.append([a, b])
    return [(a - S, b + S) for a, b in spans]


def match(dets, gts, thr):
    """Greedy by score. Returns list of (det_index, gt_index)."""
    used, pairs = set(), []
    for di in sorted(range(len(dets)), key=lambda i: -dets[i]["score"]):
        best, bj = thr, None
        for gj, g in enumerate(gts):
            if gj in used:
                continue
            v = iou(dets[di]["box"], g["box"])
            if v >= best:
                best, bj = v, gj
        if bj is not None:
            used.add(bj)
            pairs.append((di, bj))
    return pairs


def evaluate(model: Path, split="eval", overlays: Path | None = None, threshold=0.3, rest_check=True,
             note_check=True):
    data = json.loads((FIX / "symbols" / "symbols.json").read_text(encoding="utf-8"))
    sp = json.loads((FIX / "symbols" / "SPLIT.json").read_text(encoding="utf-8"))
    pages = sp["eval"] if split == "eval" else sp["train"] if split == "train" else sp["eval"] + sp["train"]
    sess, card = detector.load(model)
    per_page = {}
    tot = {"gt": 0, "det": 0, "m50": 0, "m30": 0}
    cls_tp, cls_det, cls_gt = defaultdict(int), defaultdict(int), defaultdict(int)
    confusion = defaultdict(int)
    t_staff = []
    rests = {f"iou{t}": {"matched": 0, "right_model": 0, "right_checked": 0, "changed": 0} for t in (50, 30)}
    for page in pages:
        v = data["pages"][page]
        g = np.asarray(Image.open(FIX / page).convert("L"))
        res = layout.analyse(g)
        gt_staff = json.loads((FIX / "staffgt" / (Path(page).stem + ".json")).read_text())
        S = float(gt_staff.get("staff_space", res.staff_space or 16))
        dets, gts = [], []
        for k in v["staves"]:
            st = gt_staff["staves"][k - 1]
            yc = float(np.mean([p[1] for p in st["lines"][2]]))
            # the detected staff closest to the tagged one
            best = min(res.staves, key=lambda s: abs(np.mean([p[1] for p in s.lines[2]]) - yc))
            top = min(p[1] for p in st["lines"][0]) - 4 * S
            bot = max(p[1] for p in st["lines"][4]) + 4 * S
            mine = [s for s in v["symbols"] if top <= s["box"][1] + s["box"][3] / 2 <= bot]
            spans = spans_of(mine, S)
            strip = extract(g, best)
            t = time.time()
            raw = detector.run_strip(sess, strip.image, threshold)
            t_staff.append(time.time() - t)
            for c, score, x, y, w, h in raw:
                bx, by, bw, bh = strip.box_to_page((x, y, w, h))
                cx, cy = bx + bw / 2, by + bh / 2
                if top <= cy <= bot and any(a <= cx <= b for a, b in spans):
                    d = {"cls": detector.CLASSES[c], "score": score, "box": [bx, by, bw, bh]}
                    if rest_check and d["cls"].startswith("rest."):
                        detector.check_rest(g, best, d)
                    elif note_check and d["cls"] in detector.NOTE_CHECKED:
                        detector.check_note(g, best, d)
                    elif note_check and d["cls"] in ("note.semibrevis", "note.semibrevis.colored"):
                        detector.check_small_head(g, best, d)
                    dets.append(d)
            if note_check:
                # the same post-passes as detect_page: one note read twice is one note; a 'note' far
                # off the staff without a ledger line is none
                mine_d = [d for d in dets if "staff" not in d]
                for d in mine_d:
                    d["staff"] = 0
                keep = detector.drop_off_staff_notes(detector.drop_duplicate_notes(mine_d, g, [best]), g, [best])
                # the rest strokes and dots the model left out, and dots that are none (new ones only inside the tagged spans)
                keep = [d for d in find_dots(check_dots(find_square_heads(recover_rests(keep, g, [best]), g, [best]), g, [best]), g, [best])
                        if d in keep or (top <= d["box"][1] + d["box"][3] / 2 <= bot
                                         and any(a <= d["box"][0] + d["box"][2] / 2 <= b for a, b in spans))]
                for d in keep:
                    d["staff"] = k
                dets = [d for d in dets if d not in mine_d] + keep
            gts += mine
        p50, p30 = match(dets, gts, 0.5), match(dets, gts, 0.3)
        per_page[page] = {"tagged": len(gts), "detections": len(dets), "matched_iou50": len(p50),
                          "matched_iou30": len(p30)}
        tot["gt"] += len(gts)
        tot["det"] += len(dets)
        tot["m50"] += len(p50)
        tot["m30"] += len(p30)
        matched_gt = {gj: di for di, gj in p50}
        matched_det = {di: gj for di, gj in p50}
        # rests, unsure ones included: the model's class and the class after the shape check
        for key, pairs in (("iou50", p50), ("iou30", p30)):
            for di, gj in pairs:
                d, gt = dets[di], gts[gj]
                if gt["cls"].startswith("rest.") and d["cls"].startswith("rest."):
                    r = rests[key]
                    r["matched"] += 1
                    r["right_model"] += d.get("cls_model", d["cls"]) == gt["cls"]
                    r["right_checked"] += d["cls"] == gt["cls"]
                    r["changed"] += d.get("cls_model", d["cls"]) != d["cls"]
        for gj, gt in enumerate(gts):
            if not gt.get("unsure"):
                cls_gt[gt["cls"]] += 1
        for di, d in enumerate(dets):
            gj = matched_det.get(di)
            if gj is not None and gts[gj].get("unsure"):
                continue
            cls_det[d["cls"]] += 1
            if gj is not None:
                confusion[(gts[gj]["cls"], d["cls"])] += 1
                if gts[gj]["cls"] == d["cls"]:
                    cls_tp[d["cls"]] += 1
        if overlays:
            _overlay(g, gts, dets, p50, overlays / (Path(page).stem + ".png"))
    classes = sorted(set(cls_gt) | set(cls_det))
    per_class = {c: {"tagged": cls_gt[c], "detected": cls_det[c], "right": cls_tp[c],
                     "precision": round(cls_tp[c] / cls_det[c], 3) if cls_det[c] else None,
                     "recall": round(cls_tp[c] / cls_gt[c], 3) if cls_gt[c] else None} for c in classes}
    n_sure = sum(cls_gt.values())
    overall = {
        "split": split, "pages": len(pages), "tagged": tot["gt"], "detections": tot["det"],
        "detection_precision_iou50": round(tot["m50"] / tot["det"], 3) if tot["det"] else None,
        "detection_recall_iou50": round(tot["m50"] / tot["gt"], 3) if tot["gt"] else None,
        "detection_precision_iou30": round(tot["m30"] / tot["det"], 3) if tot["det"] else None,
        "detection_recall_iou30": round(tot["m30"] / tot["gt"], 3) if tot["gt"] else None,
        "class_accuracy_on_matched": round(sum(cls_tp.values()) / max(1, sum(confusion.values())), 3),
        "right_class_recall": round(sum(cls_tp.values()) / max(1, n_sure), 3),
        "seconds_per_staff_mean": round(float(np.mean(t_staff)), 3) if t_staff else None,
        "model": card.get("version"), "model_sha256": card.get("sha256"), "threshold": threshold,
        "rest_check": bool(rest_check), "rests_matched_incl_unsure": rests, "note_check": bool(note_check),
    }
    conf = sorted(([a, b, n] for (a, b), n in confusion.items() if a != b), key=lambda t: -t[2])
    return {"overall": overall, "per_page": per_page, "per_class": per_class, "confusions": conf}


def _overlay(g, gts, dets, pairs, path):
    import cv2
    c = cv2.cvtColor(g, cv2.COLOR_GRAY2BGR)
    mg = {gj for _, gj in pairs}
    md = {di for di, _ in pairs}
    for j, s in enumerate(gts):
        x, y, w, h = (int(round(v)) for v in s["box"])
        cv2.rectangle(c, (x, y), (x + w, y + h), (0, 160, 0) if j in mg else (0, 200, 255), 1)
    for i, d in enumerate(dets):
        x, y, w, h = (int(round(v)) for v in d["box"])
        col = (255, 0, 0) if i in md else (0, 0, 255)
        cv2.rectangle(c, (x - 1, y - 1), (x + w + 1, y + h + 1), col, 1)
        cv2.putText(c, d["cls"].split(".", 1)[-1][:6], (x, y - 2), 0, 0.3, col, 1)
    path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(path), c)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("model", type=Path)
    ap.add_argument("--split", default="eval", choices=["eval", "train", "all"])
    ap.add_argument("--json", type=Path)
    ap.add_argument("--overlays", type=Path)
    ap.add_argument("--threshold", type=float, default=0.3)
    ap.add_argument("--no-rest-check", action="store_true", help="score the model's own rest classes")
    ap.add_argument("--no-note-check", action="store_true", help="score the model's own minim/semiminim/fusa classes")
    a = ap.parse_args(argv)
    r = evaluate(a.model, a.split, a.overlays, a.threshold, rest_check=not a.no_rest_check,
                 note_check=not a.no_note_check)
    print(json.dumps(r["overall"], indent=1))
    for c, v in r["per_class"].items():
        print(f"  {c:26s} tagged {v['tagged']:3d}  detected {v['detected']:3d}  right {v['right']:3d}  "
              f"P {v['precision']}  R {v['recall']}")
    if a.json:
        a.json.write_text(json.dumps(r, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
