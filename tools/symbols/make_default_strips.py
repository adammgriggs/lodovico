#!/usr/bin/env python3
"""Make labelled synthetic staff strips in the default style by rendering mensural lines with LilyPond.

The house-style LilyPond template (mensural staff and voice, Petrucci note heads,
facsimile-like spacing) is copied for every line. Each line
is written as its own \\book so one LilyPond run produces many cropped PNGs.
Every PNG is then cut into a strip exactly the way the hand-checked real strips are
cut (real_strips._gray, real_strips._staves, lodovico.symbols.strips.extract),
and the label is the list of signs that were drawn, in reading order.

Unlike the first generator, the pitches are not random. Each line is a
melody in one of the church modes, written to follow Zarlino's rules for how a
single voice may move (see docs/DEFAULT_STYLE_MELODY.md),
plus a few later conventions that are marked as such in the code. The spacing
imitates a printed facsimile: real note values are written, and the spacing
settings give every note roughly the same room.

After composing a line, vary_stems chooses its stem directions to reflect the
different habits of old printers. Stem directions are not part of the labels.

Labels follow the rules used for the hand-checked real strips:
* only signs that are drawn are labelled;
* flats of a key signature at the start are not labelled;
* an inline accidental is labelled at its own staff position, before its note;
* the custos is not drawn (and would not be labelled);
* every rest is labelled at position 4, wherever it is drawn; a dot sits at the note's position when that
  is odd, otherwise one step above it.

Running it
----------
Rendering requires LilyPond 2.26, installed on the command path as lilypond or
named with --lilypond. The generator first composes each line, then chooses
stem directions and rest positions. LilyPond engraves the lines in batches and
reports where each sign lies. If signs overlap, the line is engraved again with
wider spacing. Finally each engraving is cut into a training strip, and INDEX.json
and META.json record its labels and details. Keep the output outside the repository.

    python tools/symbols/make_default_strips.py --out ../data/default-v1 --n 1800 --seed 5001
"""
from __future__ import annotations

import argparse
import json
import random
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools" / "symbols"))
sys.path.insert(0, str(ROOT / "src"))
import real_strips as rs  # noqa: E402
from lodovico.symbols.agnostic import token_for, parse_token  # noqa: E402
from lodovico.symbols.strips import extract  # noqa: E402

# The LilyPond program used for engraving. --lilypond can name another copy.
LP = "lilypond"

# Petrucci F clefs for the third, fourth and fifth staff lines.
# LilyPond's plain "petrucci-f" is the same as "petrucci-f4".
PETRUCCI_F = {3: "petrucci-f3", 4: "petrucci-f4", 5: "petrucci-f5"}

# Clef name -> (shape, line counted from the bottom). Even mix of all ten.
CLEFS = [("mensural-c1", "C", 1), ("mensural-c2", "C", 2), ("mensural-c3", "C", 3),
         ("mensural-c4", "C", 4), ("mensural-c5", "C", 5),
         ("mensural-f3", "F", 3), ("mensural-f4", "F", 4), ("mensural-f5", "F", 5),
         ("mensural-g1", "G", 1), ("mensural-g2", "G", 2)]

NOTE_DUR = {  # class -> LilyPond duration text
    "note.maxima": "\\maxima", "note.longa": "\\longa", "note.brevis": "\\breve",
    "note.semibrevis": "1", "note.minima": "2", "note.semiminima": "4", "note.fusa": "8",
}
REST_DUR = {"rest.longa.imperfecta": "r\\longa", "rest.brevis": "r\\breve", "rest.semibrevis": "r1", "rest.minima": "r2",
            "rest.semiminima": "r4", "rest.fusa": "r8"}
THREE_MARK = "\\once \\override Staff.TimeSignature.stencil = #three-stencil \\time 3/2"
MENSUR = [("2/2", "mensur.C.slash"), ("4/4", "mensur.C"), ("3/2", "mensur.O")]
LETTERS = "cdefgab"
SEMIS = [0, 2, 4, 5, 7, 9, 11]  # semitones of each letter above C
DUTCH_SHARP = {"c": "cis", "d": "dis", "e": "eis", "f": "fis", "g": "gis", "a": "ais", "b": "bis"}
DUTCH_FLAT = {"c": "ces", "d": "des", "e": "ees", "f": "fes", "g": "ges", "a": "aes", "b": "bes"}

# The modes the generator uses. Each is a final letter, whether the range is
# authentic (octave upward from the final) or plagal (fourth below to fifth
# above), the key signature (number of flats), and a readable name.
# Modes 7 and 8 on F are left out when there is no flat, because their fourth
# above the final (F to B) is a tritone.
MODES = []
for flats, finals in [(0, "cdega"), (1, "gcdfa"), (2, "cgf")]:
    for f in finals:
        for plagal in (False, True):
            MODES.append({"final": f, "plagal": plagal, "flats": flats})

MODE_NAMES = {  # (final, flats) -> name of the authentic mode; plagal adds "plagal"
    ("c", 0): "Ionian", ("d", 0): "Dorian", ("e", 0): "Phrygian", ("g", 0): "Mixolydian",
    ("a", 0): "Aeolian", ("g", 1): "Dorian", ("c", 1): "Mixolydian", ("d", 1): "Aeolian",
    ("f", 1): "Ionian", ("a", 1): "Phrygian", ("c", 2): "Dorian", ("g", 2): "Aeolian",
    ("f", 2): "Mixolydian",
}


def mode_name(m: dict) -> str:
    """Give a readable name to a mode."""
    base = MODE_NAMES.get((m["final"], m["flats"]), "?")
    return base + (" plagal" if m["plagal"] else "") + f" on {m['final'].upper()}"


def clef_pos_and_ref(shape: str, line: int) -> tuple[int, int]:
    """Return the staff position of a clef and the note that this clef places there."""
    ref = {"C": 4 * 7 + 0, "F": 3 * 7 + 3, "G": 4 * 7 + 4}[shape]
    return 2 * (line - 1), ref


def pitch_name(dia: int) -> tuple[str, int]:
    """Split a count of letter steps into a note letter and an octave."""
    return LETTERS[dia % 7], dia // 7


def ly_pitch(dia: int, alter: int) -> str:
    """Write a note in LilyPond's absolute notation."""
    letter, octave = pitch_name(dia)
    name = letter if alter == 0 else (DUTCH_SHARP[letter] if alter > 0 else DUTCH_FLAT[letter])
    if octave >= 3:
        return name + "'" * (octave - 3)
    return name + "," * (3 - octave)


def key_alter(dia: int, flats: int) -> int:
    """The alteration a key signature gives a letter: B flat with one flat, E flat too with two."""
    letter = LETTERS[dia % 7]
    if flats >= 1 and letter == "b":
        return -1
    if flats >= 2 and letter == "e":
        return -1
    return 0


def sounding(dia: int, alter: int | None, flats: int) -> int:
    """Pitch as a semitone number. alter is None when no accidental is printed."""
    a = key_alter(dia, flats) if alter is None else alter
    return 12 * (dia // 7) + SEMIS[dia % 7] + a


def weighted(rng: random.Random, pairs):
    """Choose one item, giving items with larger weights a greater chance."""
    tot = sum(w for _, w in pairs)
    x = rng.random() * tot
    for k, w in pairs:
        x -= w
        if x <= 0:
            return k
    return pairs[-1][0]


# ---------------------------------------------------------------- melody rules

def interval_ok(d1: int, s1: int, d2: int, s2: int) -> tuple[bool, str]:
    """Is the move from one note to the next allowed? Returns (allowed, kind).

    d is the diatonic number (one per staff step) and s the sounding semitone.
    Zarlino (Part III, ch. 46): steps, thirds, fourths, fifths, sixths and the
    octave are legitimate; the tritone and diminished fifth are not. Later
    convention adds: no chromatic semitone, no leap beyond the octave, and
    sixths only upward.
    """
    dd = d2 - d1
    ds = s2 - s1
    a_dd, a_ds = abs(dd), abs(ds)
    if dd == 0:
        return (ds == 0), ("repeat" if ds == 0 else "chromatic")
    if a_dd == 1:
        return (a_ds in (1, 2)), "step"
    if a_dd == 2:
        return (a_ds in (3, 4)), "third"
    if a_dd == 3:
        return (a_ds == 5), "fourth"
    if a_dd == 4:
        return (a_ds == 7), "fifth"
    if a_dd == 5:
        if a_ds in (8, 9) and dd > 0:
            return True, "sixth"
        return False, "sixth"
    if a_dd == 6:
        return False, "seventh"
    if a_dd == 7:
        return (a_ds == 12), "octave"
    return False, "wide"


class Melody:
    """Keeps the notes written so far and chooses the next pitch by the rules."""

    def __init__(self, rng, mode, shift, flats, lo_pos, hi_pos, to_pos):
        self.rng = rng
        self.flats = flats
        self.to_pos = to_pos
        fin = mode["final"]
        # diatonic number of the final in octave 3 or 4, moved by octaves (shift)
        base = 3 * 7 + LETTERS.index(fin)
        self.final = base + 7 * shift
        if mode["plagal"]:
            self.lo, self.hi = self.final - 3, self.final + 4
        else:
            self.lo, self.hi = self.final, self.final + 7
        # Zarlino lets a part go one note beyond its octave now and then.
        self.notes: list[dict] = []  # each: dia, alter (None if nothing printed), sounding
        self.fifth = self.final + 4
        self.third = self.final + 2

    def in_range(self, dia: int) -> bool:
        if not (self.lo - 1 <= dia <= self.hi + 1):
            return False
        p = self.to_pos(dia)
        return -3 <= p <= 11

    def cadence_degrees(self) -> list[int]:
        return [self.final, self.fifth, self.third]

    def last(self):
        return self.notes[-1] if self.notes else None

    def prev_move(self):
        """The last melodic move, as (direction, kind), or None."""
        if len(self.notes) < 2:
            return None
        a, b = self.notes[-2], self.notes[-1]
        ok, kind = interval_ok(a["dia"], a["sounding"], b["dia"], b["sounding"])
        d = b["dia"] - a["dia"]
        return (1 if d > 0 else -1 if d < 0 else 0), kind, abs(d)

    def candidates(self, allow_repeat=True, need_dir=None, max_kind=None):
        rng = self.rng
        last = self.last()
        out = []
        for dia in range(self.lo - 1, self.hi + 2):
            if not self.in_range(dia):
                continue
            s = sounding(dia, None, self.flats)
            if last is None:
                out.append((dia, s, "start", 1.0))
                continue
            ok, kind = interval_ok(last["dia"], last["sounding"], dia, s)
            if not ok:
                continue
            d = dia - last["dia"]
            direction = 1 if d > 0 else -1 if d < 0 else 0
            # later convention: after a leap of a fourth or more, turn back
            pm = self.prev_move()
            if pm and pm[1] in ("fourth", "fifth", "sixth", "octave") and direction == pm[0]:
                continue
            # later convention: no two leaps in a row in the same direction
            if pm and pm[2] >= 2 and abs(d) >= 2 and direction == pm[0]:
                continue
            # later convention: a sixth is followed by a downward step
            if pm and pm[1] == "sixth" and not (kind == "step" and direction < 0):
                continue
            if kind == "repeat":
                if not allow_repeat:
                    continue
                if pm and pm[1] in ("fourth", "fifth", "sixth", "octave"):
                    continue
                if len(self.notes) >= 2 and self.notes[-2]["dia"] == dia:
                    continue
            if need_dir is not None and direction != need_dir:
                continue
            w = {"step": 10.0, "third": 3.2, "fourth": 1.6, "fifth": 1.1, "sixth": 0.35,
                 "octave": 0.25, "repeat": 0.7}[kind]
            # notes one step beyond the octave are rare
            if dia < self.lo or dia > self.hi:
                w *= 0.25
            out.append((dia, s, kind, w))
        return out

    def choose(self, **kw):
        c = self.candidates(**kw)
        if not c:
            c = self.candidates(allow_repeat=True)
        if not c:
            # give up the recovery rules rather than fail: any legitimate interval in range
            last = self.last()
            for dia in range(self.lo - 1, self.hi + 2):
                if self.in_range(dia) and last is not None:
                    s = sounding(dia, None, self.flats)
                    ok, kind = interval_ok(last["dia"], last["sounding"], dia, s)
                    if ok and kind != "repeat":
                        c.append((dia, s, kind, 1.0))
        if not c:
            last = self.last()
            return last["dia"], last["sounding"]
        tot = sum(x[3] for x in c)
        r = self.rng.random() * tot
        for dia, s, kind, w in c:
            r -= w
            if r <= 0:
                return dia, s
        return c[-1][0], c[-1][1]

    def choose_step(self):
        c = [x for x in self.candidates() if x[2] == "step"]
        if not c:
            return self.choose()
        tot = sum(x[3] for x in c)
        r = self.rng.random() * tot
        for dia, s, kind, w in c:
            r -= w
            if r <= 0:
                return dia, s
        return c[-1][0], c[-1][1]

    def start(self, mid: bool):
        rng = self.rng
        if mid:
            pool = [d for d in range(self.lo, self.hi + 1) if self.in_range(d)]
        else:
            pool = [d for d in (self.final, self.fifth, self.final + 7) if self.in_range(d)]
            if self.final < self.lo:  # plagal: the lower final is below the range
                pass
        if not pool:
            pool = [d for d in range(self.lo, self.hi + 1) if self.in_range(d)]
        dia = rng.choice(pool)
        s = sounding(dia, None, self.flats)
        self.notes.append({"dia": dia, "alter": None, "sounding": s})
        return dia

    def step_below_is_tone(self, target: int) -> bool:
        below = target - 1
        return sounding(target, None, self.flats) - sounding(below, None, self.flats) == 2

    def last_move(self):
        """The move into the latest note, as (direction, kind, size), or None."""
        if len(self.notes) < 2:
            return None
        a, b = self.notes[-2], self.notes[-1]
        ok, kind = interval_ok(a["dia"], a["sounding"], b["dia"], b["sounding"])
        d = b["dia"] - a["dia"]
        return (1 if d > 0 else -1 if d < 0 else 0), kind, abs(d)

    def approach(self, target: int, frm: int | None, before_dia: int | None = None):
        """Penultimate note of a cadence: a step above the target, or a step below,
        sharpened when that step would otherwise be a whole tone.

        Returns (dia, alter), or None when no step into the target can be reached
        from the previous note without breaking a rule.
        """
        rng = self.rng
        options = []
        above = target + 1
        if self.lo - 1 <= above <= self.hi + 1:
            options.append((above, None, 3.0))
        below = target - 1
        if self.lo - 1 <= below <= self.hi + 1:
            if self.step_below_is_tone(target):
                options.append((below, 1, 2.0))  # leading note, sharpened
            else:
                options.append((below, None, 2.0))
        # keep only approaches that continue the line without a forbidden move,
        # that turn back by step if the previous move was a leap, and that lead
        # into the cadence note by a legitimate step
        good = []
        lm = self.last_move() if frm is not None else None
        for dia, alter, w in options:
            s = sounding(dia, alter, self.flats)
            if frm is not None:
                f = self.notes[frm]
                ok, kind = interval_ok(f["dia"], f["sounding"], dia, s)
                if not ok:
                    continue
                d = dia - f["dia"]
                direction = 1 if d > 0 else -1 if d < 0 else 0
                if lm and lm[1] in ("fourth", "fifth", "sixth", "octave") and direction == lm[0]:
                    continue
                if lm and lm[2] >= 2 and abs(d) >= 2 and direction == lm[0]:
                    continue
                if lm and lm[1] == "sixth" and not (kind == "step" and direction < 0):
                    continue
            st = sounding(target, None, self.flats)
            ok2, kind2 = interval_ok(dia, s, target, st)
            if not ok2:
                continue
            # if reaching the penultimate note was itself a leap, the step into the
            # cadence note must turn back the other way
            if frm is not None:
                d_in = dia - self.notes[frm]["dia"]
                d_out = target - dia
                if abs(d_in) >= 3 and d_in * d_out > 0:
                    continue
            good.append((dia, alter, w))
        if not good:
            return None
        tot = sum(o[2] for o in good)
        r = rng.random() * tot
        for dia, alter, w in good:
            r -= w
            if r <= 0:
                return dia, alter
        return good[-1][0], good[-1][1]


# ---------------------------------------------------------------- rhythm

def rhythm_plan(rng: random.Random, n: int, begins: bool, ends_cadence: bool) -> list[str]:
    """Choose note values for n notes, following Zarlino's remarks on beginnings
    (Part III, ch. 45) and putting longer notes at cadences."""
    vals = []
    for i in range(n):
        if i == 0 and begins:
            vals.append(rng.choices(["note.semibrevis", "note.brevis", "note.longa", "note.minima"],
                                    weights=[45, 30, 8, 17])[0])
            continue
        if i == 0:
            vals.append(rng.choices(["note.semibrevis", "note.minima", "note.semiminima", "note.brevis"],
                                    weights=[30, 40, 20, 10])[0])
            continue
        prev = vals[-1]
        if prev == "note.fusa":
            # fusas come in pairs; the second is filled in below
            pass
        choices = [("note.minima", 38), ("note.semiminima", 30), ("note.semibrevis", 18),
                   ("note.fusa", 16), ("note.brevis", 4)]  # more fusae were requested
        if prev == "note.semibrevis":
            # Zarlino: not two or more semiminims straight after a plain semibreve.
            choices = [("note.minima", 45), ("note.semibrevis", 25), ("note.semiminima", 12),
                       ("note.brevis", 6), ("note.fusa", 5)]
        vals.append(weighted(rng, choices))
    # fusas only as a stepwise pair that follows a minim or longer note
    for i, v in enumerate(vals):
        if v == "note.fusa":
            if i == 0 or vals[i - 1] in ("note.fusa",) or i + 1 >= n or vals[i + 1] == "note.fusa" \
                    or vals[i - 1] == "note.semiminima" and rng.random() < 0.5:
                vals[i] = "note.semiminima"
    # pair up: a fusa is followed by another fusa
    i = 0
    while i < n:
        if vals[i] == "note.fusa":
            if i + 1 < n and not (ends_cadence and i + 1 == n - 1):
                vals[i + 1] = "note.fusa"
                i += 2
                continue
            vals[i] = "note.semiminima"
        i += 1
    if ends_cadence:
        vals[-1] = rng.choices(["note.longa", "note.brevis", "note.semibrevis"], weights=[25, 35, 40])[0]
        if n >= 2 and vals[-2] == "note.fusa":
            vals[-2] = "note.semiminima"
            if n >= 3 and vals[-3] == "note.fusa":
                vals[-3] = "note.semiminima"
    return vals


# ---------------------------------------------------------------- metre

# Lengths in fusae. A breve is written as two semibreves (16 fusae) in every
# mensuration used here. In triple metre breves are grouped three semibreves
# apart, so a "breve boundary" is every 24 fusae there and every 16 otherwise.
FUSAE = {
    "note.longa": 32, "note.brevis": 16, "note.semibrevis": 8, "note.minima": 4,
    "note.semiminima": 2, "note.fusa": 1,
    "rest.longa.imperfecta": 32,
    "rest.brevis": 16, "rest.semibrevis": 8, "rest.minima": 4, "rest.semiminima": 2,
    "rest.fusa": 1,
}
SHORT = {"note.semiminima", "note.fusa", "rest.semiminima", "rest.fusa"}


def fusae(cls: str, dotted: bool = False) -> int:
    """Return the length of a note or rest counted in fusae, including its dot."""
    return FUSAE[cls] * 3 // 2 if dotted else FUSAE[cls]


def plan_metre(rng: random.Random, kinds: list[str], inner_rests: list[int], begins: bool,
               ends_cadence: bool, triple: bool, final_longa: bool):
    """Choose the value of every note and rest so the line follows its metre.

    The planner walks the events from left to right, keeping the running
    position counted in fusae from the start of the strip, which is a semibreve
    boundary. At each event it lists only the values the metre allows at that
    position, tries them in weighted random order, and moves on. If a later
    event finds nothing allowed, it goes back and changes an earlier choice.
    Rests and notes therefore share one timeline, and nothing is patched later.

    Rules kept:
    * a value up to a semibreve starts on its own grid, except a syncopated
      semibreve on a minim boundary (which must be brought back onto the
      semibreve grid within one more semibreve) and the minim that completes a
      dotted semibreve;
    * breves and longas start on a semibreve boundary, usually a breve boundary;
    * semiminims and fusae form runs that end on a minim boundary; fusae come in
      pairs or fours starting on a semiminim boundary;
    * a dotted note is followed by the shorter note that completes its beat;
    * short rests sit only inside a run of short notes, between short notes;
    * phrase rests are minim, semibreve, breve or longa rests. A longa rest is
      two breves of silence and starts only on a breve boundary (a perfect-breve
      boundary in triple metre); it is most common between phrases in duple metre;
    * cadence notes and a final longa start on a semibreve boundary.

    Returns (values, dots, kinds). An ordinary rest that could not legally
    stand where it fell becomes a note, so kinds may change.
    """
    kinds = list(kinds)
    n = len(kinds)
    breve_span = 24 if triple else 16
    phrase = set(b for b in inner_rests if 0 <= b < n)
    inner_cad = {b - 1 for b in phrase}
    phrase_start = {b + 1 for b in phrase}
    note_idx = [i for i, k in enumerate(kinds) if k == "note"]
    last_note = note_idx[-1]
    reserved_last = final_longa or ends_cadence

    # state = (pos, sync, owed, fusa_left, prev, need_short)
    #   sync: fusae still allowed before the semibreve grid must be regained, or None
    #   owed: value required next because the previous note was dotted, or None
    #   fusa_left: fusa events still required to finish the current fusa group
    #   prev: class of the previous event
    #   need_short: the previous event was a short rest, so this one must be a short note
    start = (0, None, None, 0, None, False)

    def on_breve(pos):
        return pos % breve_span == 0

    def options(i, st):
        pos, sync, owed, fusa_left, prev, need_short = st
        k = kinds[i]
        out = []
        is_last = i == last_note
        nxt = kinds[i + 1] if i + 1 < n else None
        can_dot = nxt == "note" and i + 1 != last_note and (i + 1) not in inner_cad

        def add(cls, dotted, w, group=0):
            if w > 0:
                out.append((cls, dotted, w, group))

        # partner owed by a dotted note: exactly that value, a note
        if owed is not None:
            if k == "note":
                add(owed, False, 1)
            return out

        # inside a fusa group: only fusae
        if fusa_left > 0:
            if is_last and (final_longa or ends_cadence):
                return out
            if k == "note":
                add("note.fusa", False, 1)
            elif k == "rest" and i not in phrase and prev == "note.fusa" and pos % 2 == 1 \
                    and nxt == "note" and i + 1 != last_note:
                add("rest.fusa", False, 1)
            return out

        if need_short and k != "note":
            return out

        in_short = (pos % 4 == 2)

        if k == "rest":
            if in_short:
                # short rests only inside a short run, between short notes
                if i not in phrase and prev in ("note.semiminima", "note.fusa") and nxt == "note" \
                        and i + 1 != last_note:
                    if prev == "note.fusa":
                        pass  # a rest after a finished fusa pair is not allowed
                    else:
                        add("rest.semiminima", False, 1)
                return out
            if pos % 4 != 0:
                return out
            if prev in ("note.fusa", "rest.fusa"):
                # a rest never follows a fusa unless it completes that fusa's beat
                return out
            add("rest.minima", False, 28)
            if pos % 8 == 0 and sync is None:
                add("rest.semibrevis", False, 45)
                if on_breve(pos) or triple:
                    add("rest.brevis", False, 13)
                # A longa rest starts a breve group. It usually separates phrases,
                # mostly in duple metre, but can also occur in triple metre.
                if on_breve(pos):
                    if i in phrase or i == 0:
                        w = 14 if triple else 65
                    else:
                        w = 2 if triple else 9
                    add("rest.longa.imperfecta", False, w)
            return out

        if k != "note":
            return out

        # ---- notes
        if is_last and final_longa:
            if pos % 8 == 0 and sync is None and not in_short:
                add("note.longa", False, 1)
            return out
        if (is_last and ends_cadence) or i in inner_cad:
            if pos % 8 == 0 and sync is None and not in_short:
                b = 4.0 if on_breve(pos) else 1.0
                if is_last and ends_cadence:
                    add("note.longa", False, 25 * b)
                add("note.brevis", False, 35 * b)
                add("note.semibrevis", False, 40 if (is_last and ends_cadence) else 65)
            return out

        if in_short or need_short:
            add("note.semiminima", False, 30)
            if can_dot:
                add("note.semiminima", True, 4)
            if prev != "note.fusa" or True:
                if not (reserved_last and i + 1 >= last_note):
                    add("note.fusa", False, 3, 2)
                if not (reserved_last and i + 3 >= last_note):
                    add("note.fusa", False, 1, 4)
            return out

        # on a minim boundary, outside any short run
        first = prev is None
        after_sb = prev in ("note.semibrevis", "rest.semibrevis")
        if first and begins:
            w_sb, w_br, w_lo, w_mi, w_sm, w_fu = 45, 30, 8, 17, 6, 1
        elif i in phrase_start:
            w_sb, w_br, w_lo, w_mi, w_sm, w_fu = 50, 15, 0, 35, 8, 1
        elif after_sb:
            w_sb, w_br, w_lo, w_mi, w_sm, w_fu = 25, 6, 0, 45, 12, 1.5
        else:
            w_sb, w_br, w_lo, w_mi, w_sm, w_fu = 18, 4, 0, 38, 30, 4
        if pos % 4 != 0:
            return out
        if pos % 8 == 0 and sync is None:
            b = 4.0 if on_breve(pos) else 1.0
            add("note.brevis", False, w_br * b)
            add("note.longa", False, w_lo * b)
            add("note.semibrevis", False, w_sb)
            if can_dot:
                add("note.semibrevis", True, w_sb * 0.25)
        elif pos % 8 == 4 and sync is None:
            add("note.semibrevis", False, w_sb * 0.30)
        add("note.minima", False, w_mi)
        if can_dot:
            add("note.minima", True, w_mi * 0.25)
        add("note.semiminima", False, w_sm)
        if can_dot:
            add("note.semiminima", True, w_sm * 0.12)
        if not (reserved_last and i + 1 >= last_note):
            add("note.fusa", False, w_fu * 0.75, 2)
        if not (reserved_last and i + 3 >= last_note):
            add("note.fusa", False, w_fu * 0.25, 4)
        return out

    def step(i, st, cls, dotted, group):
        pos, sync, owed, fusa_left, prev, need_short = st
        if need_short and cls not in ("note.semiminima", "note.fusa"):
            return None
        # a longer value may not interrupt a short run
        if cls not in SHORT and pos % 4 != 0 and owed is None:
            return None
        L = fusae(cls, dotted)
        new = pos + L
        # syncopation: count down the time left to regain the semibreve grid
        if sync is not None:
            if new % 8 == 0:
                sync = None
            else:
                sync -= L
                if sync < 0:
                    return None
        if cls in ("note.semibrevis", "rest.semibrevis") and not dotted and pos % 8 == 4 and owed is None:
            if sync is not None:
                return None
            sync = 8
        new_owed = None
        if dotted:
            new_owed = {"note.semibrevis": "note.minima", "note.minima": "note.semiminima",
                        "note.semiminima": "note.fusa"}[cls]
        new_fusa = fusa_left
        if cls in ("note.fusa", "rest.fusa"):
            if owed == "note.fusa":
                new_fusa = 0
            elif fusa_left > 0:
                new_fusa = fusa_left - 1
            else:
                if pos % 2:
                    return None
                new_fusa = group - 1
        new_need = cls in ("rest.semiminima", "rest.fusa")
        return (new, sync, new_owed, new_fusa, cls, new_need)

    values = [None] * n
    dots = [False] * n
    nodes = [0]

    def order(opts):
        opts = list(opts)
        res = []
        while opts:
            tot = sum(o[2] for o in opts)
            x = rng.random() * tot
            for j, o in enumerate(opts):
                x -= o[2]
                if x <= 0:
                    break
            res.append(opts.pop(j))
        return res

    def solve(i, st):
        nodes[0] += 1
        if nodes[0] > 40000:
            return False
        if i == n:
            pos, sync, owed, fusa_left, prev, need_short = st
            return owed is None and fusa_left == 0 and not need_short and pos % 4 == 0 and sync is None
        opts = options(i, st)
        converted = False
        if not opts and kinds[i] == "rest" and i not in phrase and st[2] is None:
            kinds[i] = "note"
            converted = True
            opts = options(i, st)
        for cls, dotted, w, group in order(opts):
            ns = step(i, st, cls, dotted, group)
            if ns is None:
                continue
            values[i] = cls
            dots[i] = dotted
            if solve(i + 1, ns):
                return True
        if converted:
            kinds[i] = "rest"
        values[i] = None
        return False

    if not solve(0, start):
        raise RuntimeError("metre planner failed")
    return values, dots, kinds


def _make_line(rng: random.Random, idx: int, ligatures: bool = False, n_events: int = 29) -> dict:
    """Invent one staff line: its LilyPond music and its label tokens."""
    clef_name, shape, line = CLEFS[idx % len(CLEFS)] if rng.random() < 0.9 else rng.choice(CLEFS)
    cpos, ref = clef_pos_and_ref(shape, line)
    if shape == "F":
        # Many old prints use the Petrucci shape of the F clef. Draw four
        # F-clef strips in five with that shape and keep the mensural shape for
        # the fifth. Both shapes mark the same note on the same staff line, so
        # the pitches and labels do not change. This choice has its own
        # repeatable random stream and leaves the other choices untouched.
        import hashlib
        crng = random.Random(int.from_bytes(hashlib.sha256(f"f-clef:{idx}".encode()).digest()[:8], "big"))
        if crng.random() < 0.80:
            clef_name = PETRUCCI_F[line]

    def to_pos(dia: int) -> int:
        return dia - ref + cpos

    # choose a mode and an octave placement that sits on this staff
    flats_pick = rng.choices([0, 1, 2], weights=[55, 35, 10])[0]
    pool = [m for m in MODES if m["flats"] == flats_pick]
    rng.shuffle(pool)
    mode, shift = None, 0
    for m in pool:
        for sh in (0, -1, 1, -2, 2):
            mm = Melody(rng, m, sh, m["flats"], -3, 11, to_pos)
            positions = [to_pos(d) for d in range(mm.lo, mm.hi + 1)]
            if min(positions) >= -3 and max(positions) <= 11 and \
                    sum(-2 <= p <= 10 for p in positions) >= 7:
                mode, shift = m, sh
                break
        if mode:
            break
    if mode is None:
        mode, shift = pool[0], 0
    flats = mode["flats"]
    mel = Melody(rng, mode, shift, flats, -3, 11, to_pos)

    tokens = [token_for("clef." + shape, cpos)]
    head = [f'\\clef "{clef_name}"']
    if flats == 1:
        head.append("\\key f \\major")
    elif flats == 2:
        head.append("\\key bes \\major")

    mens = None
    triple_form = None
    if rng.random() < 0.3:
        ts, mens = rng.choice(MENSUR)
        if mens == "mensur.O":
            # Triple metre is headed by O, by a bare 3, or by C followed by 3.
            triple_form = rng.choices(["O", "3", "C3"], weights=[40, 45, 15])[0]
        if triple_form == "3":
            head.append(THREE_MARK)
            tokens.append("proport.3")
        elif triple_form == "C3":
            head.append("\\once \\override Staff.TimeSignature.stencil = #c-and-three-stencil")
            head.append("\\time 4/4")
            tokens.append("mensur.C")
            tokens.append("proport.3")
        else:
            head.append(f"\\time {ts}")
            tokens.append(mens)
    else:
        head.append("\\omit Staff.TimeSignature")
    triple = mens == "mensur.O"
    if "proport.3" in tokens:
        # Use a separate repeatable choice so adding this variation does not
        # change the melody, rhythm or labels.
        import hashlib
        trng = random.Random(int.from_bytes(hashlib.sha256(f"three-shape:{idx}".encode()).digest()[:8], "big"))
        if trng.random() < 0.5:
            head = [h.replace("#three-stencil", "#three-stencil-b")
                     .replace("#c-and-three-stencil", "#c-and-three-stencil-b") for h in head]

    # events: notes, rests and ligatures; the caller chooses how many so the
    # finished strip has about the same width as a real printed strip
    begins = rng.random() < 0.6      # the strip starts at the beginning of a line or phrase
    ends_cadence = rng.random() < 0.72  # otherwise the strip is cut mid-phrase

    # plan the sequence of event kinds first
    kinds: list[str] = []
    lig_budget = rng.randint(1, 3) if ligatures else 0
    if begins and rng.random() < 0.15:
        kinds.append("rest")
    while len(kinds) < n_events:
        r = rng.random()
        if r < 0.11 and kinds and kinds[-1] != "rest":
            kinds.append("rest")
        elif lig_budget > 0 and r < 0.30 and len(kinds) < n_events - 2:
            lig_budget -= 1
            kinds.append("lig")
        else:
            kinds.append("note")
    if kinds[-1] != "note" and kinds[-1] != "lig":
        kinds[-1] = "note"
    if ends_cadence and kinds[-1] == "lig":
        kinds[-1] = "note"

    # Longer lines often contain two phrases, or three in the longest lines.
    # Each inner phrase ends with two plain notes (the approach and the cadence),
    # then a rest, then a plain note that begins the next phrase.
    inner_rests: list[int] = []
    if n_events >= 23 and rng.random() < 0.75:
        if n_events >= 38 and rng.random() < 0.5:
            inner_rests = [n_events // 3 + rng.randint(-2, 2),
                           2 * n_events // 3 + rng.randint(-2, 2)]
        else:
            inner_rests = [n_events // 2 + rng.randint(-3, 3)]
        for b in inner_rests:
            kinds[b - 2] = "note"
            kinds[b - 1] = "note"
            kinds[b] = "rest"
            kinds[b + 1] = "note"
        # Keep the closing cadence separate from any earlier phrase boundary.
        if ends_cadence:
            kinds[-2] = "note"
        # if moving notes removed every ligature, put one back where it does not
        # disturb a phrase boundary
        if ligatures and "lig" not in kinds:
            protected = {j for b in inner_rests for j in range(b - 3, b + 2)}
            protected.update({n_events - 1, n_events - 2, n_events - 3})
            for j in range(3, n_events - 3):
                if j not in protected and kinds[j] == "note":
                    kinds[j] = "lig"
                    break

    n_notes = sum(1 if k == "note" else 0 for k in kinds) + 0
    # rhythm is planned over note events only (ligature notes have their own values)
    note_slots = [i for i, k in enumerate(kinds) if k == "note"]
    # Choose the ending before planning the rhythm, so that a strip which will
    # close with a double bar can be planned to finish on a longa that starts
    # on a semibreve boundary.
    end = rng.choices([None, "barLine.double", "barLine", "repeat.sign"], weights=[45, 30, 12, 13])[0]
    values, dots, kinds = plan_metre(rng, kinds, inner_rests, begins and kinds[0] != "rest",
                                     ends_cadence, triple, end in ("barLine.double", "barLine"))
    # Sometimes a phrase's longa rest becomes a run of 2 to 9 longa rests, as in
    # a passage where the voice is silent for several breves. Runs are only made
    # in duple metre, where each longa rest (two breves) ends on the next breve
    # boundary. They are not placed at the very start of the strip, and never at
    # the end, so a double bar is still preceded by a note.
    if not triple:
        # This choice uses its own repeatable random stream, so adding runs
        # does not change the notes, accidentals or stems chosen afterwards.
        import hashlib
        run_rng = random.Random(int.from_bytes(hashlib.sha256(f"longa-run:{idx}".encode()).digest()[:8], "big"))
        phrase_slots = set(inner_rests)
        grown_kinds, grown_values, grown_dots = [], [], []
        moved = {}
        for i, k in enumerate(kinds):
            moved[i] = len(grown_kinds)
            grown_kinds.append(k)
            grown_values.append(values[i])
            grown_dots.append(dots[i])
            if (k == "rest" and values[i] == "rest.longa.imperfecta" and i in phrase_slots
                    and 0 < i < len(kinds) - 1 and run_rng.random() < 0.75):
                run = run_rng.choices([2, 3, 4, 5, 6, 7, 8, 9], weights=[24, 22, 18, 12, 8, 6, 5, 5])[0]
                for _ in range(run - 1):
                    grown_kinds.append("rest")
                    grown_values.append("rest.longa.imperfecta")
                    grown_dots.append(False)
        kinds, values, dots = grown_kinds, grown_values, grown_dots
        inner_rests = [moved[b] for b in inner_rests if b in moved]
    note_slots = [i for i, k in enumerate(kinds) if k == "note"]
    value_of = {i: v for i, v in enumerate(values)}
    dotted_of = {i: d for i, d in enumerate(dots)}

    music: list[str] = []
    stem_state = "up"
    pitches: list[dict] = []  # record for checking: one entry per drawn note
    started = False
    cad_target = None
    last_note_slot = note_slots[-1] if note_slots else None
    penult_slot = note_slots[-2] if len(note_slots) >= 2 else None

    def emit_note(dia, alter, cls, dotted, acc_cls, stem_ok=True, final=False):
        nonlocal stem_state, end
        pos = to_pos(dia)
        if stem_ok and rng.random() < 0.08:
            want = rng.choice(["up", "down"])
            if want != stem_state:
                music.append("\\stemDown" if want == "down" else "\\stemUp")
                stem_state = want
        if final:
            # Choose the ending now, before writing the last note. Originally
            # this choice came straight after the last note's stem choice, so
            # making it here keeps the same endings and the same later choices.
            end = choose_end()
            if end in ("barLine.double", "barLine"):
                # A strip that closes with a double bar always ends on a plain
                # longa, with no dot.
                weights = dict(WIDTH_SIGNS)
                original = weights.get(cls, 0.0) + (weights["dot"] if dotted else 0.0)
                width_change[0] = weights["note.longa"] - original
                cls = "note.longa"
                dotted = False
        txt = ly_pitch(dia, alter if alter is not None else 0) + ("!" if acc_cls else "") \
            + NOTE_DUR[cls] + ("." if dotted else "") + "*" + multiplier(cls, dotted)
        music.append(txt)
        if acc_cls:
            tokens.append(token_for(acc_cls, pos))
        tokens.append(token_for(cls, pos))
        if dotted:
            tokens.append(token_for("dot", pos if pos % 2 else pos + 1))
        return cls

    def choose_end():
        """Choose how the strip ends: open, a single bar, a double bar or a repeat."""
        return end  # chosen before the rhythm was planned; may be a single bar line

    width_change = [0.0]
    # choose cadence target
    if ends_cadence:
        degs = [d for d in mel.cadence_degrees() if mel.in_range(d)]
        if rng.random() < 0.6 and mel.final in degs:
            cad_target = mel.final
        elif degs:
            cad_target = rng.choice(degs)
        else:
            cad_target = mel.final

    pending_fusa_dir = None
    inner_cadences: dict[int, dict] = {b - 2: {"rest": b} for b in inner_rests}
    inner_pending: dict[int, int] = {}
    phrase_starts = {b + 1 for b in inner_rests}
    recorded_cadences: list[dict] = []

    for i, k in enumerate(kinds):
        if k == "rest":
            cls = value_of[i]  # chosen by the metre planner together with the notes
            music.append(REST_DUR[cls] + "*" + multiplier(cls))
            tokens.append(token_for(cls, 4))
            pitches.append({"rest": cls})
            continue

        if k == "lig":
            kk = rng.choice([2, 2, 3])
            lig_notes = []
            for j in range(kk):
                if not started:
                    dia = mel.start(mid=not begins)
                    started = True
                else:
                    dia, s = mel.choose(allow_repeat=False)
                    mel.notes.append({"dia": dia, "alter": None, "sounding": s})
                lig_notes.append(["note.brevis", dia])
            for j in range(kk):
                lig_notes[j][0] = rng.choice(["note.brevis", "note.brevis", "note.longa", "note.semibrevis"])
            # a semibrevis may be followed by a semibrevis, longa or maxima, but not by a brevis
            for j in range(1, kk):
                if lig_notes[j - 1][0] == "note.semibrevis" and lig_notes[j][0] == "note.brevis":
                    lig_notes[j][0] = rng.choice(["note.semibrevis", "note.longa"])
            # a final descending brevis needs a brevis-shaped note before it, unless the
            # ligature is just longa-brevis (drawn as a descending oblique without a stem)
            if kk == 3 and lig_notes[2][0] == "note.brevis" and lig_notes[2][1] < lig_notes[1][1] \
                    and lig_notes[1][0] == "note.longa":
                lig_notes[2][0] = "note.longa"
            if i == len(kinds) - 1:
                # The strip ends in a ligature: choose its ending before writing it.
                end = choose_end()
                if end in ("barLine.double", "barLine"):
                    weights = dict(WIDTH_SIGNS)
                    width_change[0] = weights["note.longa"] - weights.get(lig_notes[-1][0], 0.0)
                    lig_notes[-1][0] = "note.longa"
            music.append("\\[")
            tokens.append("lig.open")
            for cls, p_ in lig_notes:
                music.append(ly_pitch(p_, 0) + NOTE_DUR[cls])
                tokens.append(token_for(cls, to_pos(p_)))
                pitches.append({"dia": p_, "alter": None, "cls": cls, "lig": True})
            music.append("\\]")
            tokens.append("lig.close")
            continue

        cls = value_of[i]
        alter = None
        acc_cls = None
        if not started:
            dia = mel.start(mid=not begins)
            started = True
        elif i in inner_pending:
            # second note of an inner cadence: the note the phrase closes on
            dia = inner_pending[i]
            mel.notes.append({"dia": dia, "alter": None, "sounding": sounding(dia, None, flats)})
            recorded_cadences.append({"dia": dia, "pitch_index": len(pitches)})
        elif i in inner_cadences:
            # approach to an inner cadence, followed later by a rest and a new phrase
            degs = [d for d in mel.cadence_degrees() if mel.in_range(d)]
            rng.shuffle(degs)
            got = None
            for tgt in degs:
                got = mel.approach(tgt, len(mel.notes) - 1)
                if got is not None:
                    break
            if got is not None:
                dia, alter = got
                inner_pending[i + 1] = tgt
                if alter == 1:
                    acc_cls = "accid.sharp" if key_alter(dia, flats) == 0 else "accid.natural"
                mel.notes.append({"dia": dia, "alter": alter, "sounding": sounding(dia, alter, flats)})
            else:
                # no cadence is possible here; continue with an ordinary allowed move
                dia, s_ = mel.choose()
                alter = None
                mel.notes.append({"dia": dia, "alter": None, "sounding": s_})
        elif i in phrase_starts:
            # a new phrase begins on one of the mode's main notes when that note
            # can be reached from the previous phrase without a forbidden move
            cands = mel.candidates()
            main_notes = [c for c in cands if c[0] in (mel.final, mel.fifth, mel.final + 7)]
            if main_notes:
                total = sum(c[3] for c in main_notes)
                x = rng.random() * total
                pick = main_notes[-1]
                for c in main_notes:
                    x -= c[3]
                    if x <= 0:
                        pick = c
                        break
                dia, s_ = pick[0], pick[1]
            else:
                dia, s_ = mel.choose()
            mel.notes.append({"dia": dia, "alter": None, "sounding": s_})
        elif ends_cadence and i == last_note_slot and cad_target is not None:
            dia = cad_target
            mel.notes.append({"dia": dia, "alter": None, "sounding": sounding(dia, None, flats)})
        elif ends_cadence and i == penult_slot and cad_target is not None and i > 0 \
                :
            frm = len(mel.notes) - 1
            got = None
            # try the chosen cadence note first, then the other regular cadence notes
            for tgt in [cad_target] + [d for d in mel.cadence_degrees() if d != cad_target and mel.in_range(d)]:
                got = mel.approach(tgt, frm)
                if got is not None:
                    cad_target = tgt
                    break
            if got is None:
                # no cadence fits here: end the line as a mid-phrase cut instead
                ends_cadence = False
                dia, s_ = mel.choose()
                alter = None
            else:
                dia, alter = got
            if alter == 1:
                acc_cls = "accid.sharp" if key_alter(dia, flats) == 0 else "accid.natural"
            mel.notes.append({"dia": dia, "alter": alter, "sounding": sounding(dia, alter, flats)})
        else:
            prev_is_fusa = i > 0 and value_of.get(i - 1) == "note.fusa" and kinds[i - 1] == "note"
            if cls == "note.fusa" and (prev_is_fusa or (
                    i + 1 < len(kinds) and value_of.get(i + 1) == "note.fusa")):
                # fusae move by step, both into the group and within it
                dia, s = mel.choose_step()
            else:
                dia, s = mel.choose()
            mel.notes.append({"dia": dia, "alter": None, "sounding": s})
            # occasional inline accidental away from cadences: a flat on B or E, or a
            # natural that cancels a flat of the signature, only when the result keeps
            # the neighbouring moves legitimate. Sharps are kept for leading notes.
            if rng.random() < 0.05 and cls not in ("note.fusa",):
                letter = LETTERS[dia % 7]
                cand = None
                if key_alter(dia, flats) == -1:
                    cand = (0, "accid.natural")
                elif letter in ("b", "e") and rng.random() < 0.7:
                    cand = (-1, "accid.flat")
                if cand is not None:
                    a2, ac = cand
                    s2 = sounding(dia, a2, flats)
                    ok = True
                    if len(mel.notes) >= 2:
                        p = mel.notes[-2]
                        ok = interval_ok(p["dia"], p["sounding"], dia, s2)[0]
                    if ok:
                        alter, acc_cls = a2, ac
                        mel.notes[-1]["alter"] = a2
                        mel.notes[-1]["sounding"] = s2
        dotted = dotted_of[i]
        cls = emit_note(dia, alter, cls, dotted, acc_cls, final=(i == len(kinds) - 1))
        pitches.append({"dia": dia, "alter": alter, "cls": cls, "lig": False,
                        "acc": acc_cls, "pos": to_pos(dia)})

    # The ending was chosen while writing the last note or ligature.
    if end == "barLine":
        music.append('\\bar "|"')
    elif end == "barLine.double":
        # Period prints draw a double bar as two thin lines of equal weight, never thin-thick.
        music.append('\\bar "||"')
    elif end == "repeat.sign":
        # Period prints draw the repeat as two thin lines with dots on both sides.
        # LilyPond's ":..:" is that shape; the overrides set the line weight and gap to match.
        music.append('\\once \\override Staff.BarLine.thick-thickness = #1.0 '
                     '\\once \\override Staff.BarLine.kern = #4 \\bar ":..:"')
    if end:
        tokens.append(end)
    # a little empty staff after the end, as in the real closing staves
    if rng.random() < 0.5:
        music.append("s1" + ("*2" if rng.random() < 0.5 else ""))
    elif end == "repeat.sign":
        # If the staff stopped right at a repeat, LilyPond would leave out the
        # dots on its right side. This short invisible pause gives those dots room.
        music.append("s4")

    size = rng.randint(16, 26)
    # print heaviness: light, normal or heavy, consistent within the line
    heavy = rng.choices(["light", "normal", "heavy"], weights=[25, 50, 25])[0]
    if heavy == "light":
        thick = round(rng.uniform(0.7, 1.0), 2)
        stem_th = round(rng.uniform(0.9, 1.2), 2)
        ledger = round(rng.uniform(0.6, 0.9), 2)
        bar_f = round(rng.uniform(0.7, 0.95), 2)
        head_fs = round(rng.uniform(-1.0, -0.2), 2)
    elif heavy == "heavy":
        thick = round(rng.uniform(1.4, 1.8), 2)
        stem_th = round(rng.uniform(1.6, 2.0), 2)
        ledger = round(rng.uniform(1.2, 1.6), 2)
        bar_f = round(rng.uniform(1.15, 1.5), 2)
        head_fs = round(rng.uniform(0.2, 1.0), 2)
    else:
        thick = round(rng.uniform(1.0, 1.4), 2)
        stem_th = round(rng.uniform(1.2, 1.6), 2)
        ledger = round(rng.uniform(0.9, 1.2), 2)
        bar_f = round(rng.uniform(0.95, 1.15), 2)
        head_fs = round(rng.uniform(-0.3, 0.3), 2)
    bar_hair = round(1.9 * bar_f, 2)
    bar_thick = round(6.0 * bar_f, 2)
    # These two draws no longer affect the spacing. They are kept so that the
    # random choices made for later lines stay exactly as they were before.
    inc = 0 if rng.random() < 0.7 else round(rng.uniform(0.1, 0.3), 2)
    short = round(rng.uniform(1.8, 2.6), 2)
    pnd = pick_spacing(idx)
    style = "mensural"
    body = " ".join(head) + " \\cadenzaOn { " + " ".join(music) + " }"
    ly = f"""\\book {{ #(ly:message "STRIPBEGIN {idx:05d}") \\bookOutputSuffix "{idx:05d}"
#(set-global-staff-size {size})
\\score {{
  \\new MensuralStaff {{
    \\new MensuralVoice {{
      <<
        \\omit Score.MetronomeMark
        \\set Staff.autoAccidentals = #'()
        \\set Staff.autoCautionaries = #'()
        {body}
      >>
    }}
  }}
  \\layout {{
    \\context {{ \\Score \\remove Custos_engraver
      proportionalNotationDuration = #{pnd} }}
    \\context {{ \\MensuralStaff
      \\override KeySignature.flat-positions = #'((-4 . 4))
      \\override Staff.TimeSignature.style = #'{style}
      \\override StaffSymbol.thickness = #{thick}
      \\override StaffSymbol.ledger-line-thickness = #'({ledger} . 0)
      \\override BarLine.hair-thickness = #{bar_hair}
      \\override BarLine.thick-thickness = #{bar_thick}
    }}
    \\context {{ \\MensuralVoice
      \\override NoteHead.style = #'petrucci
      \\override Flag.style = #'mensural
      \\override NoteHead.font-size = #{head_fs}
      \\override Stem.thickness = #{stem_th}
\\override Stem.neutral-direction = #up
    }}
  }}
}} }}
"""
    meta = {"clef": clef_name, "mode": mode_name(mode), "final": mode["final"], "plagal": mode["plagal"],
            "flats": flats, "shift": shift, "range": [mel.lo, mel.hi], "increment": inc, "shortest": short, "spacing_ratio": pnd,
            "begins": begins, "ends_cadence": ends_cadence, "cad_target": cad_target,
            "pitches": pitches, "events": n_events, "size": size, "heaviness": heavy,
            "staff_thickness": thick, "stem_thickness": stem_th, "ledger_thickness": ledger,
            "bar_factor": bar_f, "head_font_size": head_fs,
            "ref": ref, "cpos": cpos, "inner_cadences": recorded_cadences}
    return {"idx": idx, "ly": ly, "tokens": tokens, "clef": clef_name, "size": size, "meta": meta,
            "final_width_change": width_change[0]}


# Estimate of a cut strip's width in pixels, fitted to previously rendered strips.
# It lets the generator choose how many events to write before spending time
# rendering the line. Each entry below says how much width one sign or setting adds.
WIDTH_SIGNS = [
    ("note.maxima", 0.0), ("note.longa", 3.49), ("note.brevis", 3.06),
    ("note.semibrevis", 4.36), ("note.minima", 4.74), ("note.semiminima", 4.90),
    ("note.fusa", 5.13), ("rest.longa.imperfecta", -3.0), ("rest.brevis", -4.33), ("rest.semibrevis", -4.74),
    ("rest.minima", -5.15), ("rest.semiminima", -2.31), ("rest.fusa", -4.70),
    ("dot", 9.74), ("accid.sharp", 14.69), ("accid.flat", 11.21),
    ("accid.natural", 9.37), ("mensur.C", 18.03), ("mensur.C.slash", 19.16),
    ("mensur.O", 19.75), ("barLine", 4.75), ("barLine.double", 10.95),
    ("repeat.sign", 20.39), ("lig.open", 1.31),
]


def estimate_width(line: dict) -> float:
    """Estimate the engraved width of a line before asking LilyPond to draw it."""
    meta = line["meta"]
    from collections import Counter
    counts = Counter(t.split("@")[0] for t in line["tokens"])
    signs = sum(n for k, n in counts.items() if k.startswith(("note.", "rest.")))
    w = 67.26 + signs * (8.70 + 0.15 * meta["shortest"] + 2.74 * meta["increment"]
                         + 1.15 * meta["head_font_size"])
    w += sum(counts[k] * weight for k, weight in WIDTH_SIGNS)
    w += {0: 0.0, 1: 3.79, 2: 8.33}[meta["flats"]] - 0.03 * meta["size"]
    words = line["ly"].split()
    w += 1.58 * ("s1" in words) + 1.17 * ("s1*2" in words)
    w += 21.53 * counts["clef.C"] + 23.04 * counts["clef.F"] + 22.69 * counts["clef.G"]
    return w


def make_line(rng: random.Random, idx: int, ligatures: bool = False) -> dict:
    """Invent a staff line whose width resembles the hand-checked real strips.

    First choose a desired width. One line in ten is a short fragment, one in
    twenty is an especially long line, and the rest are ordinary full lines.
    Then compose a melody, estimate its width and correct the number of events
    until the estimate is close. A melody that breaks the melodic rules is
    discarded and composed again.
    """
    from check_melodies import check

    # In every hundred lines, ten are short fragments and five are extra long.
    # Their positions are shuffled so each clef receives a mix of lengths.
    block, pos = divmod(idx, 100)
    order = list(range(100))
    random.Random(9000 + block).shuffle(order)
    rank = order.index(pos)
    if rank < 10:
        kind, target, low, high = "short", rng.uniform(270, 380), 265, 385
    elif rank < 15:
        kind, target, low, high = "long", rng.uniform(625, 735), 610, 735
    else:
        kind = "full"
        target = min(575.0, max(470.0, rng.gauss(520, 28)))
        low, high = 465, 585
    n = int(round((target - 100) / 14.35))
    best = None
    for attempt in range(40):
        n = max(8, n)
        line = _make_line(rng, idx, ligatures, n)
        # Decide how many events to write as though the last note kept its
        # original value. Otherwise one changed final note could make the
        # generator try another melody, and every following strip would differ.
        width = estimate_width(line) - line["final_width_change"]
        problems = check(line["meta"])[0]
        if ligatures and "lig.open" not in line["tokens"]:
            problems.append("ligature set line has no ligature")
        if not problems:
            distance = abs(width - target)
            if best is None or distance < best[0]:
                best = (distance, line)
            if low <= width <= high and (distance <= 35 or attempt >= 5):
                best = (distance, line)
                break
        n += int(round((target - width) / 14.35))
    if best is None:
        raise RuntimeError(f"could not compose a valid melody for line {idx}")
    line = best[1]
    line["meta"]["length_kind"] = kind
    line["meta"]["estimated_width"] = round(estimate_width(line), 1)
    return vary_stems(line, idx, ligatures)


# Spacing after the house-style template. Every note and rest is written with a
# duration multiplier, so that its written length becomes one quarter note
# (a crotchet). LilyPond's proportional notation then gives every sign about
# the same room, and LilyPond itself still leaves room for accidentals, dots
# and rests. The multiplier is the quarter-note length divided by the sign's
# own length; a dot adds half as much again.
QUARTER_LENGTH = {  # class -> length in quarter notes
    "note.maxima": 32, "note.longa": 16, "note.brevis": 8, "note.semibrevis": 4,
    "note.minima": 2, "note.semiminima": 1, "note.fusa": 0.5,
    "rest.longa.imperfecta": 16,
    "rest.brevis": 8, "rest.semibrevis": 4, "rest.minima": 2, "rest.semiminima": 1,
    "rest.fusa": 0.5,
}


def multiplier(cls: str, dotted: bool = False) -> str:
    """The multiplier that turns this sign's length into one quarter note."""
    from fractions import Fraction
    length = Fraction(QUARTER_LENGTH[cls]).limit_denominator(8)
    if dotted:
        length *= Fraction(3, 2)
    m = 1 / length
    return str(m.numerator) if m.denominator == 1 else f"{m.numerator}/{m.denominator}"


# The spacing ratio written as proportionalNotationDuration, in sixteenths.
# SPACING_BEST is the value measured to be closest to the real prints; each
# strip picks a value within two sixteenths of it, with the best most common.
SPACING_BEST = 10
SPACING_WEIGHTS = {-2: 1, -1: 2, 0: 4, 1: 2, 2: 1}


def pick_spacing(idx: int) -> str:
    """Choose this strip's spacing ratio, repeatably, without touching the melody's random choices."""
    import hashlib
    key = f"spacing-ratio:{idx}".encode()
    srng = random.Random(int.from_bytes(hashlib.sha256(key).digest()[:8], "big"))
    offs = sorted(SPACING_WEIGHTS)
    off = srng.choices(offs, weights=[SPACING_WEIGHTS[o] for o in offs])[0]
    return f"{SPACING_BEST + off}/16"


def vary_stems(line: dict, idx: int, ligatures: bool) -> dict:
    """Give a finished line a stem convention like those of the old prints.

    This runs after the melody and its labels have been chosen. It uses its own
    repeatable random choices, so the original seed still produces exactly the
    same notes, positions and labels. Only the drawing instructions change.

    Stems follow the normal rule: notes below the middle line point up and
    notes above it point down. Only notes on the middle line vary, because
    printers differed there: each strip follows one habit, down (55%), up
    (30%), or either way note by note (15%).

    Joined notes (ligatures) keep their previous stem directions, because in
    a ligature the position of a stem can change which note value is meant.
    """
    import hashlib

    key = f"stem-variety:{int(ligatures)}:{idx}".encode()
    srng = random.Random(int.from_bytes(hashlib.sha256(key).digest()[:8], "big"))
    convention = srng.choices(["down", "up", "either"], weights=[55, 30, 15])[0]
    marker = "\\cadenzaOn { "
    before, body = line["ly"].split(marker, 1)
    music, after = body.split(" }", 1)
    pitches = iter(line["meta"]["pitches"])
    result = []
    old_direction = "up"
    current = None
    in_ligature = False
    stemmed = 0

    def set_direction(direction):
        """Write a direction only when it differs from the current one."""
        nonlocal current
        if current != direction:
            result.append("\\stemUp" if direction == "up" else "\\stemDown")
            current = direction

    for word in music.split():
        if word in ("\\stemUp", "\\stemDown"):
            old_direction = "up" if word == "\\stemUp" else "down"
            continue
        if word == "\\[":
            # Restore the direction this ligature had in the original line.
            in_ligature = True
            set_direction(old_direction)
            result.append(word)
            continue
        if word == "\\]":
            in_ligature = False
            result.append(word)
            continue
        # Notes begin with a letter from a to g, and rests begin with r.
        if word[0] in "abcdefgr":
            event = next(pitches)
            if "rest" not in event and not in_ligature and event["cls"] in (
                    "note.minima", "note.semiminima", "note.fusa", "note.longa"):
                pos = event["pos"]  # bottom line is 0; middle line is 4
                if pos < 4:
                    direction = "up"
                elif pos > 4:
                    direction = "down"
                elif convention == "either":
                    direction = srng.choice(["up", "down"])
                else:
                    direction = convention
                set_direction(direction)
                stemmed += 1
                event["stem"] = direction
        result.append(word)

    line["ly"] = before + marker + " ".join(result) + " }" + after
    line["meta"]["stem_convention"] = convention
    line["meta"]["stemmed_notes"] = stemmed
    return place_rests(line, idx)


def place_rests(line: dict, idx: int) -> dict:
    """Set each rest on the staff lines, near the melody around it.

    In old prints a rest is not always on the middle line. It sits higher or
    lower, close to the notes before and after it. This step runs after the
    melody and the stem directions are chosen. It uses its own repeatable
    random choices, so the notes and the labels stay exactly as they were.
    The label of a rest stays at position 4, because the reader is not asked
    to say how high a rest is drawn.

    The starting height of a rest is the average of the staff positions of the
    nearest note before it and the nearest note after it, rounded to a whole
    step. About three times in ten it is then moved one step up or down. Here
    the bottom line is 0 and the top line is 8.

    The rest is then placed on a staff line. LilyPond's staff-position counts
    half-spaces from the middle line: -4 is the bottom line, 0 the middle line
    and 4 the top line. Only even numbers are used. A semibreve rest hangs from
    the line above its number, a minim or shorter rest sits on its line, a breve
    rest fills the space above its line, and a longa rest fills the two spaces
    around its line. Longa rests use -2 to 2; all other rests use -4 to 2, so
    every rest stays within the staff. This matters because a minim rest and a
    semibreve rest look the same if they float at arbitrary heights: only their
    position against a staff line tells them apart.

    The rest keeps the duration multiplier written with it, so its horizontal
    spacing stays as LilyPond decides for every other sign.
    """
    import hashlib

    key = f"rest-placement:{idx}".encode()
    rng = random.Random(int.from_bytes(hashlib.sha256(key).digest()[:8], "big"))
    pitches = line["meta"]["pitches"]
    heights = []
    for i, ev in enumerate(pitches):
        if "rest" not in ev:
            continue
        prev = next((pitches[j]["pos"] for j in range(i - 1, -1, -1) if "rest" not in pitches[j]), None)
        nxt = next((pitches[j]["pos"] for j in range(i + 1, len(pitches)) if "rest" not in pitches[j]), None)
        if prev is not None and nxt is not None:
            avg = (prev + nxt) / 2
        elif prev is not None:
            avg = prev
        elif nxt is not None:
            avg = nxt
        else:
            avg = 4
        pos = int(avg + 0.5) if avg >= 0 else -int(-avg + 0.5)
        if rng.random() < 0.30:
            pos += rng.choice([-1, 1])
        # Rests must hang from or sit on a staff line, or be enclosed by lines,
        # otherwise a minim rest and a semibreve rest look the same. LilyPond's
        # staff-position counts half-spaces from the middle line, and an even
        # number puts the rest on a line. Each rest type has its own allowed
        # range so its whole shape stays inside the staff:
        # semibreve hangs from the line above its number, minim and smaller sit
        # on their line, a breve fills the space above its line, and a longa
        # fills the two spaces around its line.
        sp = pos - 4
        if sp % 2:
            sp += rng.choice([-1, 1])
        lo, hi = {"rest.longa": (-2, 2), "rest.brevis": (-4, 2)}.get(ev["rest"], (-4, 2))
        pos = max(lo, min(hi, sp)) + 4
        if ev["rest"] == "rest.longa.imperfecta":
            # Longa-rest heights follow the printed examples. A lone longa rest
            # is often in the middle, but it is also often one line higher or
            # one line lower. A run is written in pairs of equal height. The
            # first pair may start in the middle or one line away. Each later
            # pair moves by one line, and a pair that is already one line away
            # comes back toward the middle, so the run stays within one line of
            # the middle. A last odd rest takes the height of the next pair.
            j0 = i
            while j0 > 0 and pitches[j0 - 1].get("rest") == "rest.longa.imperfecta":
                j0 -= 1
            j1 = i
            while j1 + 1 < len(pitches) and pitches[j1 + 1].get("rest") == "rest.longa.imperfecta":
                j1 += 1
            if i == j0:
                hkey = f"longa-height:{idx}:{j0}".encode()
                hrng = random.Random(int.from_bytes(hashlib.sha256(hkey).digest()[:8], "big"))
                if j1 == j0:
                    heights_run = [hrng.choices([0, 2, -2], weights=[40, 30, 30])[0]]
                else:
                    n_pairs = (j1 - j0 + 2) // 2
                    h = hrng.choices([0, 2, -2], weights=[40, 25, 35])[0]
                    pair_h = [h]
                    for _ in range(n_pairs - 1):
                        if h == 0:
                            h = hrng.choice([2, -2])
                        else:
                            h = 0
                        pair_h.append(h)
                    heights_run = [pair_h[k // 2] for k in range(j1 - j0 + 1)]
                for k, hh in enumerate(heights_run):
                    pitches[j0 + k]["_longa_h"] = hh
            pos = 4 + ev["_longa_h"]
        ev["rest_pos"] = pos
        heights.append(pos)

    if not heights:
        return line
    marker = "\\cadenzaOn { "
    before, body = line["ly"].split(marker, 1)
    music, after = body.split(" }", 1)
    rest_iter = iter(heights)
    words = []
    for word in music.split():
        if word.split("*")[0] in REST_DUR.values():
            pos = next(rest_iter)
            dur = word[1:]  # drop the leading r, keep the duration and its multiplier
            word = f"\\once \\override Rest.staff-position = #{pos - 4} r" + dur
        words.append(word)
    line["ly"] = before + marker + " ".join(words) + " }" + after
    return line


# The collision check. LilyPond calls this for every note head, accidental,
# rest, dot and custos once the line has been laid out. It writes one line to
# the log giving the sign's left and right edges, and its bottom and top
# edges, measured in staff spaces from the start of the line. Python then reads those lines and looks for
# signs that overlap.
EXTENT_SCHEME = r"""
#(define (lodovico-report-extent grob)
  (let* ((sys (ly:grob-system grob))
         (x (ly:grob-relative-coordinate grob sys X))
         (e (ly:grob-extent grob grob X))
         (y (ly:grob-relative-coordinate grob sys Y))
         (f (ly:grob-extent grob grob Y))
         (ss (ly:staff-symbol-staff-space grob)))
    (if (and (pair? e) (pair? f) ss (> ss 0))
        (ly:message "EXTENT ~a ~a ~a ~a ~a"
          (assq-ref (ly:grob-property grob 'meta) 'name)
          (/ (+ x (car e)) ss) (/ (+ x (cdr e)) ss)
          (/ (+ y (car f)) ss) (/ (+ y (cdr f)) ss)))))
"""

THREE_SCHEME = r"""
% Triple-metre 3 traced from the printed digit in Phalese 1583.
% It has a flat top, an angular middle, a broader lower bowl and cut or
% tapered ends without rounded balls. The second form rises very slightly
% toward the right and is a little wider.
#(define three-path-a '(
        (moveto 0.000 1.500)
        (lineto 0.820 1.510)
        (curveto 0.920 1.510 0.940 1.450 0.900 1.360)
        (curveto 0.820 1.180 0.600 0.960 0.450 0.810)
        (curveto 0.770 0.770 0.990 0.610 0.990 0.390)
        (curveto 0.990 0.140 0.700 0.000 0.430 0.000)
        (curveto 0.280 0.000 0.150 0.040 0.070 0.130)
        (lineto 0.100 0.180)
        (curveto 0.230 0.100 0.380 0.090 0.510 0.150)
        (curveto 0.680 0.220 0.770 0.330 0.760 0.430)
        (curveto 0.750 0.580 0.560 0.670 0.350 0.690)
        (lineto 0.270 0.740)
        (curveto 0.450 0.930 0.660 1.160 0.720 1.320)
        (lineto 0.000 1.330)
        (closepath)))
#(define three-path-b '(
        (moveto 0.053 1.500)
        (lineto 0.938 1.510)
        (curveto 1.046 1.510 1.066 1.450 1.020 1.360)
        (curveto 0.927 1.180 0.682 0.960 0.514 0.810)
        (curveto 0.859 0.770 1.091 0.610 1.083 0.390)
        (curveto 1.074 0.140 0.756 0.000 0.464 0.000)
        (curveto 0.302 0.000 0.163 0.040 0.080 0.130)
        (lineto 0.114 0.180)
        (curveto 0.252 0.100 0.414 0.090 0.556 0.150)
        (curveto 0.742 0.220 0.843 0.330 0.836 0.430)
        (curveto 0.830 0.580 0.628 0.670 0.402 0.690)
        (lineto 0.318 0.740)
        (curveto 0.519 0.930 0.753 1.160 0.824 1.320)
        (lineto 0.047 1.330)
        (closepath)))
#(define (printed-three grob path)
  (let* ((mk (markup #:override '(filled . #t) #:path 0 path))
         (stil (grob-interpret-markup grob mk))
         (ext (ly:stencil-extent stil Y))
         (scale (/ 1.5 (interval-length ext)))
         (scaled (ly:stencil-scale stil scale scale)))
    (ly:stencil-translate-axis scaled
      (- -0.15 (interval-center (ly:stencil-extent scaled Y))) Y)))
#(define (three-stencil grob) (printed-three grob three-path-a))
#(define (three-stencil-b grob) (printed-three grob three-path-b))
% The same 3 placed just to the right of a mensural C.
#(define (c-and-three-stencil grob)
  (ly:stencil-combine-at-edge (ly:time-signature::print grob) X RIGHT (three-stencil grob) 0.8))
#(define (c-and-three-stencil-b grob)
  (ly:stencil-combine-at-edge (ly:time-signature::print grob) X RIGHT (three-stencil-b grob) 0.8))
"""

HEADER = r"""\version "2.26.0"
\paper { indent = 0 ragged-right = ##t line-width = 900\mm paper-width = 920\mm
         paper-height = 70\mm top-margin = 5\mm bottom-margin = 5\mm
         tagline = ##f }
""" + EXTENT_SCHEME + THREE_SCHEME + r"""\layout {
  \context { \Score
    \override NoteHead.after-line-breaking = #lodovico-report-extent
    \override Accidental.after-line-breaking = #lodovico-report-extent
    \override Rest.after-line-breaking = #lodovico-report-extent
    \override Dots.after-line-breaking = #lodovico-report-extent
    \override Custos.after-line-breaking = #lodovico-report-extent
  }
}
"""



# How much two signs may share the same horizontal stretch before the strip is
# rejected, in staff spaces. A dot is often printed beside the stem of the next
# note, at a different height; those pairs share up to about half a staff space
# and look fine, so the limit is set just above that. Notes printed on top of
# each other share most of a note head's width, about one staff space.
COLLISION_TOLERANCE = 0.5


def read_extents(log_text: str) -> dict:
    """Read the sign positions that LilyPond wrote to its log, strip by strip."""
    import re
    strips: dict[int, list] = {}
    cur = None
    for line in log_text.splitlines():
        m = re.search(r"STRIPBEGIN (\d+)", line)
        if m:
            cur = int(m.group(1))
            strips.setdefault(cur, [])
            continue
        m = re.search(r"EXTENT (\S+) (-?[\d.]+) (-?[\d.]+) (-?[\d.]+) (-?[\d.]+)", line)
        if m and cur is not None:
            strips[cur].append((m.group(1), float(m.group(2)), float(m.group(3))))
    return strips


def find_collisions(extents: list, tol: float = COLLISION_TOLERANCE) -> list:
    """Pairs of signs whose left-to-right ranges overlap by more than tol staff spaces."""
    es = sorted(extents, key=lambda e: e[1])
    bad = []
    for i in range(len(es)):
        for j in range(i + 1, len(es)):
            if es[j][1] >= es[i][2] - tol:
                break
            overlap = min(es[i][2], es[j][2]) - max(es[i][1], es[j][1])
            if overlap > tol:
                bad.append((es[i], es[j], round(overlap, 3)))
    return bad


def set_ratio(ly: str, sixteenths: int) -> str:
    """Rewrite a line's proportionalNotationDuration."""
    import re
    return re.sub(r"proportionalNotationDuration = #\d+/16",
                  f"proportionalNotationDuration = #{sixteenths}/16", ly)


def ratio_of(ly: str) -> int:
    """Read a line's spacing setting in sixteenths; a smaller value leaves more room."""
    import re
    return int(re.search(r"proportionalNotationDuration = #(\d+)/16", ly).group(1))

def render_batch(args):
    """Engrave one batch of lines and keep LilyPond's log for the overlap check."""
    src, outdir, res = args[:3]
    # Pass the chosen program with each job, because worker processes started
    # afresh do not see changes made to variables in the main process.
    lilypond = args[3] if len(args) > 3 else LP
    cmd = [lilypond, "-dresolution=%d" % res, "--png", "-dcrop", "-o", str(outdir / src.stem), str(src)]
    p = subprocess.run(cmd, capture_output=True, text=True)
    (outdir / (src.stem + ".log")).write_text(p.stderr, encoding="utf-8")
    return src.name, p.returncode, p.stderr[-500:]


def realism(img: np.ndarray, rng: random.Random) -> np.ndarray:
    """Mild ageing for about half the strips: grey paper, blur, noise, small tilt."""
    im = Image.fromarray(img)
    if rng.random() < 0.6:
        ang = rng.uniform(-1.2, 1.2)
        im = im.rotate(ang, resample=Image.BICUBIC, expand=True, fillcolor=255)
    if rng.random() < 0.6:
        im = im.filter(ImageFilter.GaussianBlur(rng.uniform(0.3, 0.9)))
    a = np.asarray(im).astype(np.float32)
    tint = rng.uniform(200, 245)
    a = tint - (255.0 - a) * (tint / 255.0) * rng.uniform(0.75, 1.0)
    if rng.random() < 0.7:
        a += np.random.normal(0, rng.uniform(2, 7), a.shape)
    return np.clip(a, 0, 255).astype(np.uint8)


def cut(args):
    """Find the single staff in an engraving and save it as a strip of the size the reader expects."""
    png, tokens, seed, do_real, outpng = args
    rng = random.Random(seed)
    try:
        g = rs._gray(Path(png))
    except Exception as e:
        return None, "read"
    # LilyPond's crop can leave the staff touching the image edge, which makes
    # the staff finder miss it; a white border avoids that.
    g = np.pad(g, 40, constant_values=255)
    if do_real:
        g = realism(g, rng)
    try:
        st = rs._staves(g)
    except Exception:
        return None, "analyse"
    if len(st) != 1:
        return None, f"staves={len(st)}"
    try:
        strip = extract(g, st[0])
    except Exception:
        return None, "extract"
    Image.fromarray(strip.image).save(outpng)
    h, w = strip.image.shape
    return (int(w), int(h)), None


def write_index(out: Path, items: list[dict], note: str):
    """Save the list of strips and labels, replacing the previous index only when the new one is complete."""
    summary = {"n": len(items), "train": len(items), "val": 0, "sources": ["lilypond"], "note": note}
    tmp = out / "INDEX.json.tmp"
    tmp.write_text(json.dumps({"summary": summary, "items": items}, indent=1), encoding="utf-8")
    tmp.replace(out / "INDEX.json")


def main():
    """Compose, engrave and save a folder of default-style strips."""
    global LP
    ap = argparse.ArgumentParser(description="Generate default-style staff strips with LilyPond 2.26")
    ap.add_argument("--out", type=Path, default=Path(tempfile.gettempdir()) / "lodovico-default-strips",
                    help="output folder, outside the repository")
    ap.add_argument("--lilypond", default="lilypond",
                    help="LilyPond 2.26 program or path to it (default: lilypond on the command path)")
    ap.add_argument("--n", type=int, default=1600)
    ap.add_argument("--start", type=int, default=0)
    ap.add_argument("--batch", type=int, default=40)
    ap.add_argument("--jobs", type=int, default=6)
    ap.add_argument("--seed", type=int, default=1234)
    ap.add_argument("--ligatures", action="store_true")
    # New strips are named default-00000, default-00001, and so on.
    # Older training sets may use other prefixes.
    # They remain readable because the saved indexes record each file by its own name.
    ap.add_argument("--prefix", default="default",
                    help="prefix for the names of newly generated strips")
    a = ap.parse_args()
    found_lp = shutil.which(a.lilypond)
    if not found_lp:
        ap.error(f"LilyPond 2.26 was not found: {a.lilypond}. Install it or pass --lilypond PATH.")
    LP = str(Path(found_lp).absolute())
    version = subprocess.run([LP, "--version"], capture_output=True, text=True)
    match = re.search(r"GNU LilyPond (\d+)\.(\d+)", version.stdout)
    if not match or (match.group(1), match.group(2)) != ("2", "26"):
        ap.error("this generator requires LilyPond 2.26; the exact reproduction uses LilyPond 2.26.0")
    if a.n < 1 or a.batch < 1 or a.jobs < 1 or a.start < 0:
        ap.error("--n, --batch and --jobs must be positive, and --start cannot be negative")
    out = a.out
    src = out / "src"
    png = out / "png"
    train = out / "train"
    for d in (src, png, train):
        d.mkdir(parents=True, exist_ok=True)
    rng = random.Random(a.seed)
    lines = [make_line(rng, i, a.ligatures) for i in range(a.start, a.start + a.n)]
    single = out / "ly"
    single.mkdir(parents=True, exist_ok=True)
    for c in lines:
        (single / f"{a.prefix}-{c['idx']:05d}.ly").write_text(HEADER + c["ly"], encoding="utf-8")
    srcs = []
    for b in range(0, len(lines), a.batch):
        chunk = lines[b:b + a.batch]
        p = src / f"{a.prefix}-{chunk[0]['idx']:05d}.ly"
        p.write_text(HEADER + "\n".join(c["ly"] for c in chunk), encoding="utf-8")
        srcs.append(p)
    import time
    t0 = time.time()

    def render_all(sources):
        logs = {}
        with ProcessPoolExecutor(a.jobs) as ex:
            for (name, rc, err), p in zip(ex.map(render_batch, [(p, png, 350, LP) for p in sources]), sources):
                if rc != 0:
                    print("render failed", name, err, flush=True)
                logs[p] = (png / (p.stem + ".log")).read_text(encoding="utf-8")
        found = {}
        for text in logs.values():
            found.update(read_extents(text))
        return found

    extents = render_all(srcs)
    # Collision check. A strip whose signs overlap is drawn again with wider
    # spacing: its proportionalNotationDuration is lowered by 1/16, which gives
    # every sign more room. The notes and the labels stay the same. Up to four
    # such retries are tried, and a strip that still collides is kept and named.
    collision_report = {"failed_first": [], "fixed": [], "still_failing": []}
    by_idx = {c["idx"]: c for c in lines}
    failing = sorted(i for i, c in by_idx.items() if find_collisions(extents.get(i, [])))
    collision_report["failed_first"] = failing
    for retry in range(4):
        if not failing:
            break
        redo = []
        for i in failing:
            c = by_idx[i]
            c["ly"] = set_ratio(c["ly"], max(4, ratio_of(c["ly"]) - 1))
            c["meta"]["spacing_ratio"] = f"{ratio_of(c['ly'])}/16"
            (single / f"{a.prefix}-{i:05d}.ly").write_text(HEADER + c["ly"], encoding="utf-8")
            redo.append(c)
        # each retried line is rendered on its own, so its log holds only that line
        redo_srcs = []
        for c in redo:
            p = src / f"{a.prefix}-redo-{c['idx']:05d}.ly"
            p.write_text(HEADER + c["ly"], encoding="utf-8")
            redo_srcs.append(p)
        extents.update(render_all(redo_srcs))
        failing = [i for i in failing if find_collisions(extents.get(i, []))]
    collision_report["still_failing"] = failing
    collision_report["fixed"] = [i for i in collision_report["failed_first"] if i not in failing]
    t1 = time.time()
    print(f"rendered {len(lines)} lines in {t1 - t0:.1f}s", flush=True)

    items = []
    dropped = {}
    jobs = []
    for c in lines:
        p = png / f"{a.prefix}-{c['idx'] // a.batch * a.batch:05d}-{c['idx']:05d}.cropped.png"
        jobs.append((c, p))
    tasks = []
    for c, p in jobs:
        sid = f"{a.prefix}-{c['idx']:05d}"
        tasks.append((str(p), c["tokens"], a.seed + c["idx"], False, str(train / f"{sid}.png")))
    with ProcessPoolExecutor(a.jobs) as ex:
        results = list(ex.map(cut, tasks, chunksize=4))
    for (c, p), (res, why) in zip(jobs, results):
        if res is None:
            dropped[why] = dropped.get(why, 0) + 1
            continue
        bad = [t for t in c["tokens"] if t is None or (not t.startswith("lig.") and parse_token(t) is None)]
        if bad:
            dropped["badtoken"] = dropped.get("badtoken", 0) + 1
            continue
        sid = f"{a.prefix}-{c['idx']:05d}"
        w, h = res
        items.append({"id": sid, "split": "train", "file": f"train/{sid}.png", "tokens": c["tokens"],
                      "width": w, "height": h, "heaviness": c["meta"]["heaviness"]})
    note = ("LilyPond 2.26.0 synthetic strips in the house-style mensural template. "
            "Strips and labels stay outside git.")
    if a.ligatures:
        note += " Ligatures are wrapped in the bare tokens lig.open and lig.close."
    write_index(out, items, note)
    # If this folder was aged before, replace its saved clean copies with the
    # newly cut strips. Otherwise ageing would bring back the previous images.
    clean = out / "train-clean"
    if clean.exists():
        for it in items:
            shutil.copy2(out / it["file"], clean / f"{it['id']}.png")
    # keep each line's mode, spacing and pitch record beside the index, for checking
    kept = {it["id"] for it in items}
    metas = {f"{a.prefix}-{c['idx']:05d}": c["meta"] for c in lines if f"{a.prefix}-{c['idx']:05d}" in kept}
    (out / "META.json").write_text(json.dumps(metas, indent=1), encoding="utf-8")
    t2 = time.time()
    print(json.dumps({"kept": len(items), "dropped": dropped, "render_s": round(t1 - t0, 1),
                      "cut_s": round(t2 - t1, 1), "collisions": collision_report}), flush=True)


if __name__ == "__main__":
    main()
