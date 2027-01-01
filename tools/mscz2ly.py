#!/usr/bin/env python3
"""Experimental stopgap: turn a Lodovico MuseScore 3 export (.mscz or .mscx) into LilyPond.

    python tools/mscz2ly.py score.mscz -o score.ly
    python tools/mscz2ly.py score.mscz --staves 1-2 -o staves1-2.ly

It writes absolute pitches and keeps the note values as MuseScore stored them (longa, breve,
semibreve = 1, minim = 2, ...). It writes no barlines. Each later clef in the file is taken
as the start of a new staff line and gets `\\bar "" \\break` before it.

It loses custodes, the height of rests on the staff, and the editor's \\sa / \\rpt tags.
A proper LilyPond exporter is planned.
"""
from __future__ import annotations

import argparse
import io
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

MAX_BYTES = 50 * 1024 * 1024  # a MuseScore score this large is not a Lodovico export

DUR = {"maxima": r"\maxima", "long": r"\longa", "longa": r"\longa", "breve": r"\breve",
       "whole": "1", "half": "2", "quarter": "4", "eighth": "8", "16th": "16", "32nd": "32",
       "64th": "64"}
TPC_LETTER = {0: "c", 1: "g", 2: "d", 3: "a", 4: "e", 5: "b", 6: "f"}
LETTER_PC = {"c": 0, "d": 2, "e": 4, "f": 5, "g": 7, "a": 9, "b": 11}
CLEF = {"G": "petrucci-g", "C1": "petrucci-c1", "C2": "petrucci-c2", "C3": "petrucci-c3",
        "C4": "petrucci-c4", "C5": "petrucci-c5", "F": "petrucci-f4", "F4": "petrucci-f4",
        "F3": "petrucci-f3", "F5": "petrucci-f5", "G8vb": "petrucci-g", "F8va": "petrucci-f4"}

HEADER = r"""\version "2.24.4"

% Experimental stopgap: made by tools/mscz2ly.py from a Lodovico MuseScore export.
% It loses custodes, the height of rests on the staff, and the \sa / \rpt tags.
% Check it against the source before using it. A proper LilyPond exporter is planned.
"""


class StopgapError(Exception):
    """A problem with the input, reported as one plain sentence."""


def lily_pitch(pitch: int, tpc: int | None) -> str:
    """MIDI pitch + MuseScore tonal pitch class -> absolute LilyPond name (Dutch spelling)."""
    if tpc is None or not -8 <= tpc <= 40:
        # no usable spelling: guess from the MIDI pitch, sharps for black keys
        tpc = [14, 21, 16, 23, 18, 13, 20, 15, 22, 17, 24, 19][pitch % 12]
    letter = TPC_LETTER[tpc % 7]
    alter = (tpc - 13) // 7
    octave = (pitch - alter - LETTER_PC[letter]) // 12 - 1
    if alter > 0:
        acc = "is" * alter
    elif alter < 0 and letter in "ea":
        acc = "s" + "es" * (-alter - 1)
    else:
        acc = "es" * (-alter)
    marks = "'" * (octave - 3) if octave >= 3 else "," * (3 - octave)
    return letter + acc + marks


def _int(text: str | None) -> int | None:
    try:
        return int(str(text).strip())
    except (TypeError, ValueError):
        return None


def read_score(path: Path) -> ET.Element:
    if not path.is_file():
        raise StopgapError(f"There is no file at {path}.")
    try:
        data = path.read_bytes()
    except OSError as e:
        raise StopgapError(f"Could not read {path}: {e.strerror or e}.")
    if data[:2] == b"PK":
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                names = [n for n in z.namelist() if n.lower().endswith(".mscx") and not n.startswith("META-INF")]
                if not names:
                    raise StopgapError(f"{path.name} is a zip file with no MuseScore score (.mscx) inside.")
                info = z.getinfo(names[0])
                if info.file_size > MAX_BYTES:
                    raise StopgapError(f"The score inside {path.name} is too large to convert.")
                data = z.read(names[0])
        except (zipfile.BadZipFile, RuntimeError, NotImplementedError, OSError) as e:
            raise StopgapError(f"{path.name} could not be opened as a MuseScore file ({e}).")
    elif len(data) > MAX_BYTES:
        raise StopgapError(f"{path.name} is too large to convert.")
    try:
        root = ET.fromstring(data)
    except ET.ParseError as e:
        raise StopgapError(f"{path.name} is not a readable MuseScore score ({e}).")
    if root.tag != "museScore":
        raise StopgapError(f"{path.name} is not a MuseScore score.")
    return root


def _duration(el: ET.Element, warnings: list[str]) -> str:
    typ = (el.findtext("durationType") or "").strip()
    if typ == "measure":  # a whole-bar rest: use the bar length
        frac = el.get("duration") or ""
        typ = {"1/1": "whole", "2/1": "breve", "4/1": "long"}.get(frac, "whole")
    dur = DUR.get(typ)
    if dur is None:
        warnings.append(f"A duration '{typ[:20]}' was not understood; a semibreve (1) was written.")
        dur = "1"
    dots = _int(el.findtext("dots")) or 0
    return dur + "." * max(0, min(dots, 3))


def events_of(root: ET.Element, warnings: list[str]) -> list[tuple]:
    """Flat list of ('clef', name) / ('time', n, d) / ('note', [pitches], dur) / ('rest', dur)."""
    staff = root.find("Score/Staff")
    if staff is None:
        raise StopgapError("The MuseScore score has no music in it.")
    out: list[tuple] = []
    for measure in staff.findall("Measure"):
        for voice in measure.findall("voice"):
            for el in voice:
                if el.tag == "Clef":
                    ct = (el.findtext("concertClefType") or "").strip()
                    name = CLEF.get(ct)
                    if name is None:
                        warnings.append(f"A clef '{ct[:20]}' was not understood and was left out.")
                        continue
                    out.append(("clef", name))
                elif el.tag == "TimeSig":
                    n, d = _int(el.findtext("sigN")), _int(el.findtext("sigD"))
                    if n and d and n > 0 and d > 0:
                        out.append(("time", n, d))
                elif el.tag == "Chord":
                    pitches = []
                    for note in el.findall("Note"):
                        p = _int(note.findtext("pitch"))
                        if p is None or not 0 <= p <= 127:
                            warnings.append("A note with no readable pitch was left out.")
                            continue
                        pitches.append(lily_pitch(p, _int(note.findtext("tpc"))))
                    if pitches:
                        out.append(("note", pitches, _duration(el, warnings)))
                elif el.tag == "Rest":
                    out.append(("rest", _duration(el, warnings)))
    if not any(e[0] in ("note", "rest") for e in out):
        raise StopgapError("The MuseScore score has no notes or rests.")
    return out


def split_staves(events: list[tuple]) -> list[list[tuple]]:
    """One segment per staff line: a new line starts at each clef that follows music."""
    staves: list[list[tuple]] = [[]]
    seen_music = False
    for e in events:
        if e[0] == "clef" and seen_music:
            staves.append([])
            seen_music = False
        if e[0] in ("note", "rest"):
            seen_music = True
        staves[-1].append(e)
    return staves


def parse_range(text: str, count: int) -> tuple[int, int]:
    parts = text.strip().split("-")
    nums = [_int(p) for p in parts]
    if len(nums) > 2 or any(n is None for n in nums):
        raise StopgapError(f"'{text}' is not a staff range. Use a form like 1-2 or 3.")
    a = nums[0]
    b = nums[-1]
    assert a is not None and b is not None
    if a < 1 or b < a:
        raise StopgapError(f"'{text}' is not a staff range. Use a form like 1-2 or 3.")
    if a > count:
        raise StopgapError(f"The file has {count} staff line(s); staff {a} is not in it.")
    return a, min(b, count)


def to_lilypond(events: list[tuple], staves: str | None = None) -> str:
    segments = split_staves(events)
    if staves:
        a, b = parse_range(staves, len(segments))
        chosen = segments[a - 1:b]
    else:
        a, chosen = 1, segments
    lines = [HEADER, "{"]
    last_clef = None
    for i, seg in enumerate(chosen):
        if i:
            lines.append('  \\bar "" \\break')
        lines.append(f"  % staff {a + i}")
        words: list[str] = []
        for e in seg:
            if e[0] == "clef":
                if e[1] != last_clef:  # a repeated clef at a line start is not printed again
                    words.append(f'\\clef "{e[1]}"')
                last_clef = e[1]
            elif e[0] == "time":
                words.append(r"\once \override Staff.TimeSignature.style = #'mensural")
                words.append(f"\\time {e[1]}/{e[2]}")
            elif e[0] == "rest":
                words.append("r" + e[1])
            elif e[0] == "note":
                ps = e[1]
                words.append((ps[0] if len(ps) == 1 else "<" + " ".join(ps) + ">") + e[2])
        for k in range(0, len(words), 12):
            lines.append("  " + " ".join(words[k:k + 12]))
    lines += ["}", ""]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Experimental stopgap: Lodovico MuseScore export -> LilyPond.")
    ap.add_argument("input", help="a .mscz or .mscx file exported by Lodovico")
    ap.add_argument("-o", "--output", help="the .ly file to write (default: the input name with .ly)")
    ap.add_argument("--staves", help="only these staff lines, e.g. 1-2 (lines are counted by their clefs)")
    args = ap.parse_args(argv)
    src = Path(args.input)
    out = Path(args.output) if args.output else src.with_suffix(".ly")
    warnings: list[str] = []
    try:
        if out.resolve() == src.resolve():
            raise StopgapError("The output would overwrite the input file. Choose another name with -o.")
        root = read_score(src)
        text = to_lilypond(events_of(root, warnings), args.staves)
        try:
            out.write_text(text, encoding="utf-8")
        except OSError as e:
            raise StopgapError(f"Could not write {out}: {e.strerror or e}.")
    except StopgapError as e:
        print(f"mscz2ly: {e}", file=sys.stderr)
        return 1
    for w in dict.fromkeys(warnings):
        print(f"mscz2ly: note: {w}", file=sys.stderr)
    print(f"Wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
