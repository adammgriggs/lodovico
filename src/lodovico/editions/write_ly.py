"""Write a LilyPond file from a voice reading.

This module is a translator. It asks ``meaning.from_voice`` what the signs say,
then writes that reading in the owner's mensural house style: original note
values, relative pitches, Petrucci note heads, and no modern bars unless the
source printed one.

The writer first decides the music tokens, then a separate layout step
chooses line breaks so the file reads like a hand-written edition.

The music is never buried inside ``\\score``. It is defined above the score as
a named variable, for example::

    music = \\relative c''
    {
      cis!4 d2
    }

The staff inside ``\\score`` only calls ``\\music``. A file with several voices
would use one clearly named variable per voice (``cantus``, ``altus``). Phase 1
writes one voice, so the variable is ``music``.

How a file is written:

1. Copy the voice so the caller's dictionary is left unchanged, and remember
   each note's sounding accidental before the meaning layer re-reads it.
2. Ask the meaning layer to fold dots, mark ligatures and decide clef changes.
3. Write pitches, durations, accidentals, rests, stems and other signs.
4. Put original staff breaks in a separate ``breaks`` variable, because a
   ``\\break`` inside the music would mix layout with the notes.
5. Fill the template and save the file without overwriting an existing one.
"""
from __future__ import annotations

import copy
import os
import re
import secrets
from dataclasses import dataclass, field
from fractions import Fraction as Fr
from pathlib import Path

from .. import errors as E
from ..fsio import check_path_text
from ..meaning import from_voice
from ..meaning.score import PieceMetadata, _signature_map
from .ly_layout import group_rest_overrides, layout_tokens
from .ly_template import (
    LyTemplate,
    default_template,
    render_template,
    template_defines_col,
    template_defines_sa,
    template_from_payload,
    voice_variable_name,
)

MAX_EVENTS = 50_000
MAX_WARNINGS = 50
LETTERS = "cdefgab"
STEPS = {"c": 0, "d": 2, "e": 4, "f": 5, "g": 7, "a": 9, "b": 11}
ALTER = {None: 0, "": 0, "n": 0, "s": 1, "f": -1, "x": 2, "ss": 2, "ff": -2}
FROM_ALTER = {0: "n", 1: "s", -1: "f", 2: "x", -2: "ff"}

# Written value -> (LilyPond duration, length in whole notes).
DUR = {
    "maxima": (r"\maxima", Fr(8)), "longa": (r"\longa", Fr(4)), "long": (r"\longa", Fr(4)),
    "brevis": (r"\breve", Fr(2)), "breve": (r"\breve", Fr(2)),
    "semibrevis": ("1", Fr(1)), "whole": ("1", Fr(1)),
    "minima": ("2", Fr(1, 2)), "half": ("2", Fr(1, 2)),
    "semiminima": ("4", Fr(1, 4)), "quarter": ("4", Fr(1, 4)),
    "fusa": ("8", Fr(1, 8)), "eighth": ("8", Fr(1, 8)),
    "semifusa": ("16", Fr(1, 16)), "16th": ("16", Fr(1, 16)),
}
MINIMS = {
    "maxima": Fr(16), "longa": Fr(8), "long": Fr(8), "brevis": Fr(4), "breve": Fr(4),
    "semibrevis": Fr(2), "whole": Fr(2), "minima": Fr(1), "half": Fr(1),
    "semiminima": Fr(1, 2), "quarter": Fr(1, 2), "fusa": Fr(1, 4), "eighth": Fr(1, 4),
    "semifusa": Fr(1, 8), "16th": Fr(1, 8),
}
STEM_DOWN_OK = {"minima", "semiminima", "fusa", "semifusa", "longa", "long", "maxima",
                "half", "quarter", "eighth", "16th"}
CLEF_LY = {
    ("C", 1): "mensural-c1", ("C", 2): "mensural-c2", ("C", 3): "mensural-c3",
    ("C", 4): "mensural-c4", ("C", 5): "mensural-c5",
    ("F", 3): "mensural-f3", ("F", 4): "mensural-f4", ("F", 5): "mensural-f5",
    ("G", 1): "mensural-g1", ("G", 2): "mensural-g",
}
# Fractions only choose the printed mensural glyph; they do not change note values.
MENSUR_TIME = {
    "C": "4/4", "C|": "2/2", "O": "3/2", "O|": "3/4",
    "C.": "6/4", "O.": "9/4", "Cr": "4/8", "Cr|": "2/4",
}
MENSUR_GLYPH = {
    "C": "timesig.mensural44", "C|": "timesig.mensural22", "O": "timesig.mensural32",
    "O|": "timesig.mensural34", "C.": "timesig.mensural64", "O.": "timesig.mensural94",
    "Cr": "timesig.mensural48", "Cr|": "timesig.mensural24",
}
FLAT_KEYS = {1: "f", 2: "bes", 3: "ees", 4: "aes", 5: "des", 6: "ges", 7: "ces"}
SHARP_KEYS = {1: "g", 2: "d", 3: "a", 4: "e", 5: "b", 6: "fis", 7: "cis"}
FLAT_ORDER = "beadgcf"
SHARP_ORDER = "fcgdaeb"
ACC_GLYPH = {"s": "accidentals.sharp", "f": "accidentals.flat", "n": "accidentals.natural",
             "x": "accidentals.doublesharp", "ss": "accidentals.doublesharp", "ff": "accidentals.flatflat"}
BAR_FORM = {
    None: r'\bar "|"', "": r'\bar "|"', "single": r'\bar "|"',
    "dbl": r'\bar "||"', "double": r'\bar "||"',
    "end": r'\bar "|."', "rptstart": r'\bar ".|:"', "rptend": r'\bar ":|."',
    "rptboth": r'\bar ":|:"',
}
FIGURES = {"3", "2", "3/2"}

HELPER_COL = r"""col = #(define-music-function (note) (ly:music?)
  #{ \once \override Voice.NoteHead.style = #'blackpetrucci $note #})"""
HELPER_FIGURE = r"""#(define (sign-with-figure glyph figure)
  (lambda (grob)
    (let* ((parts (append
                    (if glyph (list (make-musicglyph-markup glyph)) '())
                    (list (make-bold-markup (make-simple-markup figure)))))
           (st (ly:grob-interpret-markup grob (make-line-markup parts)))
           (y (ly:stencil-extent st Y)))
      (ly:stencil-translate-axis st (* -1/2 (+ (car y) (cdr y))) Y))))"""
HELPER_ACC = r"""#(define (printed-accidental glyph)
  (lambda (grob)
    (ly:font-get-glyph (ly:grob-default-font grob) glyph)))"""


@dataclass
class LyReport:
    """What was written, and anything that could not be represented."""
    path: str
    notes: int = 0
    rests: int = 0
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"path": self.path, "notes": self.notes, "rests": self.rests,
                "warnings": self.warnings[:MAX_WARNINGS]}


def dutch_name(letter: str, alter: int) -> str:
    """Dutch pitch name: cis, bes, ees, aes, cisis, aeses, and so on."""
    p = (letter or "c").lower()[:1]
    if p not in STEPS:
        raise E.UsageError(f"A note has an unknown pitch letter '{letter}'.")
    if alter == 0:
        return p
    if alter == 1:
        return p + "is"
    if alter == 2:
        return p + "isis"
    if alter == -1:
        return {"b": "bes", "e": "ees", "a": "aes"}.get(p, p + "es")
    if alter == -2:
        return {"a": "aeses", "b": "beses", "e": "eeses"}.get(p, p + "eses")
    raise E.UsageError(f"A note has an accidental Lodovico cannot write ({letter} {alter}).")


def absolute_pitch(letter: str, octave: int, alter: int) -> str:
    """Scientific pitch: octave 3 has no mark, middle C is c'."""
    name = dutch_name(letter, alter)
    if octave == 3:
        return name
    if octave > 3:
        return name + "'" * (octave - 3)
    return name + "," * (3 - octave)


def relative_pitch(letter: str, octave: int, alter: int, ref_letter: str, ref_octave: int) -> str:
    """Pitch written relative to the previous note, matching the LilyPond reader."""
    name = dutch_name(letter, alter)
    ref_step = int(ref_octave) * 7 + LETTERS.index(ref_letter)
    base = ref_step - (ref_step % 7) + LETTERS.index(letter)
    diff = base - ref_step
    if diff > 3:
        base -= 7
    elif diff < -3:
        base += 7
    target = int(octave) * 7 + LETTERS.index(letter)
    marks = (target - base) // 7
    if marks > 0:
        return name + "'" * marks
    if marks < 0:
        return name + "," * (-marks)
    return name


def _as_int(v, default=0) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def _warn(report: LyReport, msg: str) -> None:
    if len(report.warnings) < MAX_WARNINGS:
        report.warnings.append(msg)


def _staff_label(ev: dict) -> str:
    n = ev.get("_staff")
    return f"staff {n}" if n is not None else "this staff"


def _symbol_label(ev: dict) -> str:
    sid = ev.get("id") or ev.get("symbol")
    return f"symbol {sid}" if sid is not None else "a symbol"


def _where(ev: dict) -> str:
    return f"{_staff_label(ev)}, {_symbol_label(ev)}"


def _copy_voice(voice: dict) -> dict:
    """Deep copy, remembering sounding accidentals the meaning layer would rewrite."""
    copied = copy.deepcopy(voice)
    for staff in copied.get("staves") or []:
        for ev in staff.get("events") or []:
            if ev.get("kind") == "note" and "accid_ges" in ev:
                ev["_src_accid_ges"] = ev.get("accid_ges")
            if ev.get("kind") == "note" and ev.get("accid"):
                ev["_src_accid"] = ev.get("accid")
    return copied


def _had_dot_events(voice: dict) -> bool:
    return any(ev.get("kind") == "dot" for s in voice.get("staves") or [] for ev in s.get("events") or [])


def _written_dots(ev: dict, had_dots: bool, triple: bool) -> int:
    """Printed dots: those folded from the reading, or inferred from the length."""
    if ev.get("_follow_dots"):
        return int(ev["_follow_dots"])
    if had_dots:
        return 0
    dur = str(ev.get("dur") or "")
    written = MINIMS.get(dur)
    minims = ev.get("minims")
    if written is None or minims is None:
        return 0
    try:
        m = Fr(minims)
    except (TypeError, ValueError, ZeroDivisionError):
        return 0
    # A perfect breve or long in triple metre has the same length as a dotted
    # value. Without a printed dot, do not invent one.
    if triple and dur in ("brevis", "breve") and m == written * Fr(3, 2):
        return 0
    if triple and dur in ("longa", "long") and m == written * Fr(3, 2):
        return 0
    if m == written * Fr(3, 2):
        return 1
    if m == written * Fr(7, 4):
        return 2
    return 0


def _duration_token(ev: dict, dots: int) -> tuple[str, Fr]:
    dur = str(ev.get("dur") or "")
    if dur in DUR:
        token, wholes = DUR[dur]
    elif ev.get("minims") is not None:
        try:
            m = Fr(ev["minims"])
        except (TypeError, ValueError, ZeroDivisionError):
            raise E.UsageError(f"A note or rest has an unreadable duration ({_where(ev)}).") from None
        token = wholes = None
        for name, length in MINIMS.items():
            if name in DUR and m == length:
                token, wholes = DUR[name]
                break
            if name in DUR and m == length * Fr(3, 2):
                token, wholes = DUR[name]
                dots = max(dots, 1)
                break
            if name in DUR and m == length * Fr(7, 4):
                token, wholes = DUR[name]
                dots = max(dots, 2)
                break
        if token is None:
            raise E.UsageError(f"A note or rest has a duration that is not a single written value ({_where(ev)}).")
    else:
        raise E.UsageError(f"A note or rest has no duration ({_where(ev)}).")
    extra = Fr(0)
    add = wholes
    for _ in range(dots):
        add /= 2
        extra += add
    return token + ("." * dots), wholes + extra


def _key_from_signature(signature: dict | None) -> tuple[str | None, dict[str, str]]:
    """Standard LilyPond \\key pitch, or None when there is no signature.

    A mixed or non-standard signature is refused rather than rewritten.
    """
    letters = _signature_map(signature)
    if not letters:
        return None, {}
    kinds = set(letters.values())
    if kinds == {"f"}:
        n = 0
        for letter in FLAT_ORDER:
            if letters.get(letter) == "f":
                n += 1
            else:
                break
        if n == len(letters) and n in FLAT_KEYS:
            return FLAT_KEYS[n], letters
    elif kinds == {"s"}:
        n = 0
        for letter in SHARP_ORDER:
            if letters.get(letter) == "s":
                n += 1
            else:
                break
        if n == len(letters) and n in SHARP_KEYS:
            return SHARP_KEYS[n], letters
    raise E.UsageError("This key signature cannot yet be written.")


def _opening_signature(voice: dict, meaning_sig: dict) -> dict:
    staves = voice.get("staves") or []
    if staves and "signature" in staves[0]:
        return staves[0].get("signature") or {}
    return meaning_sig or {}


def _has_mensur_events(voice: dict) -> bool:
    return any(ev.get("kind") in ("mensur", "proport")
               for s in voice.get("staves") or [] for ev in s.get("events") or [])


def _clef_name(shape, line) -> str:
    try:
        key = (str(shape or "").upper()[:1], int(line))
    except (TypeError, ValueError):
        raise E.UsageError(f"A clef has an unreadable line ({shape} {line}).") from None
    name = CLEF_LY.get(key)
    if not name:
        raise E.UsageError(f"This clef cannot be written ({shape} on line {line}).")
    return name


def _sounding_alter(ev: dict) -> int:
    if "_src_accid_ges" in ev:
        return ALTER.get(ev.get("_src_accid_ges"), 0)
    return ALTER.get(ev.get("accid_ges"), 0)


def _key_alter(letter: str, key_letters: dict[str, str]) -> int:
    return ALTER.get(key_letters.get((letter or "c").lower()[:1]), 0)


def _printed_sign(ev: dict) -> str | None:
    printed = ev.get("accidental_printed") or ev.get("_src_accid") or ev.get("accid")
    if printed in ("s", "f", "n", "x", "ss", "ff"):
        return printed
    return None


def _frac_text(v: Fr) -> str:
    v = Fr(v).limit_denominator()
    if v.denominator == 1:
        return str(v.numerator)
    return f"{v.numerator}/{v.denominator}"


def _wrap_music(lines: list[str]) -> list[str]:
    """Keep each music line under 100 characters, breaking on spaces."""
    out = []
    for line in lines:
        if len(line) < 100:
            out.append(line)
            continue
        indent = line[:len(line) - len(line.lstrip(" "))]
        words = line.strip().split(" ")
        cur = indent
        for w in words:
            trial = w if cur == indent else cur + " " + w
            if cur != indent and len(trial) >= 100:
                out.append(cur)
                cur = indent + w
            else:
                cur = trial if cur != indent else indent + w
        if cur.strip():
            out.append(cur)
    return out


def _without_repeats(prefixes: list[str]) -> list[str]:
    r"""Drop a prefix that is already waiting for the same note or rest.

    A prefix such as \once \stemDown belongs to one note only. If one were ever
    carried over and added again, the file would show it twice in a row, so each
    prefix is kept only once, in the order it was first added.
    """
    out: list[str] = []
    for p in prefixes:
        if p not in out:
            out.append(p)
    return out


class _MusicWriter:
    """Walk the meaning events and collect LilyPond music lines."""

    def __init__(self, voice: dict, events: list[dict], report: LyReport, *,
                 pitches: str, opening_clef: str, key_time: str, use_sa: bool,
                 had_dots: bool, triple: bool, opening_sig: dict, opening_mens: dict | None):
        self.voice = voice
        self.events = events
        self.report = report
        self.pitches = pitches
        self.opening_clef = opening_clef
        self.key_time = key_time
        self.use_sa = use_sa
        self.had_dots = had_dots
        self.triple = triple
        self.opening_sig = opening_sig
        self.opening_mens = opening_mens
        self.need_col = False
        self.need_figure = False
        self.need_acc_glyph = False
        self.lines: list[str] = []
        self.bits: list[dict] = []            # music tokens, laid out after the walk
        self.pending: list[str] = []          # prefixes waiting for the next note or rest
        self.prev_short = False
        self.stem_clef: tuple = ("G", 2)     # the clef now in force; treble clef if the reading has none
        self.cur_line: list[str] = []
        self.last_dur: str | None = None
        self.ref: tuple[str, int] | None = None
        self.first_sounding: tuple[str, int, int] | None = None
        self.key_letters: dict[str, str] = {}
        self.current_time = "2/2"
        self.current_mens: str | None = None
        self.time_hidden = False
        self.saw_timed = False
        self.lig_open = False
        self.lig_notes = 0
        self.last_timed: str | None = None    # "note" or "rest" for attaching marks
        self.attach_next: list[str] = []
        self.staff_n = None
        self.break_at: list[tuple[int, Fr]] = []   # (event index, length so far) filled later
        self.timed_lengths: list[Fr] = []
        self.event_index_of_timed: list[int] = []
        self.in_lig_at: list[bool] = []

    def _on_middle_line(self, letter: str, octave: int) -> bool:
        """True when this note is written on the middle (third) staff line under the current clef.

        The current clef fixes the note on a particular line: C is middle C (c4),
        F is f3 and G is g4. Each staff line is two steps apart, and each letter
        moves the note one step. The middle line is step 4, counting from the
        bottom line as 0. Accidentals don't move a note, so only the letter counts.
        """
        shape, line = self.stem_clef
        shape = str(shape or "").upper()[:1]
        clef_letter, clef_octave = {"C": ("c", 4), "F": ("f", 3), "G": ("g", 4)}[shape]
        clef_pos = 2 * (int(line) - 1)
        note_step = int(octave) * 7 + LETTERS.index(letter)
        clef_step = clef_octave * 7 + LETTERS.index(clef_letter)
        return clef_pos + note_step - clef_step == 4

    def flush_line(self):
        if self.cur_line:
            self.lines.append("  " + " ".join(self.cur_line))
            self.cur_line = []

    def add_token(self, tok: str):
        self.cur_line.append(tok)

    def emit_prefixes_then(self, body: str, extra: dict | None = None):
        """Each prefix on its own line, then the note or rest."""
        prefixes = list(self.pending)
        self.pending = []
        bit = {"kind": (extra or {}).get("kind") or "note", "text": body, "prefixes": prefixes}
        if extra:
            bit.update(extra)
        self.bits.append(bit)

    def emit_plain(self, body: str, extra: dict | None = None):
        if self.pending:
            self.emit_prefixes_then(body, extra)
            return
        bit = {"kind": (extra or {}).get("kind") or "note", "text": body, "prefixes": []}
        if extra:
            bit.update(extra)
        self.bits.append(bit)

    def emit_command(self, text: str, kind: str):
        self.bits.append({"kind": kind, "text": text.strip(), "own_line": True, "prefixes": []})

    def write(self) -> dict:
        opening_clef_name = None
        first_clef = next((e for e in self.events if e.get("kind") == "clef"), None)
        # The opening clef applies from the very first note, even if it is recorded later.
        if first_clef:
            self.stem_clef = (first_clef.get("shape"), first_clef.get("line"))
            opening_clef_name = _clef_name(first_clef.get("shape"), first_clef.get("line"))
        else:
            opening_clef_name = "mensural-g"
            _warn(self.report, "No clef was read; mensural-g was written.")

        key_pitch, self.key_letters = _key_from_signature(self.opening_sig)
        opening_key = f"\\key {key_pitch} \\major" if key_pitch else ""

        opening_time = ""
        if self.opening_mens and self.opening_mens.get("sign"):
            opening_time = self._mensur_command(self.opening_mens, opening=True)
            self.current_mens = str(self.opening_mens.get("sign"))
            self.current_time = MENSUR_TIME.get(self.current_mens, "2/2")
        else:
            self.time_hidden = True

        # Opening key and mensuration may sit in the music or in a global variable.
        global_bits = []
        if self.key_time == "inside":
            if opening_key:
                self.lines.append("  " + opening_key)
            if opening_time:
                for part in opening_time.split("\n"):
                    self.lines.append(part if part.startswith("  ") else "  " + part)
        else:
            if opening_key:
                global_bits.append("  " + opening_key)
            if opening_time:
                global_bits.extend("  " + p if not p.startswith("  ") else p for p in opening_time.split("\n"))

        if self.opening_clef == "inside" and opening_clef_name:
            self.lines.append(f'  \\clef "{opening_clef_name}"')

        last_clef = None
        if first_clef:
            last_clef = (first_clef.get("shape"), first_clef.get("line"))

        length = Fr(0)
        lig_start_len = None
        pending_break_staff = None
        timed_before = False

        for i, ev in enumerate(self.events):
            staff = ev.get("_staff")
            if self.staff_n is None:
                self.staff_n = staff
            elif staff != self.staff_n:
                # New source staff: start a new music line, and remember a break
                # if timed events exist on both sides.
                if timed_before:
                    pending_break_staff = (length, self.lig_open)
                self.staff_n = staff
                if self.lig_open:
                    pass

            k = ev.get("kind")
            if k == "clef":
                now = (ev.get("shape"), ev.get("line"))
                self.stem_clef = now
                if last_clef is None:
                    last_clef = now
                    continue
                if now != last_clef:
                    name = _clef_name(ev.get("shape"), ev.get("line"))
                    self.emit_command(f'\\clef "{name}"', "clef")
                    last_clef = now
                continue
            if k in ("keySig", "signature"):
                sig = ev.get("signature") or ev.get("sig") or {}
                pitch, self.key_letters = _key_from_signature(sig) if sig else ("c", {})
                if not sig:
                    pitch = "c"
                    self.key_letters = {}
                self.emit_command(f"\\key {pitch} \\major", "key")
                continue
            if k == "mensur":
                sign = str(ev.get("sign") or "")
                # The opening sign is already written at the head of the music.
                if not self.saw_timed and sign and sign == self.current_mens and not ev.get("proport"):
                    continue
                if sign and sign == self.current_mens and not ev.get("proport"):
                    continue
                cmd = self._mensur_command(ev, opening=False)
                for part in cmd.split("\n"):
                    self.emit_command(part.strip(), "mensur")
                if sign:
                    self.current_mens = sign
                    self.current_time = MENSUR_TIME.get(sign, self.current_time)
                continue
            if k == "proport":
                cmd = self._proport_command(ev)
                for part in cmd.split("\n"):
                    self.emit_command(part.strip(), "proport")
                continue
            if k == "custos":
                continue
            if k in ("ligature.recta", "ligature.obliqua"):
                _warn(self.report, f"A whole ligature without separate notes was left out ({_where(ev)}).")
                continue
            if k == "other":
                _warn(self.report, f"An unknown sign was left out ({_where(ev)}).")
                continue
            if k == "barLine":
                form = ev.get("form")
                cmd = BAR_FORM.get(form, r'\bar "|"')
                self.emit_command(cmd, "bar")
                continue
            if k == "repeat.sign":
                self.emit_command(r'\bar ":|:"', "bar")
                continue
            if k == "fermata":
                self._attach(r"\fermata")
                continue
            if k == "signum.congruentiae":
                self._attach(r'^\markup \musicglyph "scripts.usignumcongruentiae"')
                continue
            if k in ("note", "rest"):
                if pending_break_staff is not None:
                    at, inside = pending_break_staff
                    pending_break_staff = None
                    self.break_at.append((len(self.timed_lengths), at, inside))
                body, wholes = self._timed(ev)
                length += wholes
                self.timed_lengths.append(wholes)
                timed_before = True
                self.saw_timed = True
                if ev.get("lyrics"):
                    self.report._lyrics = True  # type: ignore[attr-defined]
                if ev.get("figured_bass"):
                    self.report._fb = True  # type: ignore[attr-defined]
                continue
            if k == "dot":
                continue
            # Anything else that reached here is left out with a warning, except
            # accidentals already carried by the notes.
            if k and k not in ("accidental",):
                _warn(self.report, f"A sign Lodovico does not write was left out ({_where(ev)}).")

        self._finish_music()
        if getattr(self.report, "_lyrics", False):
            _warn(self.report, "Lyric syllables were left out of this LilyPond file.")
        if getattr(self.report, "_fb", False):
            _warn(self.report, "Figured bass was left out of this LilyPond file.")

        return {
            "clef": opening_clef_name,
            "key": opening_key,
            "time": opening_time,
            "time_hidden": self.time_hidden,
            "global_bits": global_bits,
            "breaks": self._breaks(),
            "anchor": self.first_sounding,
        }

    def _attach(self, mark: str):
        if self.last_timed and self.bits:
            self.bits[-1]["text"] = self.bits[-1]["text"] + " " + mark
            after = list(self.bits[-1].get("after") or [])
            after.append(mark)
            self.bits[-1]["after"] = after
        else:
            self.attach_next.append(mark)

    def _mensur_command(self, ev: dict, *, opening: bool) -> str:
        sign = str(ev.get("sign") or "")
        figure = ev.get("proport")
        if sign not in MENSUR_TIME:
            raise E.UsageError(f"This mensuration sign cannot be written ({sign or 'unknown'}).")
        frac = MENSUR_TIME[sign]
        lines = []
        if not opening and self.time_hidden:
            lines.append(r"  \undo \omit Staff.TimeSignature")
            self.time_hidden = False
        if figure:
            if str(figure) not in FIGURES:
                raise E.UsageError(f"This proportion figure cannot be written ({figure}).")
            self.need_figure = True
            glyph = MENSUR_GLYPH[sign]
            lines.append(f'  \\once \\override Staff.TimeSignature.stencil = #(sign-with-figure "{glyph}" "{figure}")')
        lines.append(f"  \\time {frac}")
        return "\n".join(lines)

    def _proport_command(self, ev: dict) -> str:
        figure = str(ev.get("written") or ev.get("num") or "")
        if figure not in FIGURES:
            raise E.UsageError(f"This proportion figure cannot be written ({figure or 'unknown'}).")
        self.need_figure = True
        lines = []
        if self.time_hidden:
            lines.append(r"  \undo \omit Staff.TimeSignature")
            self.time_hidden = False
        lines.append(f'  \\once \\override Staff.TimeSignature.stencil = #(sign-with-figure #f "{figure}")')
        lines.append(f"  \\time {self.current_time}")
        return "\n".join(lines)

    def _timed(self, ev: dict) -> tuple[str, Fr]:
        dots = _written_dots(ev, self.had_dots, self.triple)
        token, wholes = _duration_token(ev, dots)
        write_dur = self.last_dur is None or ev.get("kind") == "rest" or token != self.last_dur
        self.last_dur = token
        prefixes: list[str] = []
        after: list[str] = []

        if ev.get("kind") == "rest":
            self.report.rests += 1
            pos = ev.get("rest_staff_position")
            rest_pos = int(pos) if pos is not None else 0
            body = "r" + token
            if self.attach_next:
                after.extend(self.attach_next)
                self.attach_next = []
            text = body + ((" " + " ".join(after)) if after else "")
            extra = {
                "kind": "rest",
                "rest_pos": rest_pos,
                "fast": wholes <= Fr(1, 4),
                "long": wholes >= Fr(1),
                "after_short": self.prev_short,
                "in_lig": False,
            }
            self.pending.extend(prefixes)
            self.pending = _without_repeats(self.pending)
            self.emit_prefixes_then(text, extra) if self.pending else self.emit_plain(text, extra)
            self.last_timed = "rest"
            self.prev_short = wholes <= Fr(1, 2)
            return text, wholes

        # note
        if "pname" not in ev or ev.get("oct") is None:
            raise E.UsageError(f"A note has no pitch ({_where(ev)}).")
        letter = str(ev.get("pname") or "c").lower()[:1]
        octave = _as_int(ev.get("oct"), 4)
        alter = _sounding_alter(ev)
        if letter not in STEPS:
            raise E.UsageError(f"A note has an unknown pitch ({_where(ev)}).")
        self.report.notes += 1
        if self.first_sounding is None:
            self.first_sounding = (letter, octave, alter)

        # Pitch spelling is finished after layout, so a line break can force
        # the pitch to be written again and relative octave marks stay correct.
        pitch = dutch_name(letter, alter)
        self.ref = (letter, octave)

        printed = _printed_sign(ev)
        editorial = bool(ev.get("editorial") or ev.get("accidental_editorial"))
        carried = bool(ev.get("accid_from")) and not printed
        force = False
        hide = False
        glyph = None

        if printed and not editorial:
            force = True
            expected = _key_alter(letter, self.key_letters) + ALTER.get(printed, 0)
            if printed == "n":
                expected = 0
            elif printed == "s":
                expected = _key_alter(letter, self.key_letters) + 1
            elif printed == "f":
                expected = _key_alter(letter, self.key_letters) - 1
            else:
                expected = ALTER.get(printed, 0)
            # Historical sharp that cancels a flat, or an unheeded sign: show the printed glyph.
            if expected != alter or ev.get("heeded") is False:
                glyph = ACC_GLYPH.get(printed)
        elif editorial:
            hide = True
            force = False
        elif carried or (alter != _key_alter(letter, self.key_letters) and not printed):
            if alter != _key_alter(letter, self.key_letters):
                hide = True

        acc_pos = ev.get("accidental_pos")
        note_pos = ev.get("pos")
        if printed and acc_pos is not None and note_pos is not None:
            delta = int(acc_pos) - int(note_pos)
            if delta:
                prefixes.append(f"\\once \\override Voice.Accidental.Y-offset = #{_frac_text(Fr(delta, 2))}")
        if glyph:
            self.need_acc_glyph = True
            prefixes.append(f'\\once \\override Voice.Accidental.stencil = #(printed-accidental "{glyph}")')
            force = True
        dur_name = str(ev.get("dur") or "")
        # The default template draws middle-line stems upward. Only a middle-line
        # note whose printed stem points down needs a command; LilyPond chooses
        # the direction automatically for every note elsewhere on the staff.
        if ev.get("stem_up") is False and dur_name in STEM_DOWN_OK and self._on_middle_line(letter, octave):
            prefixes.append(r"\once \stemDown")
        if hide:
            prefixes.append(r"\once \set suggestAccidentals = ##t")
            prefixes.append(r"\once \omit AccidentalSuggestion")

        lig_on = bool(ev.get("ligOn"))
        lig_off = bool(ev.get("ligOff"))
        if lig_on and lig_off:
            _warn(self.report, f"A ligature of one note was written as an ordinary note ({_where(ev)}).")
            lig_on = lig_off = False
        if lig_on:
            prefixes.append(r"\[")
            self.lig_open = True
            self.lig_notes = 1
        elif self.lig_open:
            self.lig_notes += 1

        colored = bool(ev.get("colored"))
        sa = ""
        bang = ""
        if force:
            if self.use_sa:
                sa = r"\sa"
            else:
                bang = "!"
        if sa:
            prefixes.append(sa)
        if colored:
            self.need_col = True
            prefixes.append(r"\col")

        dur_txt = token if write_dur or bang else ""
        # The ! sits before the duration: cis!4, or cis! when the duration is omitted.
        if bang and not write_dur:
            core = pitch + "!"
        elif bang:
            # token may start with \breve
            if token.startswith("\\"):
                core = pitch + "!" + token
            else:
                core = pitch + "!" + token
        else:
            core = pitch + (token if write_dur else "")
        if colored:
            # \col takes the note as its argument, so keep pitch and duration together.
            pass
        if lig_off:
            after.append(r"\]")
            self.lig_open = False
        if self.attach_next:
            after.extend(self.attach_next)
            self.attach_next = []
        text = core + ((" " + " ".join(after)) if after else "")
        extra = {
            "kind": "note",
            "letter": letter,
            "octave": octave,
            "alter": alter,
            "dur": token if write_dur or bang else "",
            "token": token,
            "bang": bang,
            "sa": sa,
            "write_dur": write_dur,
            "after": after,
            "fast": wholes <= Fr(1, 4),
            "long": wholes >= Fr(1),
            "after_short": self.prev_short,
            "in_lig": self.lig_open,
        }
        self.pending.extend(prefixes)
        self.pending = _without_repeats(self.pending)
        self.emit_prefixes_then(text, extra) if self.pending else self.emit_plain(text, extra)
        self.last_timed = "note"
        self.prev_short = wholes <= Fr(1, 2)
        return text, wholes

    def _finish_music(self):
        """Group rest overrides, spell pitches, lay out lines, then omit repeats."""
        bits = group_rest_overrides(self.bits)
        expanded: list[dict] = []
        for bit in bits:
            for p in bit.get("prefixes") or []:
                expanded.append({"kind": "override", "text": p, "own_line": True})
            clean = dict(bit)
            clean["prefixes"] = []
            expanded.append(clean)
        self._spell_all(expanded)
        laid_bits = self._layout_bits(expanded)
        self.lines.extend(laid_bits)

    def _spell_all(self, bits: list[dict]):
        """Spell every note from the previous sounding note."""
        ref: tuple[str, int] | None = None
        last_pitch: tuple[str, int, int] | None = None
        for bit in bits:
            if bit.get("kind") != "note":
                continue
            letter, octave, alter = bit["letter"], bit["octave"], bit["alter"]
            if self.pitches == "absolute":
                pitch = absolute_pitch(letter, octave, alter)
            elif ref is None:
                pitch = dutch_name(letter, alter)
            else:
                pitch = relative_pitch(letter, octave, alter, ref[0], ref[1])
            ref = (letter, octave)
            bit["pitch"] = pitch
            bit["same_pitch"] = last_pitch == (letter, octave, alter)
            last_pitch = (letter, octave, alter)
            self._rewrite_note_text(bit, spell=True)

    def _layout_bits(self, bits: list[dict]) -> list[str]:
        """Lay out tokens, then omit a repeated pitch inside each line."""
        # Walk the same packing rules, keeping the bits that land on each line.
        lines: list[list[dict]] = []
        cur: list[dict] = []

        def flush():
            nonlocal cur
            if cur:
                lines.append(cur)
            cur = []

        from .ly_layout import LIMIT, TARGET, break_score, _line_len

        for bit in bits:
            text = str(bit.get("text") or "").strip()
            if not text:
                continue
            if bit.get("kind") == "override" or bit.get("own_line"):
                flush()
                lines.append([bit])
                continue
            trial = [b["text"] for b in cur] + [text]
            length = _line_len(trial)
            prev = cur[-1] if cur else None
            if cur and length > TARGET:
                score = break_score(prev, bit)
                if length > LIMIT or score >= 5 or (score >= 0 and length > TARGET + 8):
                    flush()
            if cur and _line_len([b["text"] for b in cur] + [text]) > LIMIT and not (
                bit.get("in_lig") and cur and cur[-1].get("in_lig")
            ):
                flush()
            cur.append(bit)
        flush()

        out = []
        for group in lines:
            at_start = True
            words = []
            for bit in group:
                if bit.get("kind") == "note":
                    self._rewrite_note_text(bit, spell=at_start or not bit.get("same_pitch"))
                    at_start = False
                elif bit.get("kind") in ("rest",):
                    at_start = False
                words.append(bit["text"])
            out.append("  " + " ".join(words))
        return out

    def _rewrite_note_text(self, bit: dict, *, spell: bool):
        token = bit.get("token") or ""
        bang = bit.get("bang") or ""
        after = bit.get("after") or []
        # Always write the duration. A bare number after a pitch with no
        # duration would be read as that pitch's duration, not as a repeat.
        if spell:
            pitch = bit.get("pitch") or ""
            if bang:
                core = pitch + "!" + token
            else:
                core = pitch + token
        else:
            # A repeated pitch is written as just its duration, as in "a2 4 4".
            core = token
            if bang:
                core = token + "!" if token else "!"
        bit["text"] = core + ((" " + " ".join(after)) if after else "")

    def _breaks(self) -> list[tuple[Fr, bool]]:
        """Internal staff breaks as (length, moved_out_of_ligature)."""
        out = []
        total = sum(self.timed_lengths, Fr(0))
        running = Fr(0)
        idx = 0
        lengths = self.timed_lengths
        # Rebuild from recorded lengths at staff changes.
        for timed_count, at, inside in self.break_at:
            if at <= 0 or at >= total:
                continue
            moved = False
            if inside:
                # Move to immediately after the ligature: add remaining ligature lengths.
                # The writer recorded inside=True when a staff ended inside a ligature.
                moved = True
                _warn(self.report, "A line break fell inside a ligature and was moved to after it.")
            out.append((at, moved))
        return out


def _breaks_variable(events: list[dict], had_dots: bool, triple: bool, report: LyReport) -> str:
    """Separate breaks variable from written durations, including dots."""
    length = Fr(0)
    timed_any = False
    staff = None
    lig = False
    pending: list[Fr] = []
    for ev in events:
        st = ev.get("_staff")
        if staff is None:
            staff = st
        elif st != staff:
            if timed_any:
                pending.append(length)
            staff = st
        k = ev.get("kind")
        if k == "note" and ev.get("ligOn"):
            lig = True
        if k in ("note", "rest"):
            dots = _written_dots(ev, had_dots, triple)
            try:
                _, wholes = _duration_token(ev, dots)
            except E.UsageError:
                wholes = Fr(0)
            if lig and k == "note" and pending:
                # A break that fell inside a ligature moves to after the ligature.
                pending[-1] = length  # still the length at the staff change; fix after the note
            length += wholes
            timed_any = True
            if k == "note" and ev.get("ligOff"):
                if pending and lig:
                    # If the last pending break is before this ligature end and the
                    # staff changed during the ligature, move it here.
                    pass
                lig = False
    total = length
    lines = ["breaks = {"]
    # Recompute properly: walk again, recording length at each staff change after timed events,
    # then if still in a ligature, wait until ligOff.
    length = Fr(0)
    staff = None
    timed_any = False
    lig = False
    waiting = False
    cuts: list[Fr] = []
    for ev in events:
        st = ev.get("_staff")
        if staff is None:
            staff = st
        elif st != staff:
            if timed_any:
                if lig:
                    waiting = True
                    _warn(report, "A line break fell inside a ligature and was moved to after it.")
                else:
                    cuts.append(length)
            staff = st
        k = ev.get("kind")
        if k == "note" and ev.get("ligOn"):
            lig = True
        if k in ("note", "rest"):
            dots = _written_dots(ev, had_dots, triple)
            _, wholes = _duration_token({**ev, "dur": ev.get("dur")}, dots)
            length += wholes
            timed_any = True
        if k == "note" and ev.get("ligOff"):
            lig = False
            if waiting:
                cuts.append(length)
                waiting = False
    if waiting:
        cuts.append(length)
    cuts = [c for c in cuts if 0 < c < total]
    if not cuts:
        return ""
    for c in cuts:
        lines.append(f"  s1*{_frac_text(c)} \\break")
    lines.append("}")
    return "\n".join(lines)


def _music_definition(var: str, body_lines: list[str], pitches: str, anchor) -> str:
    """The variable above \\score: music = \\relative c'' { ... }."""
    body_lines = _wrap_music(body_lines)
    inner = "\n".join(body_lines) if body_lines else "  s1*0"
    if pitches == "absolute":
        head = f"{var} =\n\\absolute\n{{"
    else:
        if anchor:
            letter, octave, _alter = anchor
            rel = absolute_pitch(letter, octave, 0)  # natural letter and octave
        else:
            rel = "c'"
        head = f"{var} =\n\\relative {rel}\n{{"
    return head + "\n" + inner + "\n}"


def write_ly_text(voice: dict, *, title: str = "", label: str = "",
                  metadata=None, template=None) -> tuple[str, LyReport]:
    """Return the LilyPond text and a short report. The input voice is not changed."""
    if not isinstance(voice, dict) or not voice.get("staves"):
        raise E.UsageError("There is no voice to export.", "Read a page first (find staves and symbols).")
    copied = _copy_voice(voice)
    n_events = sum(len(s.get("events") or []) for s in copied.get("staves") or [])
    if n_events > MAX_EVENTS:
        raise E.LimitExceeded("The voice has too many notes to export.")
    had_dots = _had_dot_events(copied)
    meta = metadata if isinstance(metadata, PieceMetadata) else None
    meaning = from_voice(copied, metadata=meta)
    events = meaning.voices[0].events if meaning.voices else []
    notes_rests = [e for e in events if e.get("kind") in ("note", "rest")]
    if not notes_rests:
        raise E.UsageError("This reading has no notes or rests to export.")

    tmpl = template_from_payload(template)
    report = LyReport(path="")
    # Title and voice stay as written; the template renderer cleans them for
    # the comment or quoted string they sit in.
    title = title or (meta.header_title() if meta else "") or copied.get("title") or "Untitled"
    label = label or (meta.part_name if meta else "") or copied.get("part") or "Voice"

    opening_sig = _opening_signature(copied, meaning.voices[0].signature if meaning.voices else {})
    opening_mens = None
    if _has_mensur_events(copied):
        for staff in copied.get("staves") or []:
            for ev in staff.get("events") or []:
                if ev.get("kind") == "mensur" and ev.get("sign"):
                    opening_mens = ev
                    break
            if opening_mens:
                break
    else:
        mens = copied.get("mensuration") or {}
        if isinstance(mens, dict) and mens.get("sign"):
            opening_mens = mens

    writer = _MusicWriter(
        copied, events, report,
        pitches=tmpl.pitches, opening_clef=tmpl.opening_clef, key_time=tmpl.key_time,
        use_sa=template_defines_sa(tmpl.text), had_dots=had_dots,
        triple=bool(meaning.triple_metre), opening_sig=opening_sig, opening_mens=opening_mens,
    )
    info = writer.write()

    helpers = []
    if writer.need_figure:
        helpers.append(HELPER_FIGURE)
    if writer.need_acc_glyph:
        helpers.append(HELPER_ACC)
    if writer.need_col and not template_defines_col(tmpl.text):
        helpers.append(HELPER_COL)

    var = voice_variable_name(label, several=False)
    definition = _music_definition(var, writer.lines, tmpl.pitches, info["anchor"])
    breaks_def = ""
    breaks_call = ""
    if tmpl.breaks:
        breaks_def = _breaks_variable(events, had_dots, bool(meaning.triple_metre), report)
        if breaks_def:
            breaks_call = "\\breaks"

    global_text = ""
    global_call = ""
    key_place = ""
    time_place = ""
    src = tmpl.text or ""
    if tmpl.key_time == "global":
        # In global mode the opening key and mensuration usually sit in the
        # global variable. If the template has {{key}} or {{time}}, that item
        # is written there instead, and only what remains goes into global.
        bits = []
        if info["key"] and "{{key}}" in src:
            key_place = info["key"]
        elif info["key"]:
            bits.append("  " + info["key"])
        if info["time"] and "{{time}}" in src:
            time_place = "\n".join(p.strip() for p in str(info["time"]).split("\n") if p.strip())
        elif info["time"]:
            bits.extend("  " + p if not str(p).startswith("  ") else p for p in str(info["time"]).split("\n"))
        if bits:
            global_text = "global = {\n" + "\n".join(bits) + "\n}"
            global_call = "\\global"

    tempo = ""
    if tmpl.tempo:
        tempo = "\\omit Score.MetronomeMark\n        \\tempo 2=120"
    clef_place = ""
    if tmpl.opening_clef == "parallel":
        clef_place = f'\\clef "{info["clef"]}"'
    time_vis = r"\omit Staff.TimeSignature" if info["time_hidden"] else ""

    definition_block = definition
    if global_text:
        definition_block = definition + "\n\n" + global_text

    values = {
        "helpers": "\n\n".join(helpers),
        "music-definition": definition_block,
        "breaks-definition": breaks_def,
        "music": "\\" + var,
        "breaks": breaks_call,
        "title": title,
        "voice": label,
        "tempo": tempo,
        "clef": clef_place,
        "key": key_place,
        "time": time_place,
        "global": global_call,
        "time-visibility": time_vis,
    }
    text = render_template(tmpl, values)
    for note in tmpl.notices:
        _warn(report, note)
    return text, report


def _publish(dest: Path, data: bytes) -> None:
    """Write bytes to dest without overwriting. Prefer a hard link, else exclusive create."""
    tmp = dest.with_name(f".{dest.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp")
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        try:
            os.write(fd, data)
            os.fsync(fd)
        finally:
            os.close(fd)
        try:
            os.link(str(tmp), str(dest))
        except FileExistsError:
            raise E.UsageError(f"'{dest}' already exists.", "Choose a new file name.") from None
        except OSError:
            # Some file systems cannot hard-link. Create the destination exclusively instead.
            try:
                out = os.open(str(dest), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
            except FileExistsError:
                raise E.UsageError(f"'{dest}' already exists.", "Choose a new file name.") from None
            try:
                os.write(out, data)
                os.fsync(out)
            except Exception:
                os.close(out)
                dest.unlink(missing_ok=True)
                raise
            else:
                os.close(out)
        if dest.exists() and dest.stat().st_size != len(data) and not dest.is_file():
            raise E.UsageError(f"'{dest}' already exists.", "Choose a new file name.")
    except E.LodovicoError:
        raise
    except OSError as e:
        if dest.exists() and tmp.exists():
            # Do not delete a file we did not create.
            pass
        raise E.storage_error_from_oserror(e, "write the LilyPond file") from None
    finally:
        tmp.unlink(missing_ok=True)


def write_ly(voice: dict, dest: str | Path, *, title: str = "", label: str = "",
             metadata=None, template=None) -> LyReport:
    """Write `voice` to a LilyPond file. Never overwrites."""
    dest = Path(dest)
    check_path_text(dest, "LilyPond file")
    if dest.suffix == "":
        dest = dest.with_suffix(".ly")
    elif dest.suffix.lower() != ".ly":
        raise E.UsageError("A LilyPond export must use the .ly suffix.")
    if dest.exists():
        raise E.UsageError(f"'{dest}' already exists.", "Choose a new file name.")
    text, report = write_ly_text(voice, title=title, label=label, metadata=metadata, template=template)
    data = text.encode("utf-8")
    _publish(dest, data)
    report.path = str(dest)
    return report
