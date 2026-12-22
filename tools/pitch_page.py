"""Pitches on a tagged page (hand-tagged symbols), with a review image.

    python tools/pitch_page.py [PAGE] [--png OUT] [--json OUT]

For each tagged staff: the clef and its line, the key signature, each note's staff position
and pitch (with source accidentals, heeded by default), and the custos checked against the
first note of the next staff when that staff is tagged too.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))
from rhythm_page import FIX, read_staff, staves_of  # noqa: E402
from lodovico.pitch import read_staff_pitches  # noqa: E402

ACC_TXT = {"s": "#", "f": "b", "n": "n", None: ""}


def label(it):
    if "pname" not in it:
        return ""
    return f"{it['pname']}{ACC_TXT[it.get('accid_ges')]}{it['oct']}"


def evaluate(page="onb/gabrieli_ss1597_c32.jpg", settings=None):
    from PIL import Image
    g = np.asarray(Image.open(FIX / page).convert("L"))
    staves, S = staves_of(page)
    out = {"page": page, "staves": []}
    clef = sig = None
    for k, st, top, bot, syms in staves:
        def at(x, st=st):
            return [float(np.interp(x, *zip(*sorted(ln)))) for ln in st["lines"]]
        r = read_staff_pitches(syms, at, S, g, settings, clef=clef, signature=sig)
        clef, sig = r["clef"], r["signature"]
        out["staves"].append({"staff": k, "clef": r["clef"], "signature": {str(a): b for a, b in r["signature"].items()},
                              "flags": r["flags"], "items": r["items"], "_syms": syms, "_top": top, "_bot": bot, "_lines": st["lines"]})
    return out, g


def review_png(rep, g, path, title=""):
    import cv2
    img = cv2.imread(str(FIX / rep['page']))
    crops = []
    mens = None
    for n, s in enumerate(rep["staves"]):
        syms, t, b = s["_syms"], int(s["_top"]), int(s["_bot"])
        r, toks, src, m, total, off, _ = read_staff(syms, mens, n == len(rep["staves"]) - 1)
        mens = mens or m
        dur = {src[e["index"]]: e["minims"] for e in r.entries if e["index"] < len(src)}
        x0 = int(min(q["box"][0] for q in syms)) - 10
        x1 = int(max(q["box"][0] + q["box"][2] for q in syms)) + 10
        c = img[t:b, x0:x1].copy()
        c = cv2.copyMakeBorder(c, 0, 34, 0, 0, cv2.BORDER_CONSTANT, value=(255, 255, 255))
        for it in s["items"]:
            q = syms[it["symbol"]]
            x, y = int(q["box"][0] - x0), int(it["y"] - t)
            txt = label(it)
            col = (0, 0, 220) if it.get("unsure") else (0, 120, 0) if it.get("accid_ges") else (200, 90, 0)
            if txt:
                cv2.circle(c, (x + int(q["box"][2] / 2), y), 3, col, -1)
                cv2.putText(c, txt, (x - 2, c.shape[0] - 22), cv2.FONT_HERSHEY_SIMPLEX, 0.38, col, 1)
                d = dur.get(it["symbol"])
                if d is not None:
                    cv2.putText(c, str(d), (x, c.shape[0] - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.33, (90, 90, 90), 1)
            elif it.get("rest"):
                rc = (150, 0, 150)
                bx, by, bw, bh = (int(v) for v in q["box"])
                cv2.rectangle(c, (bx - x0, by - t), (bx - x0 + bw, by - t + bh), rc, 1)
                short = {"maxima": "Mx", "longa.perfecta": "L", "longa.imperfecta": "L", "brevis": "B",
                         "semibrevis": "S", "minima": "M", "semiminima": "Sm", "fusa": "F"}.get(it["rest"], "?")
                cv2.putText(c, "r" + short, (x - 2, c.shape[0] - 22), cv2.FONT_HERSHEY_SIMPLEX, 0.38, rc, 1)
                d = dur.get(it["symbol"])
                if d is not None:
                    cv2.putText(c, str(d), (x, c.shape[0] - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.33, rc, 1)
            elif it.get("clef"):
                cv2.putText(c, f"C{it['clef']['line']}", (x, c.shape[0] - 22), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (120, 0, 120), 1)
                ly = int(np.interp(q["box"][0] + q["box"][2] / 2, *zip(*sorted(s["_lines"][4 - (it["clef"]["line"] - 1)]))) - t)
                cv2.line(c, (x - 6, ly), (x + int(q["box"][2]) + 6, ly), (120, 0, 120), 2)
            elif it.get("custos"):
                cv2.putText(c, "cust " + it["custos"][:-1] + it["custos"][-1], (x - 10, c.shape[0] - 22),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.35, (120, 0, 120), 1)
            elif it.get("role"):
                cv2.putText(c, ("sig " if it["role"] == "signature" else "") + ACC_TXT[it["accid"]], (x, c.shape[0] - 22),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 120, 0), 1)
        cv2.putText(c, f"staff {s['staff']}: clef C on line {s['clef']['line'] if s['clef'] else '?'}; "
                       f"signature {s['signature'] or 'none'}; {title}", (5, 14), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 0, 0), 1)
        half = c.shape[1] // 2
        crops += [c[:, :half + 20], cv2.copyMakeBorder(c[:, half - 20:], 0, 0, 0, 0, cv2.BORDER_CONSTANT)]
    w = max(c.shape[1] for c in crops)
    out = np.vstack([cv2.copyMakeBorder(c, 0, 8, 0, w - c.shape[1], cv2.BORDER_CONSTANT, value=(255, 255, 255)) for c in crops])
    cv2.imwrite(str(path), cv2.resize(out, None, fx=2.0, fy=2.0, interpolation=cv2.INTER_CUBIC))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("page", nargs="?", default="onb/gabrieli_ss1597_c32.jpg")
    ap.add_argument("--png", type=Path)
    ap.add_argument("--json", type=Path)
    a = ap.parse_args(argv)
    rep, g = evaluate(a.page)
    for s in rep["staves"]:
        print(f"staff {s['staff']}: clef {s['clef']}, signature {s['signature']}, flags {[f['code'] for f in s['flags']]}")
        print("  ", " ".join(label(it) if "pname" in it else "r:" + it["rest"] for it in s["items"]
                             if "pname" in it or "rest" in it))
    if a.png:
        review_png(rep, g, a.png, "blue = pitch, green = altered, red = unsure, purple box = rest (r + value)")
    if a.json:
        clean = {"page": rep["page"], "staves": [{k: v for k, v in s.items() if not k.startswith("_")} for s in rep["staves"]]}
        a.json.write_text(json.dumps(clean, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
