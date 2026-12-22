"""Compare the symbol-box detector and the whole-staff reader.

    python tools/symbols/benchmark_recognisers.py
    python tools/symbols/benchmark_recognisers.py --ctc-model PATH --real-dir DIR

Uses the pages and tags already in tests/fixtures/symbols (the same pages as
tools/symbols/eval_symbols.py). With ``--real-dir``, it also scores held-out
real staff strips (token error rate). It does not train and it does not
download anything. A detection matches a tagged symbol at IoU 0.5. Unsure
tags count for detection only.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from lodovico import layout  # noqa: E402
from lodovico.symbols import detector  # noqa: E402
from lodovico.symbols.classes import CLASSES  # noqa: E402
from lodovico.symbols.agnostic import token_for  # noqa: E402
from lodovico.symbols.ctc import load as load_ctc  # noqa: E402
from lodovico.symbols.ctc import read_strip  # noqa: E402
from lodovico.symbols.strips import extract  # noqa: E402

FIX = ROOT / "tests" / "fixtures"


def iou(a, b) -> float:
    return detector._iou(a, b)


def score(dets, gts, thr=0.5) -> dict:
    used, pairs = set(), []
    for di in sorted(range(len(dets)), key=lambda i: -float(dets[i].get("score", 0))):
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
    sure = [g for g in gts if not g.get("unsure")]
    right = sum(1 for di, gj in pairs if not gts[gj].get("unsure") and dets[di]["cls"] == gts[gj]["cls"])
    return {"tagged": len(gts), "sure": len(sure), "detections": len(dets),
            "matched": len(pairs), "right_class": right}


def _mid_y(staff) -> float:
    lines = staff.lines if hasattr(staff, "lines") else staff["lines"]
    return float(np.mean([p[1] for p in lines[2]]))


def _token_error(want, got) -> tuple[int, int]:
    n, m = len(want), len(got)
    dp = list(range(m + 1))
    for i, a in enumerate(want, 1):
        prev, dp[0] = dp[0], i
        for j, b in enumerate(got, 1):
            cur = dp[j]
            dp[j] = prev if a == b else 1 + min(prev, dp[j], dp[j - 1])
            prev = cur
    return dp[m], max(n, m, 1)


def _real_scores(ctc_sess, real_dir: Path) -> dict:
    """Token accuracy and error rate on the held-out real strips."""
    index = json.loads((real_dir / "INDEX.json").read_text(encoding="utf-8"))
    err = den = right = total = n = 0
    for rec in index.get("items") or []:
        if rec.get("split") != "val":
            continue
        path = real_dir / rec["file"]
        if not path.is_file():
            continue
        img = np.asarray(Image.open(path).convert("L"))
        want = list(rec.get("tokens") or [])
        pred = read_strip(ctc_sess, img, floor=0.05)
        got = [token_for(d["cls"], d.get("pos")) for d in pred]
        got = [t for t in got if t]
        e, d = _token_error(want, got)
        err += e
        den += d
        total += max(len(want), len(got), 1)
        right += sum(a == b for a, b in zip(want, got))
        n += 1
    return {"staves": n, "token_accuracy": round(right / total, 4) if total else None,
            "token_error_rate": round(err / den, 4) if den else None}


def main() -> None:
    import argparse
    ap = argparse.ArgumentParser(description="Compare the two symbol readers")
    ap.add_argument("--ctc-model", type=Path, default=None)
    ap.add_argument("--real-dir", type=Path, default=None)
    args = ap.parse_args()
    data = json.loads((FIX / "symbols" / "symbols.json").read_text(encoding="utf-8"))
    split = json.loads((FIX / "symbols" / "SPLIT.json").read_text(encoding="utf-8"))
    det_sess, _ = detector.load()
    ctc_sess, card = load_ctc(args.ctc_model)
    rows = []
    for page in split["eval"] + split["train"]:
        v = data["pages"][page]
        gray = np.asarray(Image.open(FIX / page).convert("L"))
        res = layout.analyse(gray)
        gt = json.loads((FIX / "staffgt" / (Path(page).stem + ".json")).read_text(encoding="utf-8"))
        space = float(gt.get("staff_space") or getattr(res, "staff_space", None) or 16)
        det_boxes, ctc_boxes, gts = [], [], []
        td = tc = 0.0
        for k in v["staves"]:
            st = gt["staves"][k - 1]
            yc = float(np.mean([p[1] for p in st["lines"][2]]))
            best = min(res.staves, key=lambda s: abs(_mid_y(s) - yc))
            top = min(p[1] for p in st["lines"][0]) - 4 * space
            bot = max(p[1] for p in st["lines"][4]) + 4 * space
            gts.extend(s for s in v["symbols"] if top <= s["box"][1] + s["box"][3] / 2 <= bot)
            strip = extract(gray, best)
            t = time.perf_counter()
            for d in detector.run_strip(det_sess, strip.image, 0.3):
                c, sc, x, y, w, h = d
                det_boxes.append({"cls": CLASSES[c], "score": float(sc), "box": list(strip.box_to_page((x, y, w, h)))})
            td += time.perf_counter() - t
            t = time.perf_counter()
            for d in read_strip(ctc_sess, strip.image, floor=0.1):
                ctc_boxes.append({"cls": d["cls"], "score": d["score"], "box": list(strip.box_to_page(tuple(d["box"])))})
            tc += time.perf_counter() - t
        sd, sc = score(det_boxes, gts), score(ctc_boxes, gts)
        which = "eval" if page in split["eval"] else "train"
        rows.append({"page": page, "split": which, "detector_s": round(td, 3), "staff_ctc_s": round(tc, 3),
                     "detector": sd, "staff_ctc": sc})
        print(f"{which:5} {page}: detector {sd['matched']}/{sd['tagged']} matched, {sd['right_class']} right; "
              f"staff-ctc {sc['matched']}/{sc['tagged']} matched, {sc['right_class']} right "
              f"({td:.2f}s / {tc:.2f}s)", flush=True)

    def tot(key, subset=None):
        use = [r for r in rows if subset is None or r["split"] == subset]
        return {k: int(sum(r[key][k] for r in use)) for k in ("tagged", "matched", "right_class", "detections", "sure")}
    summary = {"staff_ctc": card.get("version"), "clean_token_accuracy": card.get("clean_token_accuracy"),
               "pages": rows, "detector_all": tot("detector"), "staff_ctc_all": tot("staff_ctc"),
               "detector_eval": tot("detector", "eval"), "staff_ctc_eval": tot("staff_ctc", "eval")}
    if args.real_dir:
        summary["real_val"] = _real_scores(ctc_sess, args.real_dir)
        print("held-out real staves:", json.dumps(summary["real_val"]), flush=True)
    dest = ROOT / "stress-reports" / "benchmark-recognisers.json"
    dest.parent.mkdir(exist_ok=True)
    dest.write_text(json.dumps(summary, indent=1), encoding="utf-8")
    print(json.dumps({k: summary[k] for k in ("detector_eval", "staff_ctc_eval", "detector_all", "staff_ctc_all")},
                     indent=1))
    print(f"wrote {dest}")


if __name__ == "__main__":
    main()
