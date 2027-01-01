"""Align a private edition with our reading of its source page.

    python tools/align_edition.py EDITION.mscx [--page onb/gabrieli_ss1597_c32.jpg] [--title T]
                                   [--json OUT] [--png OUT] [--model]

Reads the edition (ties merged, rests rejoined), reads the tagged staves of the page
(rhythm late16 + pitch), aligns each staff against the edition, and prints the agreement
and every disagreement. With --model it also reads all staves of the page with the symbol
model and aligns the whole page.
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
from rhythm_page import FIX, staves_of  # noqa: E402
from lodovico import voice as V  # noqa: E402
from lodovico.editions import read_edition, to_voice  # noqa: E402
from lodovico.editions.align import align  # noqa: E402

DEFAULT_TITLE = "Iubilemus singuli"


def reading_staves(page, model=False):
    from PIL import Image
    g = np.asarray(Image.open(FIX / page).convert("L"))
    if not model:
        sts, S = staves_of(page)
        out = []
        for k, st, top, bot, syms in sts:
            def at(x, st=st):
                return [float(np.interp(x, *zip(*sorted(ln)))) for ln in st["lines"]]
            out.append({"n": k, "symbols": syms, "line_ys_at": at, "space": S})
        return out, g
    from lodovico import layout
    from lodovico.symbols import detector
    from lodovico.symbols.strips import _line, staff_geometry
    sess, card = detector.load()
    res = layout.analyse(g)
    dets = detector.detect_page(g, res.staves, sess, card.get("threshold", 0.3))
    out = []
    for si, st in enumerate(res.staves):
        syms = [d for d in dets if d["staff"] == si]
        def at(x, st=st):
            return [float(np.interp(x, *_line(st, i))) for i in range(5)]
        out.append({"n": si + 1, "symbols": syms, "line_ys_at": at, "space": staff_geometry(st)[2]})
    return out, g


def run(edition, page="onb/gabrieli_ss1597_c32.jpg", title=DEFAULT_TITLE, model=False):
    ed = read_edition(edition)
    ev = to_voice(ed, title=title)
    eds = ev["staves"][0]["events"]
    staves, g = reading_staves(page, model)
    voice = V.assemble(staves, gray=g)
    rep = {"edition": {"title": ev["title"], "title_in_file": ev["title_in_file"],
                       "movementTitle_in_file": ev["meta"].get("movementTitle"), "stats": ev["stats"],
                       "flags": ev["flags"]},
           "page": page, "reading": "model" if model else "tagged symbols", "staves": []}
    if model:
        allev = [e for s in voice["staves"] for e in s["events"]]
        a = align(allev, eds)
        rep["staves"].append({"staff": "all", **a})
    else:
        for s in voice["staves"]:
            a = align(s["events"], eds)
            rep["staves"].append({"staff": s["n"], **a})
    return rep, voice, ev, g


COLORS = {"agree": (40, 160, 40), "editorial_accidental": (0, 160, 230), "final_long_shortened": (0, 160, 230),
          "accidental": (0, 0, 230), "value": (0, 0, 230), "pitch": (0, 0, 230), "value_and_pitch": (0, 0, 230),
          "kind": (0, 0, 230), "reading_only": (200, 0, 200)}


def overlay(rep, voice, ev, page, path, model):
    """Boxes on the page: green = agrees with the edition, orange = editorial difference,
    red = disagreement, purple = not in the edition. Edition pitch/value written by each box."""
    import cv2
    img = cv2.imread(str(FIX / page))
    staves, _ = reading_staves(page, model)
    eds = ev["staves"][0]["events"]
    flat = [(si, e) for si, s in enumerate(voice["staves"]) for e in s["events"]]
    for srep in rep["staves"]:
        if srep["staff"] == "all":
            evs = flat
        else:
            si = [s["n"] for s in voice["staves"]].index(srep["staff"])
            evs = [(si, e) for e in voice["staves"][si]["events"]]
        for p in srep["pairs"]:
            if p["reading"] is None:
                continue
            si, e = evs[p["reading"]]
            q = staves[si]["symbols"][e["symbol"]]
            x, y, w, h = (int(v) for v in q["box"])
            col = COLORS.get(p["class"], (0, 0, 230))
            cv2.rectangle(img, (x, y), (x + w, y + h), col, 2)
            if p["class"] != "agree" and p["edition"] is not None:
                b = eds[p["edition"]]
                txt = (b.get("pname", "r") + str(b.get("oct", "")) + " " + str(b.get("minims")))
                cv2.putText(img, txt, (x - 4, y + h + 14), cv2.FONT_HERSHEY_SIMPLEX, 0.42, col, 1)
    c = rep["staves"][0]["counts"] if len(rep["staves"]) == 1 else {}
    title = (f"edition vs {'model' if model else 'tagged'} reading: green agree, orange editorial, red disagree "
             f"(edition value shown), purple not in edition; agreement {rep['staves'][0]['agreement']}" if c else
             "edition vs tagged reading (staves 1, 9)")
    cv2.rectangle(img, (0, 0), (img.shape[1], 30), (255, 255, 255), -1)
    cv2.putText(img, title, (8, 21), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 0), 1)
    cv2.imwrite(str(path), img)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("edition", type=Path)
    ap.add_argument("--page", default="onb/gabrieli_ss1597_c32.jpg")
    ap.add_argument("--title", default=DEFAULT_TITLE)
    ap.add_argument("--json", type=Path)
    ap.add_argument("--model", action="store_true")
    ap.add_argument("--png", type=Path, help="an overlay of the alignment on the page")
    a = ap.parse_args(argv)
    rep, voice, ev, g = run(a.edition, a.page, a.title, a.model)
    if a.png:
        overlay(rep, voice, ev, a.page, a.png, a.model)
    print(json.dumps(rep["edition"]["stats"]))
    for s in rep["staves"]:
        print(f"staff {s['staff']}: {s['reading_events']} events, edition measures {s['edition_span']}, "
              f"agreement {s['agreement']}, counts {s['counts']}")
        for p in s["pairs"]:
            if p["class"] not in ("agree",):
                print(f"   m{p.get('measure')}: {p['class']}{' (our reading unsure)' if p.get('unsure') else ''}: "
                      f"ours {p['reading_event']} | edition {p['edition_event']}")
    if a.json:
        a.json.write_text(json.dumps(rep, indent=1, default=str) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
