"""Read LilyPond files (.ly), the project author's authoritative editions, into the same `Edition` as the
MuseScore reader, so `mensural.to_voice` and the alignment work on them unchanged.

What is read, per staff (first voice only, like the MuseScore reader): notes, rests and chords
with their written value (``\\breve``, ``\\longa``, ``\\maxima``, dots, ``*n/m``, ``\\tuplet``),
pitch (absolute, ``\\relative`` with or without a start pitch, ``\\fixed``, ``\\transpose``; the
note-name languages nederlands, english, deutsch, italiano/francais, espanol), ties, clefs
(modern and mensural styles), time signatures, ``\\partial``, ``\\key`` (for which accidentals the
edition prints), variables, ``\\new Staff`` with its name, and the header's title and composer.

The editor's tags, read as the MuseScore staff texts are: ``\\sa`` (source accidental), ``\\rpt``
(implied by repetition), ``\\ligOn`` / ``\\ligOff`` (a ligature bracket; LilyPond's own ``\\[`` and
``\\]`` mean the same). They are defined by the edition, so where each one belongs is taken from its
definition when the file has one: a music function (``\\sa cis4``) or a property change
(``\\once \\override ...``) goes with the next note; a post-event (``-\\markup``, ``-\\tweak``, an
event function, ``\\[``), and any tag written after ``-``, ``^`` or ``_``, with the note before.
Without a definition a tag is read as a post-event on the note before it (as LilyPond's own marks
are) and that guess is reported (TAG_PLACEMENT_ASSUMED); `tag_position` overrides it.

Unknown commands are reported with their counts, never guessed at. The input is untrusted:
Scheme (``#...``, ``$...``, ``#{ ... #}``) is skipped by bracket matching and never evaluated,
``\\include`` is not followed, and there are limits on size, tokens, nesting, variable expansion
and events. Any problem is a clean `InputRejected` / `TooLarge` / `LimitExceeded`.
"""
from __future__ import annotations

import bisect
import re
from dataclasses import dataclass
from fractions import Fraction as Fr

from .. import errors as E
from .mscx import MAX_EVENTS, Edition, Event
from ..voice import rest_line_from_lilypond

# Which rest each written LilyPond duration draws, so a staff-position can be read back
# with the offset that belongs to that kind of rest.
_REST_CLASS_BY_DURATION = {
    "maxima": "rest.maxima", "longa": "rest.longa", "breve": "rest.brevis", "1": "rest.semibrevis",
    "2": "rest.minima", "4": "rest.semiminima", "8": "rest.fusa", "16": "rest.semifusa",
}

MAX_BYTES = 5 * 1024 * 1024
MAX_TOKENS = 1_000_000
MAX_DEPTH = 100                 # nested braces / expressions / variable expansions
MAX_EXPANDED = 3_000_000        # tokens read in all, counting variables each time they are used
MAX_MEASURES = 20_000
TAG_NAMES = ("sa", "rpt", "ligOn", "ligOff")

STEP_SEMI = (0, 2, 4, 5, 7, 9, 11)
STEP_TPC = (14, 16, 18, 13, 15, 17, 19)          # c d e f g a b on the line of fifths (C = 14)
LETTERS = "cdefgab"
ACC_NAME = {-2: "ff", -1: "f", 0: "n", 1: "s", 2: "x"}


def _names(lang: str) -> dict:
    """note name -> (step 0-6, alter in semitones)."""
    out: dict = {}
    if lang in ("nederlands", "dutch"):
        for s, l in enumerate(LETTERS):
            out[l] = (s, 0)
            out[l + "is"], out[l + "isis"] = (s, 1), (s, 2)
            out[l + "es"], out[l + "eses"] = (s, -1), (s, -2)
        out.update({"ees": (2, -1), "eeses": (2, -2), "es": (2, -1), "eses": (2, -2),
                    "aes": (5, -1), "aeses": (5, -2), "as": (5, -1), "ases": (5, -2)})
    elif lang == "english":
        for s, l in enumerate(LETTERS):
            out[l] = (s, 0)
            out[l + "s"], out[l + "ss"], out[l + "x"], out[l + "sharp"] = (s, 1), (s, 2), (s, 2), (s, 1)
            out[l + "f"], out[l + "ff"], out[l + "flat"] = (s, -1), (s, -2), (s, -1)
    elif lang == "deutsch":
        for s, l in enumerate("cdefgah"):
            out[l] = (s, 0)
            out[l + "is"], out[l + "isis"] = (s, 1), (s, 2)
            out[l + "es"], out[l + "eses"] = (s, -1), (s, -2)
        out.pop("hes", None)
        out.update({"b": (6, -1), "heses": (6, -2), "es": (2, -1), "eses": (2, -2), "as": (5, -1),
                    "ases": (5, -2), "ees": (2, -1), "aes": (5, -1)})
    elif lang in ("italiano", "francais", "fran\u00e7ais", "espanol", "espa\u00f1ol", "catalan", "portugues"):
        for s, l in enumerate(["do", "re", "mi", "fa", "sol", "la", "si"]):
            out[l] = (s, 0)
            for sh in ("d", "s"):
                out[l + sh] = (s, 1)
            for sh in ("dd", "ss", "x"):
                out[l + sh] = (s, 2)
            out[l + "b"], out[l + "bb"] = (s, -1), (s, -2)
    else:
        raise E.InputRejected(f"The LilyPond file uses note names in '{lang[:30]}', which Lodovico does not read "
                              "yet (nederlands, english, deutsch, italiano, francais, espanol are read).")
    return out


@dataclass
class Tok:
    kind: str          # cmd word num str scheme punct
    val: str
    pos: int
    ws: bool           # whitespace (or a comment) before it


def _skip_string(text: str, j: int) -> int:
    """j just after an opening quote -> the index of the closing quote (or len)."""
    n = len(text)
    while j < n and text[j] != '"':
        j += 2 if text[j] == "\\" else 1
    return min(j, n)


def _skip_scheme(text: str, i: int) -> int:
    """The end of the Scheme expression starting at i (just after '#' or '$'), by bracket
    matching only: nothing is evaluated."""
    n = len(text)
    if i >= n:
        return n
    if text[i] == "{":                     # #{ lilypond #}
        depth, j = 1, i + 1
        while j < n and depth:
            if text.startswith("#{", j):
                depth += 1
                j += 2
            elif text.startswith("#}", j):
                depth -= 1
                j += 2
            else:
                j += 1
        return j
    while i < n and text[i] in "'`,@":
        i += 1
    if i + 1 < n and text[i] == "#" and text[i + 1] == "(":
        i += 1                             # a vector #(...)
    if i >= n:
        return n
    if text[i] == '"':
        return min(n, _skip_string(text, i + 1) + 1)
    if text[i] == "(":
        depth, j = 0, i
        while j < n:
            ch = text[j]
            if ch == '"':
                j = _skip_string(text, j + 1) + 1
                continue
            if ch == ";":
                k = text.find("\n", j)
                j = n if k < 0 else k
                continue
            if text.startswith("#|", j):
                k = text.find("|#", j + 2)
                j = n if k < 0 else k + 2
                continue
            if text.startswith("#\\", j):
                j += 3
                continue
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    return j + 1
            j += 1
        return n
    if text[i] == "\\" and i + 1 < n:      # #\a, a character
        return i + 2
    j = i
    while j < n and not text[j].isspace() and text[j] not in '(){}<>"\\%|':
        j += 1
    return max(j, i + 1)


def tokenize(text: str) -> list[Tok]:
    toks: list[Tok] = []
    i, n, ws = 0, len(text), True
    while i < n:
        if len(toks) > MAX_TOKENS:
            raise E.LimitExceeded("The LilyPond file has too many tokens.")
        c = text[i]
        if c.isspace():
            i += 1
            ws = True
            continue
        if c == "%":
            if text.startswith("%{", i):
                j = text.find("%}", i + 2)
                i = n if j < 0 else j + 2
            else:
                j = text.find("\n", i)
                i = n if j < 0 else j + 1
            ws = True
            continue
        start = i
        if c == '"':
            j = _skip_string(text, i + 1)
            if j >= n:
                raise E.InputRejected(f"The LilyPond file has a string that is never closed "
                                      f"(line {text.count(chr(10), 0, start) + 1}).")
            raw = text[i + 1:j]
            val = raw.replace('\\"', '"').replace("\\\\", "\\") if "\\" in raw else raw
            toks.append(Tok("str", val, start, ws))
            i = j + 1
        elif c in "#$":
            j = _skip_scheme(text, i + 1)
            toks.append(Tok("scheme", text[i:j], start, ws))
            i = j
        elif c == "\\":
            j = i + 1
            if j < n and text[j].isalpha():
                while j < n and (text[j].isalpha() or (text[j] == "-" and j + 1 < n and text[j + 1].isalpha())):
                    j += 1
                toks.append(Tok("cmd", text[i + 1:j], start, ws))
                i = j
            elif j < n:
                toks.append(Tok("cmd", text[j], start, ws))          # \\ \[ \] \( \) \< \> \! ...
                i = j + 1
            else:
                i = n
        elif text.startswith("<<", i) or text.startswith(">>", i):
            toks.append(Tok("punct", text[i:i + 2], start, ws))
            i += 2
        elif c.isalpha():
            j = i
            while j < n and text[j].isalpha():
                j += 1
            toks.append(Tok("word", text[i:j], start, ws))
            i = j
        elif c.isdigit():
            j = i
            while j < n and text[j].isdigit():
                j += 1
            toks.append(Tok("num", text[i:j][:12], start, ws))
            i = j
        else:
            toks.append(Tok("punct", c, start, ws))
            i += 1
        ws = False
    return toks


CLEF_BASE = {"treble": "G", "violin": "G", "G": "G", "G2": "G", "french": "G", "GG": "G", "tenorG": "G",
             "soprano": "C1", "mezzosoprano": "C2", "alto": "C3", "C": "C3", "tenor": "C4", "baritone": "C5",
             "varbaritone": "F3", "bass": "F4", "F": "F4", "subbass": "F5", "varC": "C3", "altovarC": "C3",
             "tenorvarC": "C4", "baritonevarC": "C5"}
MENSURAL_STYLES = ("mensural-", "petrucci-", "neomensural-", "blackmensural-", "vaticana-", "medicaea-",
                   "hufnagel-", "kievan-")


def clef_type(name: str) -> str | None:
    """A LilyPond clef name -> 'G' / 'C3' / 'F4' ... (what the MuseScore reader gives), or None."""
    s = name.strip()
    for sep in ("_", "^"):
        s = s.split(sep, 1)[0]
    if s in CLEF_BASE:
        return CLEF_BASE[s]
    low = s.lower()
    for p in MENSURAL_STYLES:
        if low.startswith(p):
            rest = low[len(p):]
            for pre, shape in (("do", "C"), ("fa", "F"), ("c", "C"), ("f", "F")):
                if rest.startswith(pre) and rest[len(pre):].isdigit() and 1 <= int(rest[len(pre):]) <= 5:
                    return shape + rest[len(pre):]
            if rest.startswith("g"):
                return "G"
    return None


@dataclass
class Pitch:
    step: int            # absolute diatonic index: octave * 7 + step (LilyPond's plain 'c' = c3 = 21)
    alter: int

    def midi(self) -> int:
        o, s = divmod(self.step, 7)
        return 12 * (o + 1) + STEP_SEMI[s] + self.alter

    def tpc(self) -> int:
        return STEP_TPC[self.step % 7] + 7 * self.alter


class _Stream:
    def __init__(self, toks: list[Tok], i: int = 0, j: int | None = None):
        self.t, self.i, self.end = toks, i, len(toks) if j is None else j

    def peek(self, k: int = 0) -> Tok | None:
        p = self.i + k
        return self.t[p] if p < self.end else None

    def next(self) -> Tok | None:
        tok = self.peek()
        if tok is not None:
            self.i += 1
        return tok

    def at(self, kind: str, val: str | None = None, k: int = 0) -> bool:
        tok = self.peek(k)
        return tok is not None and tok.kind == kind and (val is None or tok.val == val)


class _Staff:
    def __init__(self, sid: str, name: str):
        self.sid, self.name = sid, name
        self.events: list[Event] = []
        self.clefs: list[dict] = []
        self.timesigs: list[dict] = []
        self.onset = Fr(0)
        self.mlen = Fr(1)
        self.mno = 1
        self.mpos = Fr(0)
        self.key: dict = {}                # step % 7 -> alter
        self.state: dict = {}              # absolute step -> alter so far in this measure
        self.pre_tags: list[str] = []
        self.cadenza = False
        self.last_pitch = None
        self.last_forced = False


# commands that take no argument and change nothing Lodovico reads (layout, marks, dynamics)
NO_ARG = {
    "autoBeamOff", "autoBeamOn", "stemUp", "stemDown", "stemNeutral", "slurUp", "slurDown", "slurNeutral",
    "tieUp", "tieDown", "tieNeutral", "dynamicUp", "dynamicDown", "dynamicNeutral", "voiceOne", "voiceTwo",
    "voiceThree", "voiceFour", "oneVoice", "break", "noBreak", "pageBreak", "noPageBreak", "pageTurn",
    "fermata", "shortfermata", "longfermata", "verylongfermata", "trill", "prall", "mordent", "turn",
    "staccato", "staccatissimo", "accent", "marcato", "tenuto", "portato", "espressivo", "breathe",
    "p", "pp", "ppp", "mp", "mf", "f", "ff", "fff", "sf", "sfz", "fp", "cresc", "decresc", "dim", "endcresc",
    "enddim", "startTrillSpan", "stopTrillSpan", "startTextSpan", "stopTextSpan", "glissando", "arpeggio",
    "laissezVibrer", "repeatTie", "melisma", "melismaEnd", "hideNotes", "unHideNotes", "default",
    "startGroup", "stopGroup", "harmonic", "deadNote", "xNotesOn", "xNotesOff", "normalsize", "small",
    "tiny", "teeny", "large", "huge", "segno", "coda", "fine", "section", "major", "minor", "ionian",
    "dorian", "phrygian", "lydian", "mixolydian", "aeolian", "locrian", "compressMMRests",
    "compressEmptyMeasures", "expandEmptyMeasures", "numericTimeSignature", "defaultTimeSignature",
    "mergeDifferentlyDottedOn", "mergeDifferentlyHeadedOn", "shiftOn", "shiftOff", "shiftOnn", "shiftOnnn",
    "textLengthOn", "textLengthOff", "markLengthOn", "markLengthOff", "once", "temporary", "single",
    "sustainOn", "sustainOff", "improvisationOn", "improvisationOff",
}
POST_MARKS = NO_ARG - {"once", "temporary", "single", "voiceOne", "voiceTwo", "voiceThree", "voiceFour",
                       "oneVoice", "default", "autoBeamOff", "autoBeamOn", "break", "noBreak", "pageBreak",
                       "noPageBreak", "major", "minor", "ionian", "dorian", "phrygian", "lydian", "mixolydian",
                       "aeolian", "locrian", "hideNotes", "unHideNotes"}
SKIP_BLOCK = {"layout", "midi", "paper", "with", "addlyrics", "lyricmode", "lyrics", "chordmode", "chords",
              "figuremode", "figures", "drummode", "drums"}
STAFF_GROUPS = ("StaffGroup", "ChoirStaff", "GrandStaff", "PianoStaff")
NOT_MUSIC_CONTEXTS = ("Lyrics", "ChordNames", "FiguredBass", "Dynamics", "NoteNames", "TabStaff", "DrumStaff",
                      "RhythmicStaff", "FretBoards")
MODE_KEY = {"major": 0, "ionian": 0, "minor": 3, "aeolian": 3, "dorian": 2, "mixolydian": 1, "lydian": -1,
            "phrygian": 4, "locrian": 5}
TOP_CMDS = ("score", "book", "bookpart", "header", "paper", "layout", "version", "language", "include")


class Reader:
    def __init__(self, text: str, tag_position: dict | None = None):
        self.toks = tokenize(text)
        self.newlines = [k for k, ch in enumerate(text) if ch == "\n"]
        self.warn: list[str] = []
        self.unknown: dict = {}
        self.vars: dict = {}
        self.meta: dict = {}
        self.title = ""
        self.names = _names("nederlands")
        self.version = ""
        self.staves: list[_Staff] = []
        self.read_tokens = 0
        self.depth = 0
        self.tag_mode: dict = {}
        self.tag_assumed: set = set()
        self.tag_user: dict = {}
        for k, v in (tag_position or {}).items():
            kk = str(k).lstrip("\\")
            if kk not in TAG_NAMES or v not in ("before", "after"):
                raise E.UsageError("tag_position maps \\sa, \\rpt, \\ligOn or \\ligOff to 'before' or 'after'.")
            self.tag_user[kk] = "next" if v == "before" else "post"
        self.n_events = 0
        self.scores = 0
        self.cur: _Staff | None = None
        self.last_dur = Fr(1, 4)
        self.last_dur_base = "4"      # the written duration, before dots, as LilyPond remembers it
        self.spacer_warned = False
        self.mensural_file = "MensuralVoice" in text or "MensuralStaff" in text
        self.col_helper = False
        self.once = False
        self.stem_down_run = False    # True between \stemDown and \stemNeutral
        self.rest_staff_run: int | None = None  # persistent Rest.staff-position, or None for the default
        self.next_event: dict = {}
        self.break_positions: list = []

    # -- helpers ---------------------------------------------------------------------------
    def line(self, tok: Tok | None) -> int:
        return 0 if tok is None else bisect.bisect_left(self.newlines, tok.pos) + 1

    def w(self, msg: str, tok: Tok | None = None):
        if len(self.warn) < 500:
            self.warn.append((f"Line {self.line(tok)}: " if tok is not None else "") + msg)

    def _enter(self):
        self.depth += 1
        if self.depth > MAX_DEPTH:
            raise E.LimitExceeded("The LilyPond file nests too deeply (or a variable uses itself).")

    def _tick(self):
        self.read_tokens += 1
        if self.read_tokens > MAX_EXPANDED:
            raise E.LimitExceeded("The LilyPond file expands to too much music (variables used too often).")

    def is_pitch(self, t: Tok | None) -> bool:
        return t is not None and t.kind == "word" and t.val in self.names

    # -- skipping --------------------------------------------------------------------------
    def skip_balanced(self, s: _Stream):
        """s at '{', '<<' or '<': skip to the match."""
        tok = s.next()
        open_, close = {"{": ("{", "}"), "<<": ("<<", ">>"), "<": ("<", ">")}[tok.val]
        depth = 1
        while depth:
            t = s.next()
            if t is None:
                raise E.InputRejected(f"The LilyPond file has a '{open_}' that is never closed (line {self.line(tok)}).")
            self._tick()
            if t.kind == "punct" and t.val == open_:
                depth += 1
            elif t.kind == "punct" and t.val == close:
                depth -= 1

    def skip_markup(self, s: _Stream, budget: int = 50):
        for _ in range(budget):
            t = s.peek()
            if t is None:
                return
            if t.kind == "punct" and t.val == "{":
                self.skip_balanced(s)
                return
            s.next()
            if t.kind != "cmd":
                return

    def skip_arg(self, s: _Stream):
        """One argument of a command: a block, a markup, a string, a number, a Scheme value, a word."""
        t = s.peek()
        if t is None:
            return
        if t.kind == "punct" and t.val in ("{", "<<"):
            self.skip_balanced(s)
        elif t.kind == "cmd" and t.val in ("markup", "markuplist"):
            s.next()
            self.skip_markup(s)
        else:
            s.next()

    def skip_path(self, s: _Stream):
        """A property path: Grob, Context.Grob, Grob.prop.sub, or Grob #'prop."""
        for _ in range(12):
            t = s.peek()
            if t is None or t.kind not in ("word", "scheme", "str"):
                return
            s.next()
            if t.kind == "scheme":
                return
            if s.at("punct", "."):
                s.next()
                continue
            if s.at("scheme") and s.peek().val.startswith("#'"):
                continue
            return

    def markup_text(self, s: _Stream) -> str:
        t = s.peek()
        if t is None:
            return ""
        if t.kind == "str":
            s.next()
            return t.val
        start = s.i
        self.skip_markup(s)
        return " ".join(x.val for x in s.t[start:s.i] if x.kind in ("str", "word")).strip()

    # -- top level -------------------------------------------------------------------------
    def run(self) -> Edition:
        self.top(_Stream(self.toks))
        if not any(st.events for st in self.staves):
            raise E.InputRejected("The LilyPond file has no notes or rests that Lodovico could read.")
        for t in sorted(self.tag_assumed):
            self.warn.append(f"TAG_PLACEMENT_ASSUMED: \\{t} is not defined in this file; it was read as a mark "
                             "on the note before it. Send the file that defines it (or set tag_position).")
        for name, u in sorted(self.unknown.items()):
            self.warn.append(f"UNKNOWN_COMMAND: \\{name} ({u['count']}x, first on line {u['first_line']}) was ignored.")
        staves = {st.sid: {"name": st.name, "events": st.events, "clefs": st.clefs, "timesigs": st.timesigs,
                           "measures": st.mno - (1 if st.mpos == 0 and st.mno > 1 else 0)}
                  for st in self.staves if st.events}
        meta = dict(self.meta)
        meta["lilypond_version"] = self.version
        meta["unknown_commands"] = {k: v["count"] for k, v in self.unknown.items()}
        meta["tag_placement"] = dict(self.tag_mode)
        return Edition(title=self.title, meta=meta, staves=staves, warnings=self.warn,
                       fmt="lilypond-" + (self.version or "?"))

    def block(self, s: _Stream) -> _Stream | None:
        """s at '{': skip the block and return a stream over its inside."""
        if not s.at("punct", "{"):
            return None
        start = s.i
        self.skip_balanced(s)
        return _Stream(s.t, start + 1, s.i - 1)

    def top(self, s: _Stream):
        while s.peek() is not None:
            t = s.peek()
            self._tick()
            if t.kind in ("word", "str") and s.at("punct", "=", 1):
                self.assign(s)
                continue
            if t.kind == "scheme":
                s.next()
                continue
            if t.kind == "cmd" and t.val in TOP_CMDS + ("markup", "markuplist", "midi"):
                s.next()
                v = t.val
                if v == "version":
                    if s.at("str"):
                        self.version = s.next().val[:20]
                elif v == "language":
                    self.set_language(s)
                elif v == "include":
                    f = s.next()
                    self.w(f"\\include \"{(f.val if f else '')[:80]}\" was not followed (definitions in it are "
                           "unknown here).", t)
                elif v == "header":
                    self.header(s)
                elif v in ("paper", "layout", "midi"):
                    self.block(s)
                elif v in ("book", "bookpart"):
                    inner = self.block(s)
                    if inner is not None:
                        self._enter()
                        self.top(inner)
                        self.depth -= 1
                elif v == "score":
                    inner = self.block(s)
                    if inner is not None:
                        self.score(inner, t)
                else:
                    self.skip_markup(s)
                continue
            # bare music at the top: an implicit score
            start = s.i
            self.music_extent(s)
            self.score(_Stream(s.t, start, s.i), t)

    def music_extent(self, s: _Stream):
        """Skip one top-level music expression (to the end of its first block)."""
        for _ in range(MAX_TOKENS):
            t = s.peek()
            if t is None:
                return
            if t.kind == "punct" and t.val in ("{", "<<"):
                self.skip_balanced(s)
                return
            if t.kind in ("word", "str") and s.at("punct", "=", 1):
                return
            s.next()

    def score(self, s: _Stream, tok: Tok):
        self.scores += 1
        if self.scores > 1:
            self.w("A second \\score was not read (only the first is).", tok)
            return
        while s.peek() is not None:
            t = s.peek()
            if t.kind == "cmd" and t.val == "header":
                s.next()
                self.header(s)
            elif t.kind == "cmd" and t.val in ("layout", "midi"):
                s.next()
                self.block(s)
            else:
                before = s.i
                self.music(s, {"kind": "abs"})
                if s.i == before:
                    s.next()

    def set_language(self, s: _Stream):
        if s.at("str"):
            self.names = _names(s.next().val.strip().lower())

    def header(self, s: _Stream):
        h = self.block(s)
        while h is not None and h.peek() is not None:
            t = h.next()
            if not (t.kind == "word" and h.at("punct", "=")):
                continue
            h.next()
            v = h.peek()
            if v is None:
                break
            val = ""
            if v.kind == "str":
                h.next()
                val = v.val
            elif v.kind == "cmd" and v.val in ("markup", "markuplist"):
                h.next()
                val = self.markup_text(h)
            elif v.kind == "scheme":
                h.next()
                val = v.val[2:-1] if v.val.startswith('#"') and len(v.val) > 2 else ""
            else:
                self.skip_arg(h)
            if val:
                self.meta[t.val] = val[:500]
                if t.val == "title":
                    self.title = val[:500]

    def assign(self, s: _Stream):
        name_tok = s.next()
        s.next()                                   # '='
        start = s.i
        t = s.peek()
        if t is None:
            return
        if t.kind in ("str", "num", "scheme"):
            s.next()
        elif t.kind == "punct" and t.val in ("{", "<<"):
            self.skip_balanced(s)
        elif t.kind == "punct" and t.val in ("-", "^", "_") or t.kind == "cmd" and t.val in (
                "markup", "markuplist", "once", "temporary", "override", "set", "revert", "unset", "tweak",
                "[", "]", "(", ")", "omit", "hide"):
            self.event_value(s)
        else:
            # a music expression (\relative c' { }, \new Staff ...): up to the end of its block
            # or the next statement
            first = True
            while s.peek() is not None:
                u = s.peek()
                if not first and ((u.kind in ("word", "str") and s.at("punct", "=", 1)) or
                                  (u.kind == "cmd" and u.val in TOP_CMDS)):
                    break
                first = False
                if u.kind == "punct" and u.val in ("{", "<<"):
                    self.skip_balanced(s)
                    break
                s.next()
        self.vars[name_tok.val] = (start, s.i)
        if name_tok.val in TAG_NAMES:
            self.tag_mode[name_tok.val] = self.classify(self.toks[start:s.i])
        if name_tok.val == "col":
            raw = " ".join(t.val for t in self.toks[start:s.i])
            if "blackpetrucci" in raw and "NoteHead.style" in raw:
                self.col_helper = True

    def event_value(self, s: _Stream):
        """The value of a definition that is a post-event (-\\markup "sa", -\\tweak ... -\\markup ...,
        \\[) or a property change (\\once \\override Grob.prop = #value): just that, not the music
        after it."""
        for _ in range(50):
            t = s.peek()
            if t is None:
                return
            if t.kind == "punct" and t.val in ("-", "^", "_"):
                s.next()
                continue
            if t.kind == "cmd" and t.val in ("markup", "markuplist"):
                s.next()
                self.skip_markup(s)
            elif t.kind == "cmd" and t.val == "tweak":
                s.next()
                self.skip_path(s)
                self.skip_arg(s)
                continue
            elif t.kind == "cmd" and t.val in ("once", "temporary"):
                s.next()
                continue
            elif t.kind == "cmd" and t.val in ("override", "set"):
                s.next()
                for _ in range(20):
                    u = s.peek()
                    if u is None or (u.kind == "punct" and u.val == "="):
                        break
                    s.next()
                if s.at("punct", "="):
                    s.next()
                    self.skip_arg(s)
            elif t.kind == "cmd" and t.val in ("revert", "unset", "omit", "hide"):
                s.next()
                self.skip_path(s)
            else:
                s.next()
            if not (s.at("punct", "-") or s.at("punct", "^") or s.at("punct", "_")):
                return

    @staticmethod
    def classify(toks: list[Tok]) -> str:
        """How an edition tag is defined -> 'next' (goes with the note after it), 'post' (with the
        note before) or 'unknown'."""
        if not toks:
            return "unknown"
        raw = " ".join(t.val for t in toks)
        first = toks[0]
        if "define-music-function" in raw:
            return "next"
        if "define-event-function" in raw or ("make-music" in raw and "Event" in raw):
            return "post"
        if first.kind == "punct" and first.val in ("-", "^", "_"):
            return "post"
        if first.kind == "cmd" and first.val in ("[", "]", "markup"):
            return "post"
        if any(t.kind == "cmd" and t.val in ("override", "once", "set", "tweak", "hide", "omit", "temporary",
                                              "revert", "unset") for t in toks):
            return "next"
        return "unknown"

    # -- music structure -------------------------------------------------------------------
    def new_staff(self, name: str = "") -> _Staff:
        if len(self.staves) >= 200:
            raise E.LimitExceeded("The LilyPond file has too many staves.")
        st = _Staff(str(len(self.staves) + 1), name)
        self.staves.append(st)
        return st

    def staff(self) -> _Staff:
        if self.cur is None:
            self.cur = self.new_staff()
        return self.cur

    def var_stream(self, name: str) -> _Stream:
        a, b = self.vars[name]
        return _Stream(self.toks, a, b)

    def makes_staff(self, s: _Stream, budget: int = 5) -> bool:
        """Does the element at s make a staff of its own (\\new Staff, a staff group, or a
        variable holding one)?"""
        t = s.peek()
        if t is None or t.kind != "cmd" or budget <= 0:
            return False
        if t.val in ("new", "context"):
            ty = s.peek(1)
            return ty is not None and ty.kind == "word" and ty.val.endswith("Staff") and ty.val not in NOT_MUSIC_CONTEXTS \
                or ty is not None and ty.val in STAFF_GROUPS
        if t.val in self.vars and t.val not in TAG_NAMES:
            return self.makes_staff(self.var_stream(t.val), budget - 1)
        return False

    def not_music_context(self, s: _Stream) -> bool:
        t, ty = s.peek(), s.peek(1)
        return t is not None and t.kind == "cmd" and t.val in ("new", "context") and ty is not None \
            and ty.val in NOT_MUSIC_CONTEXTS

    def music(self, s: _Stream, mode: dict):
        """Read one music expression from s."""
        self._enter()
        try:
            self._music(s, mode)
        finally:
            self.depth -= 1

    def seq(self, s: _Stream, mode: dict, open_tok: Tok):
        """s just after '{': the items up to the closing brace."""
        while True:
            t = s.peek()
            if t is None:
                raise E.InputRejected(f"The LilyPond file has a '{{' that is never closed (line {self.line(open_tok)}).")
            if t.kind == "punct" and t.val == "}":
                s.next()
                return
            before = s.i
            self.music(s, mode)
            if s.i == before:
                s.next()

    def simultaneous(self, s: _Stream, mode: dict, open_tok: Tok):
        """s just after '<<': every element that makes a staff is read; of the plain voices in
        one staff only the first."""
        home = self.cur
        voices = 0
        while True:
            t = s.peek()
            if t is None:
                raise E.InputRejected(f"The LilyPond file has a '<<' that is never closed (line {self.line(open_tok)}).")
            if t.kind == "punct" and t.val == ">>":
                s.next()
                break
            if t.kind == "cmd" and t.val == "\\":
                s.next()
                continue
            if self.makes_staff(s) or self.not_music_context(s):
                before = s.i
                self.music(s, mode)
                self.cur = home
                if s.i == before:
                    s.next()
                continue
            if t.kind in ("scheme",) or (t.kind == "cmd" and t.val in ("set", "override", "once", "tweak",
                                                                        "unset", "revert", "omit", "hide")):
                before = s.i
                self.music(s, mode)
                if s.i == before:
                    s.next()
                continue
            # Zero-duration settings are not voices. Counting them used to skip the real music
            # in a MensuralVoice that starts with tempo, clef and cadenzaOn.
            if t.kind == "cmd" and t.val in ("tempo", "clef", "key", "time", "cadenzaOn", "cadenzaOff",
                                             "undo", "stemUp", "stemDown", "stemNeutral"):
                before = s.i
                self.music(s, mode)
                if s.i == before:
                    s.next()
                continue
            if t.kind == "cmd" and t.val == "global" and "global" in self.vars:
                before = s.i
                self.music(s, mode)
                if s.i == before:
                    s.next()
                continue
            if t.kind == "cmd" and t.val == "breaks" and self._is_breaks_var():
                self._read_breaks()
                s.next()
                continue
            voices += 1
            if voices == 1:
                before = s.i
                self.music(s, mode)
                if s.i == before:
                    s.next()
                if home is not None:
                    self.cur = home
            else:
                if voices == 2:
                    self.w("More than one voice in a staff; only the first is read.", t)
                before = s.i
                self.skip_one(s)
                if s.i == before:
                    s.next()

    def _is_breaks_var(self) -> bool:
        """True when breaks holds only spacer rests, durations and \\break commands."""
        if "breaks" not in self.vars:
            return False
        a, b = self.vars["breaks"]
        toks = self.toks[a:b]
        i = 0
        if i < len(toks) and toks[i].kind == "punct" and toks[i].val == "{":
            i += 1
        if toks and toks[-1].kind == "punct" and toks[-1].val == "}":
            toks = toks[:len(toks) - (0 if i == 0 else 0)]
        saw = False
        while i < len(toks):
            t = toks[i]
            if t.kind == "punct" and t.val in ("{", "}"):
                i += 1
                continue
            if t.kind == "word" and t.val == "s":
                saw = True
                i += 1
                if i < len(toks) and toks[i].kind == "num":
                    i += 1
                elif i < len(toks) and toks[i].kind == "cmd" and toks[i].val in ("breve", "longa", "maxima"):
                    i += 1
                while i < len(toks) and toks[i].kind == "punct" and toks[i].val == ".":
                    i += 1
                if i < len(toks) and toks[i].kind == "punct" and toks[i].val == "*":
                    i += 1
                    if i < len(toks) and toks[i].kind == "num":
                        i += 1
                    if i + 1 < len(toks) and toks[i].kind == "punct" and toks[i].val == "/" and toks[i + 1].kind == "num":
                        i += 2
                continue
            if t.kind == "cmd" and t.val == "break":
                saw = True
                i += 1
                continue
            return False
        return saw

    def _read_breaks(self) -> None:
        """Save break positions from the exporter's breaks variable; do not add spacer rests."""
        a, b = self.vars["breaks"]
        sub = _Stream(self.toks, a, b)
        length = Fr(0)
        while sub.peek() is not None:
            t = sub.peek()
            if t.kind == "word" and t.val == "s":
                sub.next()
                d = self.duration(sub, Fr(1))
                length += d or Fr(1)
                continue
            if t.kind == "cmd" and t.val == "break":
                sub.next()
                self.break_positions.append(length)
                continue
            sub.next()

    def skip_one(self, s: _Stream):
        """Skip one music element (a voice that is not read)."""
        for _ in range(MAX_TOKENS):
            t = s.peek()
            if t is None:
                return
            if t.kind == "punct" and t.val in ("{", "<<"):
                self.skip_balanced(s)
                return
            if (t.kind == "punct" and t.val in (">>", "}")) or (t.kind == "cmd" and t.val == "\\"):
                return
            s.next()
            if t.kind == "cmd" and t.val in self.vars and t.val not in TAG_NAMES:
                return
            if t.kind == "cmd" and t.val in ("new", "context"):
                if s.at("word"):
                    s.next()
                if s.at("punct", "="):
                    s.next()
                    s.next()
                if s.at("cmd", "with"):
                    s.next()
                    self.block(s)

    def _music(self, s: _Stream, mode: dict):
        t = s.peek()
        if t is None:
            return
        self._tick()
        if t.kind == "punct":
            v = t.val
            s.next()
            if v == "{":
                self.seq(s, mode, t)
            elif v == "<<":
                self.simultaneous(s, mode, t)
            elif v == "<":
                s.i -= 1
                self.chord(s, mode)
            elif v == "|":
                st = self.staff()
                if st.mpos != 0 and not st.cadenza:
                    self.w(f"Bar check failed in measure {st.mno} of staff {st.sid} ({st.mpos} of a whole note "
                           "into the measure).", t)
            elif v in ("-", "^", "_"):
                self.after_direction(s)
            elif v == "~":
                self.tie_last()
            return
        if t.kind == "word":
            if t.val in ("r", "R", "s"):
                self.rest(s, mode)
            elif t.val == "q":
                self.chord_repeat(s, mode)
            elif t.val in self.names:
                self.note(s, mode)
            else:
                s.next()
                self.w(f"'{t.val[:30]}' is not a note name here; ignored.", t)
            return
        if t.kind == "cmd":
            if t.val in ("breve", "longa", "maxima") and self.cur is not None and self.cur.last_pitch is not None:
                self.repeat_pitch(s, mode)
                return
            self.command(s, mode)
            return
        if t.kind == "num" and self.cur is not None and self.cur.last_pitch is not None:
            # LilyPond may omit a repeated pitch: d2 4 4 1
            self.repeat_pitch(s, mode)
            return
        s.next()                                   # a number, string or Scheme value on its own

    def new_context(self, s: _Stream, mode: dict, t: Tok):
        typ = s.next().val if s.at("word") else ""
        cid = ""
        if s.at("punct", "="):
            s.next()
            u = s.next()
            cid = u.val if u is not None and u.kind in ("str", "word") else ""
        name = ""
        if s.at("cmd", "with"):
            s.next()
            w_ = self.block(s)
            toks = w_.t[w_.i:w_.end] if w_ is not None else []
            for k, x in enumerate(toks[:-2]):
                if x.kind == "word" and x.val in ("instrumentName", "shortInstrumentName") and toks[k + 1].val == "=":
                    y = toks[k + 2]
                    val = y.val if y.kind == "str" else (y.val[2:-1] if y.kind == "scheme" and y.val.startswith('#"') else "")
                    if val and (x.val == "instrumentName" or not name):
                        name = val[:100]
        if typ in NOT_MUSIC_CONTEXTS:
            if typ in ("TabStaff", "DrumStaff", "RhythmicStaff"):
                self.w(f"A {typ} was left out.", t)
            self.skip_one(s)
            return
        if typ.endswith("Staff") and typ not in STAFF_GROUPS:
            prev = self.cur
            var_name = s.peek().val if s.at("cmd") and s.peek().val in self.vars else ""
            self.cur = self.new_staff(name or cid or var_name)
            self.music(s, mode)
            self.cur = prev
            return
        self.music(s, mode)                        # Voice, staff groups, Score ...

    # -- commands --------------------------------------------------------------------------
    def command(self, s: _Stream, mode: dict):
        t = s.next()
        v = t.val
        if v in TAG_NAMES:
            self.tag(v, t)
            return
        if v in ("[", "]"):
            # Edition files with a MensuralVoice put \[ before the first note of the ligature.
            if self.mensural_file and v == "[":
                self.staff().pre_tags.append("\\ligOn")
            elif self.mensural_file and v == "]":
                self.tag_post("ligOff", t)
            else:
                self.tag_post("ligOn" if v == "[" else "ligOff", t)
            return
        if v == "col" and self.col_helper:
            self.music(s, mode)
            st = self.staff()
            if st.events:
                st.events[-1].colored = True
            return
        if v in ("(", ")", "<", ">", "!", "=", "\\"):
            return
        if v in self.vars:
            sub = self.var_stream(v)
            self._enter()
            try:
                if self.cur is None and not self.makes_staff(sub):
                    self.cur = self.new_staff(v)
                while sub.peek() is not None:
                    before = sub.i
                    self.music(sub, mode)
                    if sub.i == before:
                        sub.next()
            finally:
                self.depth -= 1
            return
        if v == "relative":
            ref = Pitch(3 * 7 + 3, 0)              # no start pitch: the first note is as absolute (from f)
            if self.is_pitch(s.peek()):
                ref = self.pitch_abs(s)
            self.music(s, {**mode, "kind": "rel", "ref": ref})
            return
        if v == "fixed":
            p = self.pitch_abs(s) if self.is_pitch(s.peek()) else Pitch(28, 0)
            self.music(s, {**mode, "kind": "fixed", "oct": p.step // 7})
            return
        if v == "absolute":
            self.music(s, {**mode, "kind": "abs"})
            return
        if v == "transpose":
            a = self.pitch_abs(s) if self.is_pitch(s.peek()) else None
            b = self.pitch_abs(s) if self.is_pitch(s.peek()) else None
            if a is None or b is None:
                self.w("\\transpose without two pitches; read untransposed.", t)
                self.music(s, mode)
                return
            ds, dm = b.step - a.step, b.midi() - a.midi()
            if "tr" in mode:
                ds, dm = ds + mode["tr"][0], dm + mode["tr"][1]
            self.w(f"\\transpose: pitches read transposed ({dm:+d} semitones).", t)
            self.music(s, {**mode, "tr": (ds, dm)})
            return
        if v in ("new", "context"):
            self.new_context(s, mode, t)
            return
        if v in ("tuplet", "times"):
            self.tuplet(s, mode, t)
            return
        if v in ("grace", "acciaccatura", "appoggiatura", "slashedGrace"):
            self.w(f"\\{v} notes were left out.", t)
            self.skip_one(s)
            return
        if v == "afterGrace":
            if s.at("scheme") or s.at("num"):
                s.next()
            self.music(s, mode)
            self.w("\\afterGrace notes were left out.", t)
            self.skip_one(s)
            return
        if v == "repeat":
            self.repeat(s, mode, t)
            return
        if v == "clef":
            a = s.next()
            name = a.val if a is not None and a.kind in ("str", "word") else ""
            ct = clef_type(name)
            if ct is None:
                self.w(f"Clef '{name[:30]}' is not one Lodovico knows; ignored.", t)
                return
            st = self.staff()
            st.clefs.append({"measure": st.mno, "onset": str(st.onset), "type": ct, "lilypond": name[:40]})
            return
        if v == "time":
            self.time(s, t)
            return
        if v == "partial":
            d = self.duration(s, None)
            st = self.staff()
            if d is not None and st.mpos == 0 and d < st.mlen:
                st.mpos = st.mlen - d
            return
        if v == "key":
            self.key(s, t)
            return
        if v == "cadenzaOn":
            self.staff().cadenza = True
            if not self.mensural_file:
                self.w("\\cadenzaOn: measures are not counted until \\cadenzaOff.", t)
            return
        if v == "cadenzaOff":
            self.staff().cadenza = False
            return
        if v in ("override", "set"):
            self.override(s, v)
            return
        if v in ("stemUp", "stemDown", "stemNeutral"):
            if v == "stemDown":
                self.next_event["stem_down"] = True
                if not self.once:
                    # \stemDown without \once holds for every following note until
                    # \stemNeutral or \stemUp (Lodovico no longer writes this form, but other files may use it).
                    self.stem_down_run = True
            elif not self.once:
                self.stem_down_run = False
            self.once = False
            return
        if v == "once":
            self.once = True
            return
        if v in ("omit", "hide"):
            start = s.i
            self.skip_path(s)
            path = "".join(tok.val for tok in s.t[start:s.i])
            if self.once and "AccidentalSuggestion" in path:
                self.next_event["accidentals_hidden"] = True
            self.once = False
            return
        if v in ("revert", "unset", "undo", "accidentalStyle"):
            start = s.i
            self.skip_path(s)
            # staff-position is tokenized as staff - position. skip_path stops
            # at the hyphen, so keep reading a hyphenated property name.
            while s.at("punct", "-") and s.at("word", None, 1):
                s.next()
                s.next()
            path = "".join(tok.val for tok in s.t[start:s.i])
            if v == "revert" and "Rest" in path and "position" in path:
                self.rest_staff_run = None
            return
        if v == "tweak":
            self.skip_path(s)
            self.skip_arg(s)
            return
        if v in ("bar", "mark", "jump", "textMark", "sectionLabel", "include", "version"):
            if s.at("cmd", "default"):
                s.next()
            else:
                self.skip_arg(s)
            if v == "include":
                self.w("An \\include was not followed.", t)
            return
        if v == "tempo":
            if s.at("str"):
                s.next()
            elif s.at("cmd", "markup"):
                s.next()
                self.skip_markup(s)
            if s.at("num"):
                s.next()
                while s.at("punct", "."):
                    s.next()
                if s.at("punct", "="):
                    s.next()
                    for _ in range(3):
                        if s.at("num") or s.at("punct", "-"):
                            s.next()
            return
        if v in ("markup", "markuplist"):
            self.skip_markup(s)
            return
        if v in SKIP_BLOCK or v == "lyricsto":
            if v == "lyricsto" and s.at("str"):
                s.next()
            if s.at("punct", "{"):
                self.skip_balanced(s)
            elif s.at("cmd") and s.peek().val in self.vars:
                s.next()
            return
        if v == "language":
            self.set_language(s)
            return
        if v == "header":
            self.header(s)
            return
        if v in ("sequential", "simultaneous"):
            if s.at("punct", "{"):
                open_tok = s.next()
                (self.seq if v == "sequential" else self.simultaneous)(s, mode, open_tok)
            return
        if v in ("breve", "longa", "maxima"):
            if self.cur is not None and self.cur.last_pitch is not None:
                s.i -= 1
                self.repeat_pitch(s, mode)
                return
            self.w(f"A stray \\{v}; ignored.", t)
            return
        if v in NO_ARG:
            if v == "once":
                self.once = True
            return
        u = self.unknown.setdefault(v, {"count": 0, "first_line": self.line(t)})
        u["count"] += 1

    def tuplet(self, s: _Stream, mode: dict, t: Tok):
        num = den = None
        if s.at("str"):
            try:
                num, den = (int(x) for x in s.next().val.split("/"))
            except ValueError:
                num = den = None
        elif s.at("num") and s.at("punct", "/", 1) and s.at("num", None, 2):
            num = int(s.next().val)
            s.next()
            den = int(s.next().val)
        elif s.at("scheme"):
            s.next()
        if s.at("num"):
            s.next()                               # the span of the tuplet bracket
            while s.at("punct", "."):
                s.next()
        if not num or not den or num > 1000 or den > 1000:
            self.w("A tuplet whose ratio could not be read; durations kept as written.", t)
            self.music(s, mode)
            return
        ratio = Fr(den, num) if t.val == "tuplet" else Fr(num, den)
        self.w(f"A tuplet {num}/{den}: durations scaled by {ratio}.", t)
        self.music(s, {**mode, "scale": mode.get("scale", Fr(1)) * ratio})

    def repeat(self, s: _Stream, mode: dict, t: Tok):
        kind = s.next().val if (s.at("word") or s.at("str")) else "volta"
        n = min(int(s.next().val), 64) if s.at("num") else 2
        if kind == "unfold":
            start = s.i
            for _ in range(max(n, 1)):
                s.i = start
                self.music(s, mode)
            return
        self.w(f"\\repeat {kind} read once, as printed.", t)
        self.music(s, mode)
        if s.at("cmd", "alternative"):
            s.next()
            inner = self.block(s)
            if inner is not None:
                if inner.peek() is not None:
                    self.music(inner, mode)
                self.w("Of the \\alternative endings only the first was read.", t)

    def time(self, s: _Stream, t: Tok):
        st = self.staff()
        if s.at("scheme"):
            s.next()
        while s.at("num") and s.at("punct", ",", 1):
            s.next()
            s.next()
        if not (s.at("num") and s.at("punct", "/", 1) and s.at("num", None, 2)):
            self.w("A \\time that could not be read; ignored.", t)
            return
        n_ = int(s.next().val)
        s.next()
        d_ = int(s.next().val)
        if not (0 < d_ <= 128 and 0 < n_ <= 1000):
            self.w("An impossible time signature; ignored.", t)
            return
        if st.mpos != 0 and not st.cadenza:
            self.w(f"A time signature in the middle of measure {st.mno}; it starts a new measure.", t)
            st.mno += 1
            st.mpos = Fr(0)
            st.state = {}
        st.mlen = Fr(n_, d_)
        st.timesigs.append({"measure": st.mno, "n": str(n_), "d": str(d_)})

    def key(self, s: _Stream, t: Tok):
        if not self.is_pitch(s.peek()):
            self.skip_arg(s)
            return
        p = self.pitch_abs(s)
        m = s.next().val if s.at("cmd") else "major"
        shift = MODE_KEY.get(m)
        if shift is None:
            self.w(f"A \\key mode '{m[:20]}' Lodovico does not know; read as major.", t)
            shift = 0
        n_sharps = p.tpc() - 14 - shift
        key: dict = {}
        order = "fcgdaeb" if n_sharps > 0 else "beadgcf"
        for k in range(min(abs(n_sharps), 14)):
            step = LETTERS.index(order[k % 7])
            key[step] = key.get(step, 0) + (1 if n_sharps > 0 else -1)
        self.staff().key = key

    def _read_path(self, s: _Stream) -> str:
        path = []
        for _ in range(20):
            u = s.peek()
            if u is None or (u.kind == "punct" and u.val == "="):
                break
            if u.kind not in ("word", "scheme", "str", "punct"):
                break
            path.append(s.next().val)
            if s.at("punct", "."):
                continue
            if u.kind == "punct" and u.val == ".":
                continue
            if s.peek() is not None and s.peek().kind == "word":
                continue
            if s.at("scheme") and s.peek().val.startswith("#'"):
                continue
            break
        return "".join(path)

    def _scheme_number(self, tok: Tok | None):
        """A simple Scheme number: integer, decimal or fraction. Never evaluates Scheme."""
        if tok is None or tok.kind != "scheme":
            return None
        m = re.fullmatch(r"#([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:/\d+)?)", tok.val)
        if not m:
            return None
        raw = m.group(1)
        try:
            if "/" in raw:
                return Fr(raw)
            if "." in raw:
                return float(raw)
            return int(raw)
        except (ValueError, ZeroDivisionError):
            return None

    def override(self, s: _Stream, v: str):
        path = []
        for _ in range(20):
            u = s.peek()
            if u is None or (u.kind == "punct" and u.val == "="):
                break
            path.append(s.next().val)
        if not s.at("punct", "="):
            return
        s.next()
        val = s.peek()
        path_s = "".join(path)
        if v == "set" and val is not None and "instrumentName" in path and self.cur is not None and not self.cur.name:
            if val.kind == "str":
                self.cur.name = val.val[:100]
            elif val.kind == "scheme" and val.val.startswith('#"'):
                self.cur.name = val.val[2:-1][:100]
        num = self._scheme_number(val)
        if "Rest" in path and "staff-position" in path_s and num is not None:
            if self.once:
                self.next_event["rest_staff_position"] = int(num)
            else:
                self.rest_staff_run = int(num)
        elif self.once:
            if "Accidental" in path and "Y-offset" in path_s and num is not None:
                self.next_event["accidental_offset"] = float(num)
            elif v == "set" and "suggestAccidentals" in path_s:
                self.next_event["accidentals_hidden"] = True
        self.once = False
        self.skip_arg(s)

    # -- tags ------------------------------------------------------------------------------
    def tag_where(self, name: str) -> str:
        where = self.tag_user.get(name) or self.tag_mode.get(name)
        if where in ("next", "post"):
            return where
        self.tag_assumed.add(name)
        self.tag_mode[name] = "assumed: post"
        return "post"

    def tag(self, name: str, t: Tok):
        if self.tag_where(name) == "next":
            self.staff().pre_tags.append("\\" + name)
        else:
            self.tag_post(name, t)

    def tag_post(self, name: str, t: Tok):
        st = self.staff()
        if not st.events:
            st.pre_tags.append("\\" + name)
            self.w(f"\\{name} before any note; given to the next note.", t)
            return
        st.events[-1].tags.append("\\" + name)

    def after_direction(self, s: _Stream):
        """After '-', '^' or '_': an articulation, a fingering, a string, a markup, a tweak or a tag."""
        t = s.peek()
        if t is None:
            return
        if t.kind == "cmd" and t.val in TAG_NAMES:
            s.next()
            self.tag_post(t.val, t)
        elif t.kind == "cmd" and t.val in ("markup", "markuplist"):
            s.next()
            self.skip_markup(s)
        elif t.kind == "cmd" and t.val == "tweak":
            s.next()
            self.skip_path(s)
            self.skip_arg(s)
            self.after_direction(s)
        elif t.kind == "str":
            s.next()
            if self.cur is not None and self.cur.events:
                self.cur.events[-1].tags.append(t.val[:80])
        elif t.kind == "punct" and t.val in ("{", "<<", "}", ">>"):
            return
        else:
            s.next()

    def tie_last(self):
        st = self.cur
        if st is not None and st.events and st.events[-1].kind == "note":
            st.events[-1].tie_next = True

    # -- notes -----------------------------------------------------------------------------
    def marks(self, s: _Stream) -> int:
        k = 0
        while s.peek() is not None and s.peek().kind == "punct" and s.peek().val in ("'", ",") and not s.peek().ws:
            k += 1 if s.next().val == "'" else -1
            if abs(k) > 12:
                raise E.InputRejected("A note with more than twelve octave marks.")
        return k

    def pitch_abs(self, s: _Stream) -> Pitch:
        """A pitch written absolutely (the start of \\relative, \\key, \\transpose, \\fixed)."""
        step, alter = self.names[s.next().val]
        return Pitch(3 * 7 + step + 7 * self.marks(s), alter)

    def read_pitch(self, s: _Stream, mode: dict, chord_ref: Pitch | None = None) -> tuple[Pitch, bool]:
        w = s.next()
        step, alter = self.names[w.val]
        k = self.marks(s)
        forced = False
        while s.peek() is not None and s.peek().kind == "punct" and s.peek().val in ("!", "?") and not s.peek().ws:
            s.next()
            forced = True
        kind = mode.get("kind", "abs")
        if kind == "rel":
            ref = chord_ref or mode["ref"]
            base = ref.step - ref.step % 7 + step
            if base - ref.step > 3:
                base -= 7
            elif ref.step - base > 3:
                base += 7
            p = Pitch(base + 7 * k, alter)
        elif kind == "fixed":
            p = Pitch(mode["oct"] * 7 + step + 7 * k, alter)
        else:
            p = Pitch(3 * 7 + step + 7 * k, alter)
        if s.at("punct", "=") and not s.peek().ws:
            s.next()                                   # an octave check: the octave it should be
            want = Pitch(3 * 7 + step + 7 * self.marks(s), alter)
            if kind != "abs" and want.step != p.step:
                self.w(f"An octave check moved a note by {(want.step - p.step) // 7:+d} octave(s).", w)
                p = want
        if kind == "rel" and chord_ref is None:
            mode["ref"] = Pitch(p.step, p.alter)
        if not 0 <= p.step <= 70:
            raise E.InputRejected(f"A note far outside any range (line {self.line(w)}).")
        if "tr" in mode:
            ds, dm = mode["tr"]
            q = Pitch(p.step + ds, 0)
            q.alter = p.midi() + dm - q.midi()
            if abs(q.alter) > 2:
                raise E.InputRejected(f"A transposition gives a triple accidental (line {self.line(w)}).")
            p = q
        return p, forced

    def duration(self, s: _Stream, default: Fr | None) -> Fr | None:
        t = s.peek()
        if t is not None and t.kind == "num":
            v = int(t.val)
            if v <= 0 or v > 1024 or v & (v - 1):
                raise E.InputRejected(f"A duration of {t.val[:6]} is no note value (line {self.line(t)}).")
            s.next()
            base = Fr(1, v)
            self.last_dur_base = str(v)
        elif t is not None and t.kind == "cmd" and t.val in ("breve", "longa", "maxima"):
            s.next()
            base = {"breve": Fr(2), "longa": Fr(4), "maxima": Fr(8)}[t.val]
            self.last_dur_base = t.val
        else:
            return default
        d, add, dots = base, base, 0
        while s.at("punct", ".") and not s.peek().ws:
            s.next()
            add /= 2
            d += add
            dots += 1
            if dots > 6:
                raise E.InputRejected(f"A note with more than six dots (line {self.line(t)}).")
        while s.at("punct", "*") and s.at("num", None, 1):
            s.next()
            a, b = int(s.next().val), 1
            if s.at("punct", "/") and s.at("num", None, 1):
                s.next()
                b = int(s.next().val)
            if not (0 < a <= 10_000 and 0 < b <= 10_000):
                raise E.InputRejected(f"An impossible duration multiplier (line {self.line(t)}).")
            d *= Fr(a, b)
        return d

    def post_events(self, s: _Stream):
        """Marks after a note: ties, slurs, beams, ligature brackets, articulations, tags."""
        for _ in range(200):
            t = s.peek()
            if t is None:
                return
            if t.kind == "punct" and t.val == "~":
                s.next()
                self.tie_last()
            elif t.kind == "punct" and t.val in ("(", ")", "[", "]"):
                s.next()
            elif t.kind == "punct" and t.val == ":":
                s.next()
                if s.at("num"):
                    s.next()
            elif t.kind == "punct" and t.val in ("-", "^", "_"):
                s.next()
                self.after_direction(s)
            elif t.kind == "cmd" and t.val in ("[", "]"):
                s.next()
                if self.mensural_file and t.val == "[":
                    # \[ after a note still starts the next ligature in a MensuralVoice file.
                    self.staff().pre_tags.append("\\ligOn")
                elif self.mensural_file and t.val == "]":
                    self.tag_post("ligOff", t)
                else:
                    self.tag_post("ligOn" if t.val == "[" else "ligOff", t)
            elif t.kind == "cmd" and t.val in ("(", ")", "<", ">", "!"):
                s.next()
            elif t.kind == "cmd" and t.val in TAG_NAMES:
                if self.tag_where(t.val) == "next":
                    return
                s.next()
                self.tag_post(t.val, t)
            elif t.kind == "cmd" and t.val in ("stemNeutral", "stemUp", "stemDown"):
                # Written straight after a note, these end (or start) a run of stems down.
                s.next()
                self.stem_down_run = t.val == "stemDown"
            elif t.kind == "cmd" and t.val in POST_MARKS:
                s.next()
            else:
                return

    def emit(self, ev: Event):
        st = self.staff()
        self.n_events += 1
        if self.n_events > MAX_EVENTS:
            raise E.LimitExceeded("The LilyPond file has too many notes and rests.")
        if ev.dur <= 0 or ev.dur > 64:
            raise E.InputRejected("A note or rest of an impossible length.")
        ev.measure, ev.onset, ev.staff = st.mno, st.onset, int(st.sid)
        if st.pre_tags:
            ev.tags = st.pre_tags + ev.tags
            st.pre_tags = []
        if self.stem_down_run and ev.kind == "note":
            ev.stem_down = True
        pending = self.next_event
        rest_written = None
        if ev.kind == "rest":
            if pending and "rest_staff_position" in pending:
                rest_written = pending["rest_staff_position"]
            elif self.rest_staff_run is not None:
                rest_written = self.rest_staff_run
        if ev.kind == "rest" and rest_written is None:
            rest_written = 0
        if rest_written is not None and ev.kind == "rest":
            # Undo the per-kind offset the exporter applies (see voice.lilypond_rest_staff_position),
            # so the value read back is the same "stored line minus 4" the voice held before export.
            kind = _REST_CLASS_BY_DURATION.get(self.last_dur_base, "")
            ev.rest_staff_position = rest_line_from_lilypond(kind, rest_written)
        if pending:
            if "rest_staff_position" in pending:
                pass
            if pending.get("stem_down"):
                ev.stem_down = True
            if pending.get("accidentals_hidden"):
                ev.accidentals_hidden = True
            if "accidental_offset" in pending:
                ev.accidental_offset = pending["accidental_offset"]
            if pending.get("colored"):
                ev.colored = True
            self.next_event = {}
        if ev.kind == "note" and st.events and st.events[-1].kind == "note" and st.events[-1].tie_next:
            ev.tie_prev = True
        st.events.append(ev)
        st.onset += ev.dur
        if not st.cadenza:
            st.mpos += ev.dur
            while st.mpos >= st.mlen > 0:
                st.mpos -= st.mlen
                st.mno += 1
                st.state = {}
                if st.mno > MAX_MEASURES:
                    raise E.LimitExceeded("The LilyPond file has too many measures.")

    def printed(self, p: Pitch, forced: bool) -> str | None:
        """The accidental the edition prints on this note (key signature and accidentals earlier
        in the measure, LilyPond's default style), or None."""
        st = self.staff()
        cur = st.state.get(p.step, st.key.get(p.step % 7, 0))
        st.state[p.step] = p.alter
        return ACC_NAME.get(p.alter) if (p.alter != cur or forced) else None

    def value(self, s: _Stream, mode: dict) -> Fr:
        d = self.duration(s, self.last_dur)
        self.last_dur = d
        return d * mode.get("scale", Fr(1))

    def note(self, s: _Stream, mode: dict):
        p, forced = self.read_pitch(s, mode)
        d = self.value(s, mode)
        st = self.staff()
        st.last_pitch, st.last_forced = p, forced
        self.emit(Event("note", 0, Fr(0), d, pitch=p.midi(), tpc=p.tpc(), accid=self.printed(p, forced), tags=[]))
        self.post_events(s)

    def repeat_pitch(self, s: _Stream, mode: dict):
        """A duration with no pitch name repeats the previous note's pitch."""
        st = self.staff()
        p, forced = st.last_pitch, False
        d = self.value(s, mode)
        self.emit(Event("note", 0, Fr(0), d, pitch=p.midi(), tpc=p.tpc(), accid=self.printed(p, forced), tags=[]))
        self.post_events(s)

    def chord(self, s: _Stream, mode: dict):
        tok = s.next()                                     # '<'
        pitches: list = []
        ref = None
        for _ in range(200):
            t = s.peek()
            if t is None or (t.kind == "punct" and t.val in ("{", "}", "<<", ">>")):
                raise E.InputRejected(f"A chord '<' is never closed (line {self.line(tok)}).")
            if t.kind == "punct" and t.val == ">":
                s.next()
                break
            if self.is_pitch(t):
                p, forced = self.read_pitch(s, mode, chord_ref=ref if mode.get("kind") == "rel" else None)
                if mode.get("kind") == "rel":
                    if ref is None:
                        mode["ref"] = Pitch(p.step, p.alter)      # after the chord: from its first note
                    ref = Pitch(p.step, p.alter)
                pitches.append((p, forced))
                continue
            s.next()
        else:
            raise E.InputRejected(f"A chord with too many notes (line {self.line(tok)}).")
        d = self.value(s, mode)
        if not pitches:
            self.w("An empty chord <> was ignored.", tok)
            self.post_events(s)
            return
        p, forced = pitches[0]
        ev = Event("note", 0, Fr(0), d, pitch=p.midi(), tpc=p.tpc(), accid=self.printed(p, forced), tags=[],
                   chord_size=len(pitches))
        for q, f in pitches[1:]:
            self.printed(q, f)
        self.emit(ev)
        self.post_events(s)

    def chord_repeat(self, s: _Stream, mode: dict):
        tok = s.next()
        st = self.staff()
        last = next((e for e in reversed(st.events) if e.kind == "note"), None)
        d = self.value(s, mode)
        if last is None:
            self.w("A chord repeat 'q' with nothing before it was ignored.", tok)
            return
        self.emit(Event("note", 0, Fr(0), d, pitch=last.pitch, tpc=last.tpc, tags=[], chord_size=last.chord_size))
        self.post_events(s)

    def rest(self, s: _Stream, mode: dict):
        tok = s.next()
        d = self.value(s, mode)
        st = self.staff()
        if tok.val == "R":
            if st.mpos == 0 and st.mlen > 0 and d % st.mlen == 0:
                n = int(d / st.mlen)
                if n > MAX_MEASURES:
                    raise E.LimitExceeded("A multi-measure rest longer than the measure limit.")
                for _ in range(n):
                    self.emit(Event("rest", 0, Fr(0), st.mlen, measure_rest=True, tags=[]))
            else:
                self.emit(Event("rest", 0, Fr(0), d, measure_rest=True, tags=[]))
        else:
            if tok.val == "s" and not self.spacer_warned:
                self.w("A spacer 's' was read as a rest.", tok)
                self.spacer_warned = True
            self.emit(Event("rest", 0, Fr(0), d, tags=[]))
        self.post_events(s)


def read_ly(data, *, tag_position: dict | None = None) -> Edition:
    """A LilyPond file (bytes or str) -> Edition. tag_position: {"\\\\sa": "before" | "after", ...}
    says where an edition tag that the file does not define belongs."""
    note = None
    if isinstance(data, (bytes, bytearray)):
        if len(data) > MAX_BYTES:
            raise E.TooLarge("The LilyPond file is larger than the limit (5 MB).")
        raw = bytes(data)
        if raw.startswith(b"\xef\xbb\xbf"):
            raw = raw[3:]
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            text = raw.decode("latin-1")
            note = "The file is not UTF-8; it was read as Latin-1."
    elif isinstance(data, str):
        if len(data) > MAX_BYTES:
            raise E.TooLarge("The LilyPond file is larger than the limit (5 MB).")
        text = data
    else:
        raise E.UsageError("The LilyPond file must be given as bytes or text.")
    if "\x00" in text:
        raise E.InputRejected("The LilyPond file contains NUL bytes; it is not a text file.")
    try:
        ed = Reader(text, tag_position).run()
    except E.LodovicoError:
        raise
    except RecursionError:
        raise E.LimitExceeded("The LilyPond file nests too deeply.") from None
    except (ValueError, KeyError, IndexError, TypeError, AttributeError, ZeroDivisionError, OverflowError) as e:
        raise E.InputRejected(f"The LilyPond file could not be read ({type(e).__name__}).") from None
    if note:
        ed.warnings.insert(0, note)
    return ed
