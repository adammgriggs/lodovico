"""Durations on a tagged page: from the hand-tagged symbols and from the symbol model's output.

    python tools/rhythm_page.py [PAGE] [--json OUT]

PAGE defaults to the Gabrieli 1597 eval page (onb/gabrieli_ss1597_c32.jpg). For each tagged
staff it reads the durations under the late16 profile and checks them against the evidence a
single part-book offers (there are no other voices to align with):

* the beat: in cut C the semibreve is the beat (2 minims); semibreves and dotted notes
  normally start on a beat, and runs of minims that start off the beat are syncopations;
* the count back: the final long of the piece starts on a breve (4 minims), so a staff that
  ends the piece can be placed on the grid from its end (Apel p. 112);
* unsure rests: each other reading of an unsure rest is tried, and the one that puts the
  most semibreves and dotted notes on the beat is reported.

It also reads the symbol model's symbols on the same staves and compares the durations.
"""
from __future__ import annotations

import argparse
import difflib
import itertools
import json
import sys
from fractions import Fraction as Fr
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from lodovico.rhythm import read_voice  # noqa: E402
from lodovico.rhythm.from_symbols import tokens_from_symbols  # noqa: E402

FIX = ROOT / "tests" / "fixtures"
REST_ALTS = {"rest.minima": ["rest.semiminima", "rest.semibrevis"], "rest.semiminima": ["rest.minima"], "rest.semibrevis": ["rest.minima", "rest.brevis"],
             "rest.brevis": ["rest.semibrevis", "rest.longa.imperfecta"]}


def staves_of(page: str):
    data = json.loads((FIX / "symbols" / "symbols.json").read_text(encoding="utf-8"))["pages"][page]
    gt = json.loads((FIX / "staffgt" / (Path(page).stem + ".json")).read_text(encoding="utf-8"))
    S = float(gt["staff_space"])
    out = []
    for k in data["staves"]:
        st = gt["staves"][k - 1]
        top = min(p[1] for p in st["lines"][0]) - 4 * S
        bot = max(p[1] for p in st["lines"][4]) + 4 * S
        syms = [s for s in data["symbols"] if top <= s["box"][1] + s["box"][3] / 2 <= bot]
        out.append((k, st, top, bot, syms))
    return out, S


def beat_report(entries, offset=Fr(0), beat=Fr(2)):
    """Positions on the beat grid: semibreves/dotted values and the long values off the beat."""
    on, off, offs, off_minim = 0, 0, [], []
    for e in entries:
        if e["minims"] is None or e["start"] is None or e["kind"] != "note":
            continue
        if e["minims"] >= 1 and (e["start"] + offset).denominator != 1:
            off_minim.append(e["index"])          # a minim or longer value off the minim grid
        if e["species"] in ("S", "B", "L") or e["minims"] in (Fr(3), Fr(3, 2)):
            if (e["start"] + offset) % beat == 0:
                on += 1
            else:
                off += 1
                offs.append(e["index"])
    return on, off, offs, off_minim


def read_staff(symbols, mens=None, ends_piece=False):
    toks, src, m = tokens_from_symbols(symbols)
    r = read_voice(toks, m or mens, open_end=True)
    total = sum((e["minims"] for e in r.entries if e["minims"] is not None), Fr(0))
    offset = Fr(0)
    if ends_piece:
        last = [e for e in r.entries if e["species"] == "L" and e["minims"] is not None]
        if last and last[-1]["start"] is not None:
            offset = (-last[-1]["start"]) % 4         # the final long starts on a breve
    return r, toks, src, m, total, offset, beat_report(r.entries, offset)


def evaluate(page="onb/gabrieli_ss1597_c32.jpg", model=True):
    staves, S = staves_of(page)
    rep = {"page": page, "profile": "late16", "staves": []}
    mens = None
    for n, (k, st, top, bot, syms) in enumerate(staves):
        ends = n == len(staves) - 1 and any(s["cls"] == "barLine" for s in syms)
        r, toks, src, m, total, offset, (on, off, offs, offm) = read_staff(syms, mens, ends)
        mens = mens or m
        row = {"staff": k, "symbols": len(syms), "tokens": len(toks), "mensuration": (m or mens or {}).get("sign"),
               "total_minims": str(total), "grid_from": "the final long (count back)" if ends else "the start of the piece" if n == 0 else "unknown",
               "grid_offset": str(offset), "long_values_on_beat": on, "long_values_off_beat": off,
               "values_off_minim_grid": len(offm),
               "durations": [None if e["minims"] is None else str(e["minims"]) for e in r.entries],
               "species": [e["species"] for e in r.entries],
               "flags": [f.to_dict() for f in r.flags if f.code != "NO_SIGN"]}
        # unsure rests: try the other readings
        unsure = [i for i, s in enumerate(syms) if s.get("unsure") and s["cls"] in REST_ALTS]
        tried = []
        if unsure and len(unsure) <= 6:
            for combo in itertools.product(*[[syms[i]["cls"]] + REST_ALTS[syms[i]["cls"]] for i in unsure]):
                alt = [dict(s) for s in syms]
                for i, c in zip(unsure, combo):
                    alt[i]["cls"] = c
                r2, *_rest, (on2, off2, _o, offm2) = read_staff(alt, mens, ends)
                changed = sum(c != syms[i]["cls"] for i, c in zip(unsure, combo))
                tried.append((len(offm2), off2, -on2, changed, combo))
            tried.sort()
            best = tried[0]
            tagged = [syms[i]["cls"] for i in unsure]
            row["unsure_rests"] = {"as_tagged": tagged, "best_by_beat": list(best[4]),
                                   "as_tagged_off_minim_grid": len(offm), "as_tagged_off_beat": off,
                                   "best_off_minim_grid": best[0], "best_off_beat": best[1],
                                   "agrees": list(best[4]) == tagged}
        row["off_grid_entries"] = sorted(set(offs) | set(offm))
        ver = _verified(page, k)
        if ver is not None:
            ok = {v["entry"] for v in ver.get("valid_syncopations", [])}
            row["verified_syncopations"] = sorted(ok & set(row["off_grid_entries"]))
            row["unexplained_off_grid"] = sorted(set(row["off_grid_entries"]) - ok)
            row["matches_verified"] = [(e["species"], e["minims"]) for e in ver["entries"]] == \
                list(zip(row["species"], row["durations"]))
        rep["staves"].append(row)
    if model:
        rep["model"] = _model_compare(page, staves, mens)
    return rep


def _verified(page, staff):
    """The owner-verified reading of a staff, if there is one (tests/fixtures/rhythm/)."""
    f = FIX / "rhythm" / (Path(page).stem.replace("gabrieli_ss1597_c32", "gabrieli_c32") + "_verified.json")
    if not f.is_file():
        return None
    v = json.loads(f.read_text(encoding="utf-8"))
    if v.get("page") != page:
        return None
    return next((s for s in v["staves"] if s["staff"] == staff), None)


def _model_compare(page, staves, mens):
    import numpy as np
    from PIL import Image

    from lodovico import layout
    from lodovico.symbols import detector
    from lodovico.symbols.strips import extract
    sess, card = detector.load()
    g = np.asarray(Image.open(FIX / page).convert("L"))
    res = layout.analyse(g)
    out = []
    for k, st, top, bot, syms in staves:
        yc = float(np.mean([p[1] for p in st["lines"][2]]))
        best = min(res.staves, key=lambda s: abs(np.mean([p[1] for p in s.lines[2]]) - yc))
        strip = extract(g, best)
        x0 = min(s["box"][0] for s in syms) - 10
        x1 = max(s["box"][0] + s["box"][2] for s in syms) + 10
        pred = []
        for c, score, x, y, w, h in detector.run_strip(sess, strip.image, card.get("threshold", 0.3)):
            bx, by, bw, bh = strip.box_to_page((x, y, w, h))
            if x0 <= bx + bw / 2 <= x1 and top <= by + bh / 2 <= bot:
                pred.append({"cls": detector.CLASSES[c], "box": [bx, by, bw, bh]})
        gt_r = read_staff(syms, mens)[0]
        pr_r = read_staff(pred, mens)[0]
        a = [(e["species"], str(e["minims"])) for e in gt_r.entries]
        b = [(e["species"], str(e["minims"])) for e in pr_r.entries]
        sm = difflib.SequenceMatcher(a=a, b=b, autojunk=False)
        same = sum(bl.size for bl in sm.get_matching_blocks())
        tot = lambda r: sum((e["minims"] for e in r.entries if e["minims"] is not None), Fr(0))
        out.append({"staff": k, "gt_values": len(a), "model_values": len(b), "same_in_sequence": same,
                    "share_of_gt": round(same / len(a), 3) if a else None,
                    "gt_total_minims": str(tot(gt_r)), "model_total_minims": str(tot(pr_r))})
    return {"model": card.get("version"), "staves": out}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("page", nargs="?", default="onb/gabrieli_ss1597_c32.jpg")
    ap.add_argument("--json", type=Path)
    ap.add_argument("--no-model", action="store_true")
    a = ap.parse_args(argv)
    rep = evaluate(a.page, model=not a.no_model)
    for s in rep["staves"]:
        print(f"staff {s['staff']}: {s['tokens']} tokens, {s['total_minims']} minims, grid from {s['grid_from']}; "
              f"long values on the beat {s['long_values_on_beat']}, off {s['long_values_off_beat']}, "
              f"off the minim grid {s['values_off_minim_grid']}; "
              f"flags {[f['code'] for f in s['flags']]}")
        if "matches_verified" in s:
            print(f"   owner-verified reading: {'same' if s['matches_verified'] else 'DIFFERENT'}; "
                  f"verified syncopations {len(s['verified_syncopations'])}, unexplained off-grid {len(s['unexplained_off_grid'])}")
        if "unsure_rests" in s:
            print("   unsure rests:", s["unsure_rests"])
    if "model" in rep:
        for s in rep["model"]["staves"]:
            print("   model staff", s)
    if a.json:
        a.json.write_text(json.dumps(rep, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
