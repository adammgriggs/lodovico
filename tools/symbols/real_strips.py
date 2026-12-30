"""Prepare images of staff strips from stored 16th- and 17th-century prints.

The page is left at its native size. Layout may look at a smaller copy to
find the five lines, but the strip itself is sampled from the full-resolution
page (lodovico.symbols.strips.extract). Whole pages are not shrunk before
that crop. The synthetic generator uses these same image helpers.

This module also keeps the older helpers for reading LilyPond transcriptions.
Only printed signs belong in a label: the LilyPond marker \\sa identifies a
printed accidental; \\ed, \\rpt and modern edition pictures are never labels.

Automatic division of a whole voice across several staves has been removed.
It guessed where one staff ended and the next began by counting detected
symbols. It also assumed that every C clef was C3 and every F clef was F3,
whichever staff line the clef was actually printed on. The resulting labels
put notes on the wrong staves and at the wrong heights. Prepare each real staff
individually, and convert the transcription of that staff with
tools/symbols/convert_transcription.py.

The scans, transcriptions and labels stay outside git. A validation staff is
never also used for training.
"""
from __future__ import annotations

import argparse
import re
import sys
from fractions import Fraction as Fr
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from lodovico import layout  # noqa: E402
from lodovico.editions.mensural import NAME, spell  # noqa: E402
from lodovico.symbols.agnostic import token_for  # noqa: E402


NOTE_OF = {
    "maxima": "note.maxima", "longa": "note.longa", "brevis": "note.brevis",
    "semibrevis": "note.semibrevis", "minima": "note.minima",
    "semiminima": "note.semiminima", "fusa": "note.fusa", "semifusa": "note.semifusa",
}
REST_OF = {
    "maxima": "rest.maxima", "longa": "rest.longa.imperfecta", "brevis": "rest.brevis",
    "semibrevis": "rest.semibrevis", "minima": "rest.minima",
    "semiminima": "rest.semiminima", "fusa": "rest.fusa",
}
LETTERS = "cdefgab"
# Diatonic steps from c0. Used to turn a pitch and a clef into a staff position.
STEP = {ch: i for i, ch in enumerate(LETTERS)}


def _diatonic(letter: str, octave: int) -> int:
    return int(octave) * 7 + STEP[letter.lower()]


def staff_pos(letter: str, octave: int, clef: tuple[str, int]) -> int:
    """Staff position of a pitch. Position 0 is the bottom line; 2 is the G line."""
    shape, line = clef
    # Clef line as a staff position: line 1 is the bottom line (pos 0).
    clef_pos = 2 * (int(line) - 1)
    if shape == "G":
        ref = _diatonic("g", 4)
    elif shape == "F":
        ref = _diatonic("f", 3)
    else:
        ref = _diatonic("c", 4)
    return int(clef_pos + (_diatonic(letter, octave) - ref))


def _gray(path: Path) -> np.ndarray:
    with Image.open(path) as im:
        return np.asarray(im.convert("L"))


def _staves(gray: np.ndarray):
    res = layout.analyse(gray, deadline_s=90.0)
    return list(res.staves)


def _events_to_tokens(events, clef, *, printed_accid_only: bool, minim_is: Fr) -> list[str]:
    """Turn edition events into agnostic tokens (shape and staff position)."""
    tokens: list[str] = []
    shape, line = clef
    tokens.append(token_for({"G": "clef.G", "F": "clef.F", "C": "clef.C"}[shape], 2 * (line - 1)))
    i = 0
    while i < len(events):
        e = events[i]
        if e.kind == "rest":
            dur = e.dur / minim_is
            name = NAME.get(dur, (None, False))[0]
            if e.measure_rest and dur >= 4:
                name = "brevis" if dur < 8 else "longa"
            cls = REST_OF.get(name or "", "rest.semibrevis")
            tok = token_for(cls, 4)
            if tok:
                tokens.append(tok)
            i += 1
            continue
        # merge ties of the same pitch
        chain = [e]
        while chain[-1].tie_next and i + len(chain) < len(events):
            nx = events[i + len(chain)]
            if nx.kind != "note" or nx.pitch != e.pitch:
                break
            chain.append(nx)
        total = sum((c.dur for c in chain), Fr(0)) / minim_is
        i += len(chain)
        name, dotted = NAME.get(total, (None, False))
        if name is None:
            name = NAME.get(chain[0].dur / minim_is, ("semibrevis", False))[0]
        letter, octave, alter = spell(e.pitch, e.tpc if e.tpc is not None else 14)
        pos = staff_pos(letter, octave, clef)
        tags = [t for t in (e.tags or []) if t]
        printed = False
        if printed_accid_only:
            printed = "\\sa" in tags
        else:
            # Only an accidental sign actually written in MuseScore is labelled.
            # A sharpened or flattened pitch may instead come from a key signature
            # or from an earlier accidental, and must not create a new printed sign.
            printed = bool(e.accid) and not any(t in ("\\ed", "\\rpt") for t in tags)
        if printed:
            acc = e.accid or ({1: "s", -1: "f", 0: "n", 2: "x", -2: "ff"}.get(alter))
            cls = {"s": "accid.sharp", "f": "accid.flat", "n": "accid.natural",
                   "x": "accid.sharp", "ff": "accid.flat"}.get(acc or "")
            if cls:
                tok = token_for(cls, pos)
                if tok:
                    tokens.append(tok)
        cls = NOTE_OF.get(name, "note.semibrevis")
        if e.color and cls in ("note.brevis", "note.semibrevis", "note.minima", "note.longa"):
            cls = cls + ".colored"
        tok = token_for(cls, pos)
        if tok:
            tokens.append(tok)
        if dotted:
            tok = token_for("dot", pos if pos % 2 else pos + 1)
            if tok:
                tokens.append(tok)
    return [t for t in tokens if t]


# ------------------------------------------------------------------ LilyPond (Hoc tegitur)

_LY_NOTE = re.compile(
    r"(?P<pitch>[a-g](?:is|es)?[,']*)(?P<dur>\\longa|\\breve|\\maxima|\d+\.*)?"
    r"|(?P<rest>r|R1)(?P<rdur>\*\d+|\\longa|\\breve|\d+)?"
    r"|(?P<sa>\\sa)|(?P<rpt>\\rpt)|(?P<ed>\\ed)"
)


def _ly_octave(pitch: str, prev: tuple[str, int] | None, relative: tuple[str, int]) -> tuple[str, int]:
    raw = pitch
    letter = raw[0]
    rest = raw[1:]
    acc = ""
    if rest.startswith("is"):
        acc, rest = "s", rest[2:]
    elif rest.startswith("es"):
        acc, rest = "f", rest[2:]
    marks = rest
    if prev is None:
        octave = relative[1]
        # relative start pitch already includes its octave marks
        base_letter, base_oct = relative
        # choose the octave that puts this letter closest to the relative start
        best = None
        for octv in range(base_oct - 1, base_oct + 2):
            dist = abs(_diatonic(letter, octv) - _diatonic(base_letter, base_oct))
            if best is None or dist < best[0]:
                best = (dist, octv)
        octave = best[1]
    else:
        prev_letter, prev_oct = prev
        best = None
        for octv in range(prev_oct - 1, prev_oct + 2):
            dist = abs(_diatonic(letter, octv) - _diatonic(prev_letter, prev_oct))
            if best is None or dist < best[0] or (dist == best[0] and octv == prev_oct):
                best = (dist, octv)
        octave = best[1]
    octave += marks.count("'") - marks.count(",")
    return letter, octave, acc


def parse_ly_voice(text: str, voice: str) -> list[dict]:
    """Read one Hoc tegitur voice. Only ``\\sa`` accidentals are marked printed."""
    m = re.search(rf"{voice}\s*=\s*\\relative\s+([a-g][,']*)\s*\{{", text)
    if not m:
        return []
    rel_raw = m.group(1)
    rel_letter = rel_raw[0]
    rel_oct = 3 + rel_raw.count("'") - rel_raw.count(",")
    start = m.end()
    # take until the matching closing brace of this voice
    depth, i = 1, start
    while i < len(text) and depth:
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
        i += 1
    body = text[start:i - 1]
    # Prefer the parts tag (what the print shows) over the modern score tag.
    body = re.sub(r"\\tag\s+#'score\s*\{(?:[^{}]|\{[^{}]*\})*\}", " ", body)
    body = re.sub(r"\\tag\s+#\'\(parts midi\)\s*\{", " ", body)
    body = body.replace("}", " ")
    events = []
    pending_sa = False
    prev = None
    last_dur = Fr(1)  # LilyPond default: quarter? In this file notes carry durations.
    # This transcription writes 1 = semibreve (whole), so the minim is the half note
    # in LilyPond counts: 1 -> 2 minims.
    dur_map = {"1": Fr(2), "2": Fr(1), "4": Fr(1, 2), "8": Fr(1, 4), "16": Fr(1, 8),
               "\\breve": Fr(4), "\\longa": Fr(8), "\\maxima": Fr(16)}
    pos = 0
    while pos < len(body):
        if body[pos] in " \t\n~|":
            pos += 1
            continue
        if body.startswith("\\sa", pos):
            pending_sa = True
            pos += 3
            continue
        if body.startswith("\\rpt", pos) or body.startswith("\\ed", pos):
            # Implied or editorial accidentals are not printed. Skip the tag;
            # the following note is kept without a written accidental.
            pos += 4 if body.startswith("\\rpt", pos) else 3
            continue
        if body.startswith("\\alternative", pos) or body.startswith("\\repeat", pos):
            # keep the notes inside; skip the command word
            pos += 1
            while pos < len(body) and body[pos] not in " {":
                pos += 1
            continue
        if body[pos] in "{}":
            pos += 1
            continue
        if body.startswith("R1", pos):
            pos += 2
            mult = 1
            if pos < len(body) and body[pos] == "*":
                pos += 1
                n = ""
                while pos < len(body) and body[pos].isdigit():
                    n += body[pos]
                    pos += 1
                mult = int(n or 1)
            for _ in range(mult):
                events.append({"kind": "rest", "minims": Fr(2), "printed": False})
            continue
        if body[pos] == "r":
            pos += 1
            d = last_dur
            if body.startswith("\\longa", pos):
                d, pos = Fr(8), pos + 6
            elif body.startswith("\\breve", pos):
                d, pos = Fr(4), pos + 6
            else:
                n = ""
                while pos < len(body) and (body[pos].isdigit() or body[pos] == "."):
                    n += body[pos]
                    pos += 1
                if n:
                    dots = n.count(".")
                    d = dur_map.get(n.replace(".", ""), last_dur)
                    if dots:
                        d = d * (2 - Fr(1, 2 ** dots))
                    last_dur = dur_map.get(n.replace(".", ""), last_dur)
            events.append({"kind": "rest", "minims": d, "printed": False})
            continue
        mnote = re.match(r"[a-g](?:is|es)?[,']*", body[pos:])
        if not mnote:
            pos += 1
            continue
        pitch = mnote.group(0)
        pos += len(pitch)
        letter, octave, acc = _ly_octave(pitch, prev, (rel_letter, rel_oct))
        prev = (letter, octave)
        d = last_dur
        dotted = False
        if body.startswith("\\longa", pos):
            d, pos = Fr(8), pos + 6
        elif body.startswith("\\breve", pos):
            d, pos = Fr(4), pos + 6
        elif body.startswith("\\maxima", pos):
            d, pos = Fr(16), pos + 7
        else:
            n = ""
            while pos < len(body) and (body[pos].isdigit() or body[pos] == "."):
                n += body[pos]
                pos += 1
            if n:
                dots = n.count(".")
                d = dur_map.get(n.replace(".", ""), last_dur)
                last_dur = d
                if dots:
                    dotted = True
                    d = d * (2 - Fr(1, 2 ** dots))
        events.append({"kind": "note", "letter": letter, "octave": octave, "acc": acc,
                       "minims": d, "dotted": dotted, "printed": pending_sa, "tie": False})
        pending_sa = False
        if pos < len(body) and body[pos] == "~":
            events[-1]["tie"] = True
            pos += 1
    # merge ties
    merged = []
    for ev in events:
        if (merged and ev["kind"] == "note" and merged[-1]["kind"] == "note" and merged[-1].get("tie")
                and merged[-1]["letter"] == ev["letter"] and merged[-1]["octave"] == ev["octave"]):
            merged[-1]["minims"] += ev["minims"]
            merged[-1]["tie"] = ev.get("tie", False)
            merged[-1]["printed"] = merged[-1]["printed"] or ev["printed"]
        else:
            merged.append(ev)
    return merged


def _ly_tokens(events: list[dict], clef: tuple[str, int]) -> list[str]:
    tokens = [token_for({"G": "clef.G", "F": "clef.F", "C": "clef.C"}[clef[0]], 2 * (clef[1] - 1))]
    name_of = {Fr(16): "maxima", Fr(8): "longa", Fr(4): "brevis", Fr(2): "semibrevis",
               Fr(1): "minima", Fr(1, 2): "semiminima", Fr(1, 4): "fusa", Fr(1, 8): "semifusa"}
    for ev in events:
        if ev["kind"] == "rest":
            name = name_of.get(ev["minims"], "semibrevis")
            tok = token_for(REST_OF.get(name, "rest.semibrevis"), 4)
            if tok:
                tokens.append(tok)
            continue
        pos = staff_pos(ev["letter"], ev["octave"], clef)
        if ev.get("printed") and ev.get("acc"):
            cls = {"s": "accid.sharp", "f": "accid.flat"}.get(ev["acc"])
            if cls:
                tok = token_for(cls, pos)
                if tok:
                    tokens.append(tok)
        # LilyPond writes the accidental in the pitch name (fis, bes). Without
        # \sa that spelling is the edition's sounding pitch, not a printed sign.
        dur = ev["minims"]
        dotted = False
        if dur not in name_of:
            # dotted value
            for base, name in name_of.items():
                if dur == base * Fr(3, 2):
                    dur, dotted = base, True
                    break
        name = name_of.get(dur, "semibrevis")
        tok = token_for(NOTE_OF.get(name, "note.semibrevis"), pos)
        if tok:
            tokens.append(tok)
        if dotted or ev.get("dotted"):
            tok = token_for("dot", pos if pos % 2 else pos + 1)
            if tok:
                tokens.append(tok)
    return [t for t in tokens if t]

# There is deliberately no command that divides a voice into labelled staves.
# Recreating such labels would put the same unreliable results back into training.
def main() -> None:
    """Stop without changing any files and explain how to label real staves."""
    p = argparse.ArgumentParser(description="Automatic labelling of real printed strips has been disabled")
    p.add_argument("--src", type=Path, help="formerly the folder of stored prints; no longer used")
    p.add_argument("--out", type=Path, default=Path("/tmp/lodovico-real-strips"))
    p.parse_args()
    p.error("automatic division and labelling of real prints is disabled because it produced "
            "incorrect staff boundaries and clefs. Prepare each staff separately and use "
            "tools/symbols/convert_transcription.py.")


if __name__ == "__main__":
    main()
