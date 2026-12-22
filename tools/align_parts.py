"""Read every part page of a piece and align each voice with an edition's voice.

    python tools/align_parts.py EDITION.mscz PARTS.json --out DIR [--title T]

PARTS.json maps each edition staff name to its pages and staves, e.g.
    {"Altus": [["pg-001.jpg", [9]], ["pg-002.jpg", "all"]], ...}
(paths relative to the PARTS.json folder). Each page is read once with the full pipeline
(tools/read_parts.py); the staves of a voice are joined in order and aligned with the
edition voice (ties merged, rests rejoined). Writes DIR/align-<voice>.json, overlays
DIR/overlay-<page>.png and DIR/summary.json.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))
from read_parts import read_page  # noqa: E402
from lodovico.editions import read_edition, to_voice  # noqa: E402
from lodovico.editions.align import align  # noqa: E402

COLORS = {"agree": (40, 160, 40), "editorial_accidental": (0, 160, 230), "final_long_shortened": (0, 160, 230),
          "reading_only": (200, 0, 200)}


def voice_events(reads, spec, base):
    """The events of one voice in reading order, each with (page, staff index, symbol index)."""
    evs, refs = [], []
    for page, staves in spec:
        r = reads[page]
        for si, st in enumerate(r["voice"]["staves"]):
            if staves != "all" and st["n"] not in staves:
                continue
            for e in st["events"]:
                evs.append(e)
                refs.append((page, si, e.get("symbol")))
    return evs, refs


def overlay(page_path, r, marks, path, title):
    import cv2
    img = cv2.imread(str(page_path))
    for si, sym, cls, txt in marks:
        q = r["staves"][si]["symbols"][sym]
        x, y, w, h = (int(v) for v in q["box"])
        col = COLORS.get(cls, (0, 0, 230))
        cv2.rectangle(img, (x, y), (x + w, y + h), col, 2)
        if txt:
            cv2.putText(img, txt, (x - 4, y + h + 13), cv2.FONT_HERSHEY_SIMPLEX, 0.4, col, 1)
    cv2.rectangle(img, (0, 0), (img.shape[1], 26), (255, 255, 255), -1)
    cv2.putText(img, title, (6, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 0, 0), 1)
    cv2.imwrite(str(path), img)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("edition", type=Path)
    ap.add_argument("parts", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--title", default="Iubilemus singuli")
    ap.add_argument("--voices", nargs="*")
    a = ap.parse_args(argv)
    from lodovico.symbols import detector
    spec = json.loads(a.parts.read_text())
    base = a.parts.parent
    ed = read_edition(a.edition)
    names = {s["name"]: sid for sid, s in ed.staves.items()}
    sess, card = detector.load()
    a.out.mkdir(parents=True, exist_ok=True)
    reads = {}
    voices = a.voices or list(spec)
    for v in voices:
        for page, _ in spec[v]:
            if page not in reads:
                t = time.perf_counter()
                reads[page] = read_page(base / page, sess, card, a.title, v)
                reads[page]["wall"] = time.perf_counter() - t
    summary = {}
    marks = {}
    for v in voices:
        ev = to_voice(ed, staff=names[v], title=a.title)
        eds = ev["staves"][0]["events"]
        evs, refs = voice_events(reads, spec[v], base)
        al = align(evs, eds)
        for p in al["pairs"]:
            if p["reading"] is not None:
                page, si, sym = refs[p["reading"]]
                p["where"] = {"page": page, "staff": reads[page]["voice"]["staves"][si]["n"], "symbol": sym}
                txt = ""
                if p["class"] != "agree" and p["edition"] is not None:
                    b = eds[p["edition"]]
                    txt = f"{b.get('pname', 'r')}{b.get('oct', '')} {b.get('minims')}"
                if sym is not None:
                    marks.setdefault(page, []).append((si, sym, p["class"], txt))
        st = ev["stats"]
        summary[v] = {"pages": spec[v], "reading_events": al["reading_events"], "agreement": al["agreement"],
                      "counts": al["counts"], "edition_span": al["edition_span"],
                      "ligatures": al["ligature_counts"],
                      "edition": {k: st[k] for k in ("notes_out", "rests_out", "sa", "rpt", "untagged_accidentals",
                                                     "restatements", "printed_in_edition", "printed_on_sa",
                                                     "printed_on_rpt", "printed_untagged", "printed_restatements",
                                                     "ligatures", "ties_merged", "rest_runs_rejoined",
                                                     "other_texts")}}
        (a.out / f"align-{v}.json").write_text(json.dumps(al, indent=1, default=str) + "\n")
        print(f"{v}: {al['reading_events']} events, agreement {al['agreement']}, {al['counts']}", flush=True)
    for page, mk in marks.items():
        overlay(base / page, reads[page], mk, a.out / f"overlay-{Path(page).stem}.png",
                f"{Path(page).name}: green agree, orange editorial, red disagree (edition value shown), "
                f"purple not in edition")
    summary["_pages"] = {p: {"staves": r["n_staves"], "symbols": r["n_symbols"],
                             "times_s": {k: round(x, 3) for k, x in r["times"].items()}} for p, r in reads.items()}
    (a.out / "summary.json").write_text(json.dumps(summary, indent=1, default=str) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
