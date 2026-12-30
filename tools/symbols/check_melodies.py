#!/usr/bin/env python3
"""Check generated melodies against the melodic rules drawn from Zarlino.

    python tools/symbols/check_melodies.py FOLDER

The script reads META.json from a folder made by make_default_strips.py. For
each line it checks the range, every interval, the recovery after leaps, and
the approach to a cadence. It prints a summary and exits with an error if any
line breaks a rule. The generator uses the same check to discard and rewrite
a melody that breaks these rules.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import make_default_strips as m

LETTERS = "cdefgab"

def check(meta):
    """Return a line's problems, its number of steps and repeats, all moves, and its notes."""
    flats = meta["flats"]
    lo, hi = meta["range"]
    probs = []
    seq = []  # notes in order, with rest flags between
    notes = []
    pending_rest = False
    for p in meta["pitches"]:
        if "rest" in p:
            pending_rest = True
            continue
        notes.append({**p, "after_rest": pending_rest})
        pending_rest = False
    snd = []
    for n in notes:
        snd.append(m.sounding(n["dia"], n["alter"], flats))
    for n in notes:
        if not (lo - 1 <= n["dia"] <= hi + 1):
            probs.append(f"outside mode range: {LETTERS[n['dia']%7]}{n['dia']//7}")
        pos = n["dia"] - meta["ref"] + meta["cpos"]
        if not (-4 <= pos <= 12):
            probs.append(f"off staff {pos}")
    moves = []
    for i in range(1, len(notes)):
        a, b = notes[i-1], notes[i]
        ok, kind = m.interval_ok(a["dia"], snd[i-1], b["dia"], snd[i])
        d = b["dia"] - a["dia"]
        moves.append((kind, d, ok))
        if not ok:
            probs.append(f"forbidden move {kind} at note {i}: {LETTERS[a['dia']%7]}->{LETTERS[b['dia']%7]}")
        if b.get("lig") and a.get("lig") and d == 0:
            probs.append("repeated pitch inside ligature")
    # later conventions
    for i in range(1, len(moves)):
        k0, d0, _ = moves[i-1]
        k1, d1, _ = moves[i]
        if notes[i+1]["after_rest"] or notes[i]["after_rest"]:
            continue  # a rest breaks the phrase, so recovery is not required across it
        big = k0 in ("fourth", "fifth", "sixth", "octave")
        if big and d0 * d1 > 0:
            probs.append(f"leap not recovered at move {i}")
        if k0 == "sixth" and not (k1 == "step" and d1 < 0):
            probs.append(f"sixth not followed by downward step at move {i}")
        if abs(d0) >= 2 and abs(d1) >= 2 and d0 * d1 > 0:
            probs.append(f"two leaps same direction at move {i}")
    if meta["ends_cadence"] and meta["cad_target"] is not None and notes:
        last = notes[-1]
        if last["dia"] != meta["cad_target"]:
            probs.append("final note is not the cadence target")
        if len(notes) >= 2 and not notes[-1]["after_rest"] and not last.get("lig"):
            if abs(last["dia"] - notes[-2]["dia"]) != 1:
                probs.append("cadence not approached by step")
    steps = sum(1 for k, d, ok in moves if k in ("step", "repeat"))
    return probs, steps, len(moves), notes

def main():
    """Check every melody saved in a generated folder."""
    ap = argparse.ArgumentParser(description="Check the melodies of generated staff strips")
    ap.add_argument("folder", type=Path)
    folder = ap.parse_args().folder
    metas = json.loads((folder / "META.json").read_text(encoding="utf-8"))
    bad = 0
    steps = tot = 0
    reasons = {}
    for sid, meta in metas.items():
        probs, s, t, notes = check(meta)
        steps += s; tot += t
        if probs:
            bad += 1
            for p in probs:
                key = p.split(" at ")[0].split(":")[0]
                reasons[key] = reasons.get(key, 0) + 1
    print(json.dumps({"lines": len(metas), "lines_with_problems": bad, "reasons": reasons,
                      "step_share": round(steps / max(tot, 1), 3)}))
    raise SystemExit(1 if bad else 0)


if __name__ == "__main__":
    main()
