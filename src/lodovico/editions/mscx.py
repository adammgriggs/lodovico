"""Read MuseScore files (.mscx uncompressed, .mscz zipped; MuseScore 3 and 4 formats).

Only what a single mensural voice needs is read: per measure, the notes and rests of the
first voice of each staff, with their written duration, pitch (MIDI number and tonal pitch
class), printed accidental, ties, and the staff texts placed on them (the editor's tags
``\\sa`` and ``\\rpt``). Everything else is ignored; anything unexpected is reported in
``warnings``, never guessed.

The input is untrusted: size limits, no DTDs or entities, a bounded zip.
"""
from __future__ import annotations

import io
import zipfile
from dataclasses import dataclass, field
from fractions import Fraction as Fr
from pathlib import Path

from .. import errors as E
from ..mei import parse_safe

MAX_BYTES = 20 * 1024 * 1024           # one .mscx
MAX_ZIP_BYTES = 50 * 1024 * 1024       # a .mscz on disk
MAX_ZIP_MEMBERS = 500
MAX_EVENTS = 50_000
MAX_MEASURES = 20_000
DUR = {"maxima": Fr(8), "long": Fr(4), "breve": Fr(2), "whole": Fr(1), "half": Fr(1, 2), "quarter": Fr(1, 4),
       "eighth": Fr(1, 8), "16th": Fr(1, 16), "32nd": Fr(1, 32), "64th": Fr(1, 64)}
ACC = {"accidentalSharp": "s", "accidentalFlat": "f", "accidentalNatural": "n",
       "accidentalDoubleSharp": "x", "accidentalDoubleFlat": "ff"}


@dataclass
class Event:
    kind: str                          # "note" | "rest"
    measure: int                       # 1-based, in score order (multi-measure rest boxes skipped)
    onset: Fr                          # in whole notes from the start of the piece
    dur: Fr                            # in whole notes
    pitch: int | None = None           # MIDI
    tpc: int | None = None             # tonal pitch class (line of fifths, 14 = C)
    accid: str | None = None           # printed in the edition: s f n x ff
    tags: list = field(default_factory=list)   # staff texts on this event, e.g. ["\\sa"]
    tie_next: bool = False
    tie_prev: bool = False
    measure_rest: bool = False
    chord_size: int = 1
    color: str | None = None
    staff: int = 1
    # Optional diplomatic details kept for a LilyPond round trip. Defaults keep
    # older constructors working.
    rest_staff_position: int | None = None
    stem_down: bool = False
    accidentals_hidden: bool = False
    accidental_offset: float | None = None
    colored: bool = False


@dataclass
class Edition:
    title: str
    meta: dict
    staves: dict                       # staff id -> {"name", "events": [Event], "clefs": [...], "timesigs": [...]}
    warnings: list
    fmt: str


def _text(el, path, default=""):
    x = el.find(path)
    return (x.text or "").strip() if x is not None and x.text else default


def _frac(s, what):
    try:
        v = Fr(str(s).strip())
    except (ValueError, ZeroDivisionError, TypeError):
        raise E.InputRejected(f"The edition has an unreadable {what} ('{str(s)[:20]}').") from None
    if v < 0 or v > 1000:
        raise E.InputRejected(f"The edition has an impossible {what} ('{str(s)[:20]}').")
    return v


def read_edition(path: str | Path) -> Edition:
    p = Path(path)
    if not p.is_file():
        raise E.UsageError(f"No such edition file: {str(p)[:200]}")
    size = p.stat().st_size
    suffix = p.suffix.lower()
    if suffix == ".mscz":
        if size > MAX_ZIP_BYTES:
            raise E.TooLarge("The MuseScore file is larger than the limit (50 MB).")
        return read_mscz(p.read_bytes())
    if suffix == ".mscx":
        if size > MAX_BYTES:
            raise E.TooLarge("The MuseScore file is larger than the limit (20 MB).")
        return read_mscx(p.read_bytes())
    if suffix in (".ly", ".ily"):
        from .lilypond import MAX_BYTES as LY_MAX, read_ly
        if size > LY_MAX:
            raise E.TooLarge("The LilyPond file is larger than the limit (5 MB).")
        return read_ly(p.read_bytes())
    raise E.UsageError("Only MuseScore (.mscx, .mscz) and LilyPond (.ly) files can be imported so far.",
                       "MusicXML will follow.")


def read_mscz(data: bytes) -> Edition:
    if len(data) > MAX_ZIP_BYTES:
        raise E.TooLarge("The MuseScore file is larger than the limit (50 MB).")
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
        infos = z.infolist()
    except (zipfile.BadZipFile, OSError, ValueError, EOFError):
        raise E.InputRejected("The .mscz file is not a readable zip archive.") from None
    if len(infos) > MAX_ZIP_MEMBERS:
        raise E.InputRejected("The .mscz file has too many parts.")
    cands = [i for i in infos if i.filename.lower().endswith(".mscx") and "/" not in i.filename.strip("/")]
    cands = cands or [i for i in infos if i.filename.lower().endswith(".mscx") and not i.filename.startswith("Excerpts/")]
    if not cands:
        raise E.InputRejected("The .mscz file contains no score (.mscx).")
    info = cands[0]
    if info.file_size > MAX_BYTES:
        raise E.TooLarge("The score inside the .mscz file is larger than the limit (20 MB).")
    try:
        with z.open(info) as f:
            raw = f.read(MAX_BYTES + 1)
    except (zipfile.BadZipFile, OSError, ValueError, EOFError, NotImplementedError, RuntimeError):
        raise E.InputRejected("The score inside the .mscz file could not be unpacked.") from None
    if len(raw) > MAX_BYTES:
        raise E.TooLarge("The score inside the .mscz file is larger than the limit (20 MB).")
    ed = read_mscx(raw)
    ed.fmt = "mscz/" + ed.fmt
    return ed


def read_mscx(data: bytes) -> Edition:
    if not isinstance(data, (bytes, bytearray)):
        raise E.UsageError("The edition must be given as bytes.")
    if len(data) > MAX_BYTES:
        raise E.TooLarge("The MuseScore file is larger than the limit (20 MB).")
    try:
        root = parse_safe(bytes(data), "the MuseScore file")
    except E.ProjectDamaged as e:
        raise E.InputRejected(e.message) from None
    if root.tag != "museScore":
        raise E.InputRejected("This is not a MuseScore file (no <museScore> root).")
    score = root.find("Score")
    if score is None:
        raise E.InputRejected("The MuseScore file has no score in it.")
    warnings: list[str] = []
    meta = {m.get("name", ""): (m.text or "").strip() for m in score.findall("metaTag")}
    title = ""
    for t in score.iter("Text"):
        if _text(t, "style") == "Title":
            title = _text(t, "text")
            break
    names = {}
    for part in score.findall("Part"):
        nm = _text(part, "trackName") or _text(part, "Instrument/longName")
        for st in part.findall("Staff"):
            names[st.get("id", "")] = nm
    staves = {}
    n_events = 0
    for st in score.findall("Staff"):
        sid = st.get("id", str(len(staves) + 1))
        events: list[Event] = []
        clefs, timesigs = [], []
        onset = Fr(0)
        mno = 0
        measures = st.findall("Measure")
        if len(measures) > MAX_MEASURES:
            raise E.LimitExceeded("The edition has too many measures.")
        for meas in measures:
            if meas.find("multiMeasureRest") is not None:
                continue                     # a display box over the measures that follow it
            mno += 1
            mlen = _frac(meas.get("len"), "measure length") if meas.get("len") else None
            voices = meas.findall("voice")
            if len(voices) > 1 and any(len(v) for v in voices[1:]):
                warnings.append(f"Measure {mno}: more than one voice; only the first is read.")
            pos = Fr(0)
            pending_tags: list[str] = []
            tup_ratio = Fr(1)
            for el in (voices[0] if voices else []):
                tag = el.tag
                if tag == "Clef":
                    clefs.append({"measure": mno, "onset": str(onset + pos),
                                  "type": _text(el, "concertClefType") or _text(el, "subtype")})
                elif tag == "TimeSig":
                    timesigs.append({"measure": mno, "n": _text(el, "sigN"), "d": _text(el, "sigD")})
                elif tag == "StaffText":
                    pending_tags.append(_text(el, "text"))
                elif tag == "Tuplet":
                    try:
                        tup_ratio = Fr(int(_text(el, "normalNotes", "1")), int(_text(el, "actualNotes", "1")))
                    except (ValueError, ZeroDivisionError):
                        tup_ratio = Fr(1)
                    warnings.append(f"Measure {mno}: a tuplet ({_text(el, 'actualNotes')}:{_text(el, 'normalNotes')}).")
                elif tag == "endTuplet":
                    tup_ratio = Fr(1)
                elif tag in ("Chord", "Rest"):
                    n_events += 1
                    if n_events > MAX_EVENTS:
                        raise E.LimitExceeded("The edition has too many notes.")
                    dt = _text(el, "durationType")
                    ev_mrest = dt == "measure"
                    if ev_mrest:
                        d = _frac(_text(el, "duration") or (meas.get("len") or "1"), "rest length")
                    elif dt in DUR:
                        d = DUR[dt]
                        dots = int(_text(el, "dots", "0") or 0) if _text(el, "dots", "0").isdigit() else 0
                        dots = min(dots, 4)
                        d = d * (2 - Fr(1, 2 ** dots))
                        if el.find("Tuplet") is not None or tup_ratio != 1:
                            d = d * tup_ratio
                    else:
                        warnings.append(f"Measure {mno}: unknown duration '{dt[:20]}'; the event is skipped.")
                        continue
                    if tag == "Rest":
                        ev = Event("rest", mno, onset + pos, d, measure_rest=ev_mrest, tags=pending_tags)
                    else:
                        notes = el.findall("Note")
                        if not notes:
                            warnings.append(f"Measure {mno}: a chord without notes; skipped.")
                            continue
                        if len(notes) > 1:
                            warnings.append(f"Measure {mno}: a chord of {len(notes)} notes; the top one is read.")
                        def pit(n):
                            try:
                                return int(_text(n, "pitch", "-1"))
                            except ValueError:
                                return -1
                        nt = max(notes, key=pit)
                        try:
                            midi, tpc = int(_text(nt, "pitch")), int(_text(nt, "tpc"))
                        except ValueError:
                            warnings.append(f"Measure {mno}: a note without a readable pitch; skipped.")
                            continue
                        if not (0 <= midi <= 127) or not (-1 <= tpc <= 33):
                            warnings.append(f"Measure {mno}: a note with an impossible pitch; skipped.")
                            continue
                        acc = nt.find("Accidental")
                        accid = ACC.get(_text(acc, "subtype")) if acc is not None else None
                        color = None
                        for c in (nt.find("color"), acc.find("color") if acc is not None else None):
                            if c is not None:
                                color = f"{c.get('r')},{c.get('g')},{c.get('b')}"
                        tie_next = tie_prev = False
                        for sp in nt.findall("Spanner"):
                            if sp.get("type") == "Tie":
                                tie_next |= sp.find("next") is not None
                                tie_prev |= sp.find("prev") is not None
                        if nt.find("Tie") is not None:        # MuseScore 2 style
                            tie_next = True
                        if nt.find("endSpanner") is not None:
                            tie_prev = True
                        ev = Event("note", mno, onset + pos, d, pitch=midi, tpc=tpc, accid=accid, tags=pending_tags,
                                   tie_next=tie_next, tie_prev=tie_prev, chord_size=len(notes), color=color)
                    ev.staff = int(sid) if str(sid).isdigit() else 1
                    events.append(ev)
                    pending_tags = []
                    pos += d
            if pending_tags:
                warnings.append(f"Measure {mno}: staff text {pending_tags} not on a note.")
            length = mlen if mlen is not None else pos
            if mlen is not None and pos and pos != mlen:
                warnings.append(f"Measure {mno}: its notes last {pos}, the measure {mlen}.")
            onset += length if length else pos
        staves[sid] = {"name": names.get(sid, ""), "events": events, "clefs": clefs, "timesigs": timesigs,
                       "measures": mno}
    if not staves:
        raise E.InputRejected("The MuseScore file has no staves with music.")
    mt = meta.get("movementTitle", "")
    if title and mt and title.strip().lower() != mt.strip().lower():
        warnings.append(f"The title on the page ('{title[:80]}') and the movement title in the metadata "
                        f"('{mt[:80]}') disagree; the page title is used.")
    return Edition(title=title or meta.get("workTitle") or mt, meta=meta, staves=staves,
                   warnings=warnings, fmt="mscx-" + str(root.get("version", "?")))
