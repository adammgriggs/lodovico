#!/usr/bin/env python3
"""Turn one hand-checked LilyPond facsimile transcription into a label.

    python tools/symbols/convert_transcription.py FILE.ly [--strip ID] [--strips-dir DIR]
           [--out DIR] [--no-copy] [--no-render] [--lilypond lilypond]

What it does, step by step
--------------------------
1. Works out which real strip the file describes. It reads the header comment
   (composer, year, scan number, staff number) and matches it against the
   strip names in the strips folder's train/ and val/ folders. --strip forces
   the answer when the header is not clear enough.
2. Copies the .ly into a separate output folder under the strip's name.
3. Reads the music and writes the label as a list of tokens, following the
   conventions already used in the strip .json labels:
     - positions count staff steps: 0 = bottom line, 8 = top line;
     - every rest is labelled @4, wherever it is drawn;
     - a dot goes at the note's own position when that is a space (odd),
       otherwise one step higher, into the space above;
     - the key signature gets no token, and the custos is not labelled;
     - the clef token names the clef and its line as printed;
     - a printed barline or double bar is labelled, as in the other strips;
     - an accidental is labelled only when it is actually printed: the transcription
       forces it with ! or marks it with \\sa, or LilyPond itself prints it.
       A flat or sharp supplied by the key signature gets no token, nor does a
       repeat of a flat or sharp already in force on the same staff position.
   Signs the reader's vocabulary has no class for (such as a signum
   congruentiae) are reported and left out.
4. Writes the hand-checked label as <strip>.owner.json next to the strip's own .json,
   in the same format, and never touches the original .json.
5. Lists every difference between the new label and the existing one.
6. Renders the .ly with LilyPond and makes <name>-check.png in the output folder: the scan
   strip on top, the render below, scaled so the staves are the same size.

A manual \\break is only a layout break in the LilyPond render.
It is ignored for labelling: the whole file becomes one strip and one label.

The converter reads the LilyPond music itself, so a label can be written without
installing LilyPond; --no-render skips the comparison picture. Rendering the
comparison requires LilyPond 2.26 when the transcription declares that version.
Keep transcriptions, strips, labels and comparison pictures outside the repository.
"""
from __future__ import annotations

import argparse
import difflib
import json
import re
import shutil
import subprocess
import sys
import tempfile
from fractions import Fraction as Fr
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(tempfile.gettempdir()) / "lodovico-transcriptions"
STRIPS = Path(tempfile.gettempdir()) / "lodovico-real-strips"
LILYPOND = "lilypond"
sys.path.insert(0, str(ROOT / "src"))
from lodovico.symbols.classes import CLASSES  # noqa: E402  (read only)

LETTERS = "cdefgab"
STEP = {ch: i for i, ch in enumerate(LETTERS)}
ORDINALS = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6,
            "seventh": 7, "eighth": 8, "ninth": 9, "tenth": 10}
DUR = {"1": Fr(2), "2": Fr(1), "4": Fr(1, 2), "8": Fr(1, 4), "16": Fr(1, 8), "32": Fr(1, 16)}
NAME_OF = {Fr(16): "maxima", Fr(8): "longa", Fr(4): "brevis", Fr(2): "semibrevis", Fr(1): "minima",
           Fr(1, 2): "semiminima", Fr(1, 4): "fusa", Fr(1, 8): "semifusa"}
REST_OF = {"maxima": "rest.maxima", "longa": "rest.longa.imperfecta", "brevis": "rest.brevis",
           "semibrevis": "rest.semibrevis", "minima": "rest.minima", "semiminima": "rest.semiminima",
           "fusa": "rest.fusa"}
KEYS = {  # sharps (+) or flats (-) that each key signature supplies, by letter
    ("c", "major"): {}, ("a", "minor"): {},
    ("f", "major"): {"b": -1}, ("d", "minor"): {"b": -1},
    ("bes", "major"): {"b": -1, "e": -1}, ("g", "minor"): {"b": -1, "e": -1},
    ("g", "major"): {"f": 1}, ("g", "dorian"): {"b": -1}, ("e", "minor"): {"f": 1},
    ("d", "major"): {"f": 1, "c": 1}, ("b", "minor"): {"f": 1, "c": 1},
}


def diatonic(letter: str, octave: int) -> int:
    """Count letter steps from the lowest C, ignoring sharps and flats."""
    return octave * 7 + STEP[letter]


def staff_pos(letter: str, octave: int, clef: tuple[str, int]) -> int:
    """Same rule as tools/symbols/real_strips.py: 0 is the bottom line."""
    shape, line = clef
    ref = {"G": diatonic("g", 4), "F": diatonic("f", 3)}.get(shape, diatonic("c", 4))
    return 2 * (line - 1) + diatonic(letter, octave) - ref


# ---------------------------------------------------------------- strip matching
def strip_index() -> dict[str, tuple[str, Path]]:
    """Find the original label of every strip, divided into training and validation."""
    out = {}
    for split in ("train", "val"):
        for p in sorted((STRIPS / split).glob("*.json")):
            if p.name.endswith(".owner.json"):
                continue
            out[p.stem] = (split, p)
    return out


def identify(text: str, path: Path, forced: str | None) -> tuple[str | None, str]:
    """Find which strip a transcription describes, from the chosen identifier, the file name or the header."""
    ids = strip_index()
    if forced:
        return (forced if forced in ids else None), "given with --strip"
    if path.stem in ids:
        return path.stem, "file name"
    import unicodedata
    head = unicodedata.normalize("NFKD", text.split("{", 1)[0]).encode("ascii", "ignore").decode().lower()
    scan = re.search(r"(?:scan|image|canvas)\s*0*(\d+)", head)
    staff = re.search(r"\b(first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|\d+)(?:st|nd|rd|th)?\s+staff", head)
    staff_n = None
    if staff:
        w = staff.group(1)
        staff_n = ORDINALS.get(w, int(w) if w.isdigit() else None)
    last = "last staff" in head
    cands = []
    for sid in ids:
        m = re.match(r"([a-z]+?)(\d{4})-(?:scan|canvas)0*(\d+)-s(\d+)", sid)
        if not m:
            continue
        name, year, sc, st = m.group(1), m.group(2), int(m.group(3)), int(m.group(4))
        if name not in head or year not in head:
            continue
        if scan and int(scan.group(1)) != sc:
            continue
        cands.append((sid, st))
    if staff_n is not None:
        exact = [c for c in cands if c[1] == staff_n]
        if len(exact) == 1:
            return exact[0][0], "header: source, scan and staff"
    if len(cands) == 1:
        why = "header: source and scan" + (" (header says 'last staff')" if last else "")
        return cands[0][0], why
    return None, "no unique match; candidates: " + ", ".join(c[0] for c in cands)


# ---------------------------------------------------------------- LilyPond reading
def strip_comments(text: str) -> str:
    """Remove LilyPond comments, which contain no printed music."""
    text = re.sub(r"%\{.*?%\}", " ", text, flags=re.S)
    return re.sub(r"(?m)%.*$", " ", text)


def balanced(text: str, i: int) -> int:
    """i points at '{'; return the index just after the matching '}'."""
    depth = 0
    while i < len(text):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return len(text)


def _assignment(text: str, name: str):
    """Find `name = { ... }` or `name = \\relative ... { ... }` and return the match."""
    return re.search(rf"(?m)^\s*{re.escape(name)}\s*=\s*(\\relative\s+([a-g](?:es|is)?[,']*)\s*)?\{{", text)


def music_body(text: str) -> tuple[str, tuple[str, int] | None]:
    """Extract the notes of the music the score uses, or else the first music expression.

    The transcription may name the music anything, not only `music`. The
    variable that `\\score` uses is preferred. If there is no score, the first
    top-level music assignment is used.
    """
    chosen = None
    score = re.search(r"\\score\s*\{", text)
    if score:
        block = text[score.end() - 1:balanced(text, score.end() - 1)]
        used = re.search(r"\\([A-Za-z]+)\b", block)
        # \score { \new Staff \piece } : take the last name that is assigned music.
        names = re.findall(r"\\([A-Za-z]+)\b", block)
        for name in reversed(names):
            hit = _assignment(text, name)
            if hit:
                chosen = hit
                break
        if chosen is None and used:
            chosen = _assignment(text, used.group(1))
    if chosen is None:
        chosen = re.search(r"(?m)^\s*([A-Za-z]+)\s*=\s*(\\relative\s+([a-g](?:es|is)?[,']*)\s*)?\{", text)
        if chosen:
            # The first assignment's relative group is group 3 in this pattern.
            rel = None
            if chosen.group(3):
                r = chosen.group(3)
                rel = (r[0], 3 + r.count("'") - r.count(","))
            start = chosen.end() - 1
            return text[start + 1:balanced(text, start) - 1], rel
    if not chosen:
        raise SystemExit("could not find a music expression to label")
    rel = None
    if chosen.group(2):
        r = chosen.group(2)
        rel = (r[0], 3 + r.count("'") - r.count(","))
    start = chosen.end() - 1
    return text[start + 1:balanced(text, start) - 1], rel


def octave_of(letter: str, marks: str, prev, rel) -> int:
    """In relative notation, choose the octave nearest the previous note, then apply octave marks."""
    if prev is None:
        base_letter, base_oct = rel if rel else ("c", 4)
        best = min(range(base_oct - 1, base_oct + 2),
                   key=lambda o: (abs(diatonic(letter, o) - diatonic(base_letter, base_oct)), o != base_oct))
    else:
        pl, po = prev
        best = min(range(po - 1, po + 2),
                   key=lambda o: (abs(diatonic(letter, o) - diatonic(pl, po)), o != po))
    return best + marks.count("'") - marks.count(",")


def read_duration(body: str, i: int, last: Fr) -> tuple[Fr, Fr, int, int]:
    """Return (value in minims, undotted value, dot count, new index)."""
    m = re.match(r"\\(maxima|longa|breve)|(\d+)", body[i:])
    if not m:
        return last, last, 0, i
    if m.group(1):
        base = {"maxima": Fr(16), "longa": Fr(8), "breve": Fr(4)}[m.group(1)]
    else:
        base = DUR.get(m.group(2), last)
    i += m.end()
    dots = 0
    while i < len(body) and body[i] == ".":
        dots += 1
        i += 1
    val = base * (2 - Fr(1, 2 ** dots)) if dots else base
    return val, base, dots, i


def parse(text: str) -> dict:
    """Read the transcription and list its musical events, leaving out layout commands and invisible spacers."""
    clean = strip_comments(text)
    body, rel = music_body(clean)
    clef_m = re.search(r'\\clef\s+"?(?:mensural-)?([cfgv])(\d)?', clean)
    shape = clef_m.group(1).upper() if clef_m else "C"
    line = int(clef_m.group(2)) if clef_m and clef_m.group(2) else {"C": 3, "G": 2, "F": 4}.get(shape, 3)
    if shape == "V":
        shape = "G"
    key_m = re.search(r"\\key\s+([a-g](?:es|is)?)\s+\\(major|minor|dorian)", clean)
    key = KEYS.get((key_m.group(1), key_m.group(2)), {}) if key_m else {}

    events, notes, unsupported = [], [], []
    prev = None
    last_pitch = None
    pending_sa = False
    pending_y_offset = None
    # A suggested accidental is the editor's addition above the note.
    # Look for a setting before the music, then follow changes within it.
    persistent_suggest = False
    once_suggest = None
    once_set = False
    music_use = re.search(r"\\music\b", clean)
    if music_use:
        # Exclude the music body itself, which is processed further below.
        start = clean.find(body)
        outside = clean[:music_use.start()]
        if 0 <= start < music_use.start():
            outside = clean[:start] + clean[start + len(body):music_use.start()]
        for sm in re.finditer(r"(\\once\s+)?\\(set|unset)\s+(?:\w+\.)?suggestAccidentals\b(?:\s*=\s*(##[tf]))?", outside):
            value = sm.group(2) == "set" and sm.group(3) == "##t"
            if sm.group(1):
                once_suggest = value
            else:
                persistent_suggest = value

    def suggested_now():
        nonlocal once_suggest
        active = persistent_suggest if once_suggest is None else once_suggest
        once_suggest = None
        return active

    last_dur = Fr(1)
    i = 0
    skip_next_note = False
    depth = 0
    repeat_close_depth = None
    while i < len(body):
        ch = body[i]
        if ch.isspace() or ch in "~|":
            i += 1
            continue
        if ch == "{":
            depth += 1
            i += 1
            continue
        if ch == "}":
            depth -= 1
            if repeat_close_depth is not None and depth < repeat_close_depth:
                events.append({"kind": "repeat"})
                repeat_close_depth = None
            i += 1
            continue
        if body.startswith("\\repeat", i):
            m = re.match(r"\\repeat\s+(?:volta\s+)?\d+", body[i:])
            i += m.end() if m else 7
            k = i
            while k < len(body) and body[k].isspace():
                k += 1
            if k < len(body) and body[k] == "{":
                repeat_close_depth = depth + 1
            continue
        if body.startswith("\\[", i) or body.startswith("\\]", i):
            # Ligature brackets are not labels. Each note inside is labelled on its own.
            i += 2
            continue
        if body.startswith("\\break", i):
            i += 6
            continue
        if body.startswith("\\custos", i):
            skip_next_note = True
            i += 7
            continue
        if body.startswith("\\bar", i):
            m = re.match(r'\\bar\s+"([^"]*)"', body[i:])
            kind = m.group(1) if m else "|"
            events.append({"kind": "bar", "bar": kind})
            i += m.end() if m else 4
            continue
        if ch == "\\":
            m = re.match(r"\\[a-zA-Z]+", body[i:])
            word = m.group(0)
            j = i + len(word)
            if word == "\\sa":
                # The transcription marks a printed source accidental with \\sa before the note.
                pending_sa = True
                i = j
                continue
            if word in ("\\longa", "\\breve", "\\maxima"):
                # a duration with no pitch: LilyPond repeats the previous pitch
                val, base, dots, j = read_duration(body, i, last_dur)
                if last_pitch and not skip_next_note:
                    ev = dict(last_pitch, dur=val, base=base, dots=dots, spelled=False, bare=True,
                              force="", sa=pending_sa)
                    ev["suggested"] = suggested_now()
                    events.append(ev)
                pending_sa = False
                skip_next_note = False
                i = j
                continue
            # skip a setting or override: its arguments up to the value
            if word in ("\\override", "\\once", "\\set", "\\unset", "\\revert", "\\omit"):
                # consume until end of the statement value
                k = j
                if word == "\\once":
                    once_set = True
                    i = j
                    continue
                rest = body[k:]
                m2 = re.match(r"\s*[\w.-]+\s*=\s*(#\S+|##[tf]|\S+)", rest) if word in ("\\override", "\\set") else re.match(r"\s*[\w.-]+", rest)
                i = k + (m2.end() if m2 else 0)
                if word in ("\\set", "\\unset") and m2 and re.match(r"\s*(?:\w+\.)?suggestAccidentals\b", m2.group(0)):
                    value = word == "\\set" and m2.group(1) == "##t"
                    if once_set:
                        once_suggest = value
                    else:
                        persistent_suggest = value
                        once_suggest = None
                if word == "\\override" and m2 and re.search(r"(?:Voice\.)?Accidental\.Y-offset\b", m2.group(0)):
                    raw = re.search(r"#(-?\d+(?:\.\d+)?)", m2.group(0))
                    pending_y_offset = float(raw.group(1)) if raw else None
                once_set = False
                continue
            i = j
            continue
        if ch in "^_-" and body[i + 1:i + 2] == "\\":
            m = re.match(r"[\^_-]\s*\\markup\b", body[i:])
            if m:
                # A markup is \\markup followed by one expression: a {...} block,
                # or a command such as \\center-column that takes its own arguments.
                k = i + m.end()

                def expr(k):
                    while k < len(body) and body[k].isspace():
                        k += 1
                    if k < len(body) and body[k] == "{":
                        return balanced(body, k)
                    if body.startswith("\\", k):
                        mm = re.match(r"\\[\w-]+", body[k:])
                        k += mm.end()
                        # markup commands take brace or string arguments
                        while True:
                            q = k
                            while q < len(body) and body[q].isspace():
                                q += 1
                            if q < len(body) and body[q] == "{":
                                k = balanced(body, q)
                            elif q < len(body) and body[q] == '"':
                                k = body.index('"', q + 1) + 1
                            else:
                                break
                        return k
                    mm = re.match(r'"[^"]*"|\S+', body[k:])
                    return k + (mm.end() if mm else 1)

                k = expr(k)
                unsupported.append(" ".join(body[i:k].split()))
                i = k
                continue
        if ch in "^_-":
            i += 1
            continue
        if ch == "s":
            # s is an invisible spacer: it prints nothing and gets no label,
            # but it still sets the duration inherited by the next event.
            val, base, dots, j = read_duration(body, i + 1, last_dur)
            last_dur = base
            suggested_now()
            i = j
            continue
        if ch == "r":
            val, base, dots, j = read_duration(body, i + 1, last_dur)
            last_dur = base
            events.append({"kind": "rest", "dur": val, "base": base, "dots": dots})
            i = j
            continue
        m = re.match(r"([a-g])(isis|eses|is|es|s)?([,']*)([!?]?)", body[i:])
        if m and (i == 0 or not body[i - 1].isalpha()):
            letter, accs, marks, force = m.groups()
            acc = 0
            if accs in ("is", "isis"):
                acc = 1 if accs == "is" else 2
            elif accs in ("es", "eses", "s"):
                acc = -1 if accs != "eses" else -2
            j = i + m.end()
            if rel is not None:
                octave = octave_of(letter, marks, prev, rel)
            else:
                octave = 3 + marks.count("'") - marks.count(",")
            prev = (letter, octave)
            val, base, dots, j = read_duration(body, j, last_dur)
            last_dur = base
            ev = {"kind": "note", "letter": letter, "octave": octave, "acc": acc, "force": force,
                  "dur": val, "base": base, "dots": dots, "spelled": accs is not None,
                  "sa": pending_sa}
            pending_sa = False
            ev["suggested"] = suggested_now()
            if pending_y_offset is not None:
                ev["y_offset"] = pending_y_offset
                pending_y_offset = None
            last_pitch = ev
            if skip_next_note:
                skip_next_note = False
            else:
                events.append(ev)
            i = j
            continue
        if ch.isdigit() or body.startswith(("\\breve",), i):
            val, base, dots, j = read_duration(body, i, last_dur)
            last_dur = base
            if last_pitch and not skip_next_note:
                ev = dict(last_pitch, dur=val, base=base, dots=dots, spelled=False, bare=True,
                          force="", sa=pending_sa)
                ev["suggested"] = suggested_now()
                events.append(ev)
            pending_sa = False
            skip_next_note = False
            i = j
            continue
        i += 1
    time_tok = None
    tm = re.search(r"(?m)^\s*\\time\s+(\d+)\s*/\s*(\d+)", clean)
    omitted = re.search(r"(?m)^\s*\\omit\s+(Staff\.)?TimeSignature", clean)
    if tm and not omitted:
        time_tok = {"3": "proport.3", "2": "proport.2"}.get(tm.group(1), f"time:{tm.group(1)}/{tm.group(2)}")
    return {"mensural": bool(re.search(r"\\MensuralStaff\b", clean)), "events": events, "clef": (shape, line), "key": key, "unsupported": unsupported,
            "relative": rel is not None, "time": time_tok}


def tokens_for(parsed: dict) -> tuple[list[str], list[str]]:
    """Turn the musical events into reader labels, including only accidentals that are printed."""
    clef = parsed["clef"]
    key = parsed["key"]
    tokens = [f"clef.{clef[0]}@{2 * (clef[1] - 1)}"]
    if parsed.get("time"):
        tokens.append(parsed["time"])
    notes_log = []
    in_force: dict[tuple[str, int], int] = {}
    for ev in parsed["events"]:
        if ev["kind"] == "repeat":
            tokens.append("repeat.sign")
            continue
        if ev["kind"] == "bar":
            b = ev["bar"]
            tokens.append({"||": "barLine.double", "|": "barLine"}.get(b, f"bar:{b}"))
            continue
        if ev["kind"] == "rest":
            name = NAME_OF.get(ev["base"], "semibrevis")
            tokens.append(f"{REST_OF.get(name, 'rest.semibrevis')}@4")
            if ev["dots"]:
                notes_log.append("dotted rest: dot not labelled")
            continue
        pos = staff_pos(ev["letter"], ev["octave"], clef)
        pitch = (ev["letter"], ev["octave"])
        supplied = key.get(ev["letter"], 0)
        current = in_force.get(pitch, supplied)
        # LilyPond's MensuralStaff forgets accidentals immediately: each
        # note is compared only with the key signature.
        if parsed.get("mensural"):
            current = supplied
        printed = None
        # Mark an accidental only when the transcription forces it (! or \sa), or when
        # LilyPond would print it. Under \cadenzaOn an accidental lasts for
        # the rest of the staff on that letter and octave.
        if ev["force"] in ("!", "?") or ev.get("sa"):
            printed = ev["acc"]
        elif ev["acc"] != current:
            printed = ev["acc"]
        # Suggested accidentals never represent a printed sign, unless the
        # the transcription explicitly marks this same note with ! or \sa.
        if ev.get("suggested") and ev["force"] != "!" and not ev.get("sa"):
            printed = None
        if printed is not None:
            cls = {1: "accid.sharp", -1: "accid.flat", 0: "accid.natural"}.get(printed)
            if cls:
                # Half a staff space of Y-offset is one staff position. Positive is up.
                shift = ev.get("y_offset")
                acc_pos = pos + int(round(float(shift) * 2)) if isinstance(shift, (int, float)) else pos
                tokens.append(f"{cls}@{acc_pos}")
        in_force[pitch] = ev["acc"]
        name = NAME_OF.get(ev["base"], "semibrevis")
        tokens.append(f"note.{name}@{pos}")
        if ev["dots"]:
            tokens.append(f"dot@{pos if pos % 2 else pos + 1}")
    return tokens, notes_log


# ---------------------------------------------------------------- check picture
def render(ly: Path, work: Path) -> Path | None:
    """Engrave the transcription as one line for a visual comparison, using a temporary copy if needed."""
    work.mkdir(parents=True, exist_ok=True)
    text = ly.read_text(encoding="utf-8")
    clean = strip_comments(text)
    source = ly
    if re.search(r"\\break\b", clean):
        # A manual \break only wraps the render. Render a temporary copy
        # as one long line, because the whole transcription is one strip.
        text = re.sub(r"%\{.*?%\}|%[^\n]*|\\break\b",
                      lambda m: " " if m.group(0) == r"\break" else m.group(0),
                      text, flags=re.S)
        text += "\n\\paper {\n line-width = 900\\mm\n paper-width = 920\\mm\n indent = 0\n ragged-right = ##t\n}\n"
        source = work / "single-line.ly"
        source.write_text(text, encoding="utf-8")
    if re.search(r"\\sa\b", clean) and not re.search(r"\bsa\s*=", clean):
        # Define the source-accidental marker only in the temporary
        # render copy, leaving the stored transcription as he wrote it.
        definition = "sa = #(define-music-function (music) (ly:music?) music)\n"
        text = definition + text
        source = work / "render-input.ly"
        source.write_text(text, encoding="utf-8")
    subprocess.run([LILYPOND, "-dcrop", "-dresolution=300", "-o", str(work / ly.stem), str(source)],
                   capture_output=True, text=True, cwd=work)
    for cand in (work / f"{ly.stem}.cropped.png", work / f"{ly.stem}.png"):
        if cand.exists():
            return cand
    return None


def staff_geometry(img):
    """Find the five staff lines: (top line y, bottom line y, left x).

    Staff lines are rows that are darker than most of the picture. The five
    are picked as the evenly spaced set of dark rows that is darkest overall,
    which copes with faint scans and with lines thinned by resizing.
    """
    import numpy as np
    g = np.asarray(img.convert("L")).astype(float)
    dark = g < 160
    h, w = dark.shape
    rows = dark.sum(axis=1)
    floor = max(0.2 * w, 0.3 * rows.max())
    cand = [y for y in range(h) if rows[y] >= floor]
    groups = []
    for y in cand:
        if groups and y - groups[-1][-1] <= 2:
            groups[-1].append(y)
        else:
            groups.append([y])
    centres = [(sum(gp) / len(gp), max(rows[y] for y in gp)) for gp in groups]
    best = None
    n = len(centres)
    for a in range(n):
        for b in range(a + 4, n):
            top, bot = centres[a][0], centres[b][0]
            span = bot - top
            if span < 8:
                continue
            picked = []
            ok = True
            for k in range(5):
                target = top + span * k / 4
                near = min(centres, key=lambda c: abs(c[0] - target))
                if abs(near[0] - target) > max(1.5, span / 16):
                    ok = False
                    break
                picked.append(near)
            if not ok or len({id(c) for c in picked}) < 5:
                continue
            score = sum(c[1] for c in picked)
            if best is None or score > best[0]:
                best = (score, [c[0] for c in picked])
    if best is None:
        raise RuntimeError("could not find five staff lines")
    five = best[1]
    cols = dark[int(five[0]):int(five[-1]) + 1].sum(axis=0)
    left = next((x for x in range(w) if cols[x] > 0), 0)
    return five[0], five[-1], left


def check_png(scan: Path, rend: Path, out: Path) -> None:
    """Place the original strip above the engraving, with both adjusted to the same staff size."""
    from PIL import Image
    a = Image.open(scan).convert("L")
    b = Image.open(rend).convert("L")
    ta, ba, la = staff_geometry(a)
    tb, bb, lb = staff_geometry(b)
    scale = (ba - ta) / (bb - tb)
    b = b.resize((max(1, round(b.width * scale)), max(1, round(b.height * scale))), Image.LANCZOS)
    tb2, bb2, lb2 = staff_geometry(b)
    # line the renders up: same left edge for the staff, same top-line height
    pad_top_a, pad_top_b = 8, 8
    ya = pad_top_a
    shift = round(ta) - round(tb2)
    width = max(a.width, b.width + max(0, round(la) - round(lb2))) + 8
    top_margin = max(round(ta), round(tb2)) + 8
    ha = top_margin + (a.height - round(ta)) + 8
    hb = top_margin + (b.height - round(tb2)) + 8
    canvas = Image.new("L", (width, ha + hb + 12), 255)
    canvas.paste(a, (0, top_margin - round(ta)))
    canvas.paste(b, (max(0, round(la) - round(lb2)), ha + 12 + top_margin - round(tb2)))
    canvas.save(out)


def diff(old: list[str], new: list[str]) -> list[str]:
    """Describe every difference between the previous label and the new one."""
    out = []
    sm = difflib.SequenceMatcher(a=old, b=new, autojunk=False)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        out.append(f"{tag}: old[{i1}:{i2}] {old[i1:i2]} -> new[{j1}:{j2}] {new[j1:j2]}")
    return out


def main() -> None:
    """Match a transcription to its strip, write a separate label, and report differences."""
    global HERE, STRIPS, LILYPOND
    ap = argparse.ArgumentParser(description="Turn a LilyPond transcription of one staff into reader labels")
    ap.add_argument("ly", type=Path)
    ap.add_argument("--strip", help="identifier of the strip, if the file name and header do not identify it")
    ap.add_argument("--strips-dir", type=Path, default=STRIPS,
                    help="folder containing train/ and val/ with one image and one .json label per strip")
    ap.add_argument("--out", type=Path, default=HERE,
                    help="folder for the copied transcription and comparison picture, outside the repository")
    ap.add_argument("--no-copy", action="store_true", help="read the given transcription without copying it")
    ap.add_argument("--no-render", action="store_true", help="write the label without making a comparison picture")
    ap.add_argument("--lilypond", default="lilypond", help="LilyPond program or path to it")
    args = ap.parse_args()
    HERE, STRIPS, LILYPOND = args.out, args.strips_dir, args.lilypond
    if HERE.resolve().is_relative_to(ROOT) or STRIPS.resolve().is_relative_to(ROOT):
        ap.error("keep the strips, transcriptions and output outside the repository")
    if not STRIPS.is_dir():
        ap.error(f"strips folder does not exist: {STRIPS}")
    text = args.ly.read_text(encoding="utf-8")
    sid, why = identify(text, args.ly, args.strip)
    report = {"source": str(args.ly), "strip": sid, "matched_by": why}
    if not sid:
        print(json.dumps(report, indent=1))
        raise SystemExit(1)
    split, old_json = strip_index()[sid]
    # Always convert the file that was given, never an older copy left in the output folder.
    dest = args.ly if args.no_copy else HERE / f"{sid}.ly"
    parsed = parse(text)
    tokens, log = tokens_for(parsed)
    old = json.loads(old_json.read_text())
    rec = dict(old)
    rec["tokens"] = tokens
    owner_json = old_json.with_name(f"{sid}.owner.json")
    owner_json.write_text(json.dumps(rec), encoding="utf-8")
    if dest.resolve() != args.ly.resolve():
        HERE.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(args.ly, dest)
    rend = None if args.no_render else render(dest, HERE / "work" / sid)
    short = sid.split("-")[0].rstrip("0123456789")
    check = HERE / f"{short}-check.png"
    if rend:
        check_png(STRIPS / old["file"], rend, check)
    unknown = [t for t in tokens if t.split("@")[0] not in CLASSES]
    report.update({
        "split": split, "copied_to": str(dest), "owner_json": str(owner_json),
        "clef": parsed["clef"], "key": parsed["key"],
        "tokens": tokens, "n_tokens": len(tokens),
        "old_tokens": old["tokens"], "n_old": len(old["tokens"]),
        "diff": diff(old["tokens"], tokens),
        "markup_signs_left_out": parsed["unsupported"],
        "notes": log, "tokens_outside_vocabulary": unknown,
        "render": str(rend) if rend else None, "check_png": str(check) if rend else None,
    })
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
