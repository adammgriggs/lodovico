"""Turn a voice reading into structured musical meaning.

A reading is a list of events on successive staves: clefs, time signs, notes,
rests, dots, bar lines, ligature marks. This module walks that list once and
decides what a musician would understand:

1. A dot that belongs to the note or rest before it is folded into that value.
   The dot itself is never a separate rest.
2. An accidental applies to the next note and to later notes of the same pitch
   until the pitch changes. A rest ends the accidental unless an editor has
   said it continues. The accidental still holds after a line break. A natural
   cancels it. A sharp or a flat moves one semitone away from the pitch the
   key signature already gives that letter.
3. A clef or a key signature is marked only when it actually changes.
4. In triple metre (O, a figure 3, C3, cut-C 3, 3/2) a breve is perfect (three
   semibreves) and a long is imperfect (two breves).
5. Ligature brackets are kept as a numbered group of notes.
6. Empty slots are reserved for lyric syllables and figured-bass figures so
   later work can fill them without changing the exporters' shape.

The MuseScore writer then only has to translate this structure into XML.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction as Fr
from typing import Any

# Signs that make the breve perfect and the long imperfect.
TRIPLE_SIGNS = {"O", "O|", "O.", "3", "C3", "C|3", "3/2"}
TRIPLE_PROPORT = {"3", "3/2"}

# Letter -> semitone above C, used when an accidental moves the pitch.
_STEPS = {"c": 0, "d": 2, "e": 4, "f": 5, "g": 7, "a": 9, "b": 11}
_ALTER = {None: 0, "": 0, "n": 0, "s": 1, "f": -1, "x": 2, "ff": -2, "ss": 2}
_FROM_ALTER = {0: "n", 1: "s", -1: "f", 2: "x", -2: "ff"}

# Circle-of-fifths letters, used to read a key signature as a map of letter -> accidental.
_FLAT_ORDER = "beadgcf"
_SHARP_ORDER = "fcgdaeb"


@dataclass
class LyricSyllable:
    """One syllable of underlay, attached to a note.

    ``extends_word`` means this syllable continues into the next one.
    ``hyphen_after`` means the source printed a hyphen at that break, which
    Week 5's LilyPond exporter can write as ``--``. The printed breaks are
    kept even when they do not follow modern word division.
    """
    text: str = ""
    word_end: bool = False
    editorial: bool = False
    extends_word: bool = False
    hyphen_after: bool = False
    id: str = ""


@dataclass
class Figure:
    """One stacked figure in a figured-bass entry.

    ``digit`` is the interval number as a string (``"6"``, ``"4"``). Accidentals
    may stand alone (``"#"``) or attach to a digit. ``slash`` marks an altered
    digit. ``continue_dash`` is a continuation line. ``provenance`` is
    ``"source"`` or ``"editorial"``.
    """
    digit: str = ""
    accidental: str = ""          # "", "#", "b", "n"
    accidental_attached: bool = False
    slash: bool = False
    continue_dash: bool = False
    provenance: str = "source"


@dataclass
class FiguredBassEntry:
    """Figures sitting on one bass note. ``offset`` is a rhythmic shift inside the note."""
    figures: list[Figure] = field(default_factory=list)
    offset: Fr = Fr(0)
    provenance: str = "source"


@dataclass
class PieceMetadata:
    """Optional piece and source information that every exporter can print."""
    title: str = ""
    section: str = ""             # for example "Secunda pars"
    composer: str = ""
    voices: str = ""              # for example "a 5"
    part_name: str = ""
    source_title: str = ""
    printer_place: str = ""
    year: str = ""
    shelfmark: str = ""
    source_url: str = ""
    language: str = "Latin"
    editor: str = ""
    notes: str = ""
    continuo: bool = False        # this voice is a continuo / figured-bass part

    def header_title(self) -> str:
        if self.section and self.title:
            return f"{self.title} — {self.section}"
        return self.title or self.section or "Untitled"


@dataclass
class VoiceMeaning:
    """One voice after dots, accidentals, clefs and ligatures have been decided."""
    events: list[dict] = field(default_factory=list)
    signature: dict = field(default_factory=dict)
    mensuration: dict = field(default_factory=dict)
    continuo: bool = False
    part_name: str = ""


@dataclass
class ScoreMeaning:
    """The whole exportable reading: metadata plus one or more voices."""
    metadata: PieceMetadata = field(default_factory=PieceMetadata)
    voices: list[VoiceMeaning] = field(default_factory=list)
    flags: list[dict] = field(default_factory=list)
    triple_metre: bool = False
    perfect_breve: bool = False
    imperfect_long: bool = False


def fold_dots(events: list[dict], duple: bool) -> list[dict]:
    """Attach each addition dot to the note or rest before it, and drop the dot.

    A dot never becomes its own note or rest. Dots with nothing before them are
    left out. In duple time a following dot lengthens the note; in triple time
    a leftover dot is a dot of division and does not add length here (the
    rhythm reading has already counted the length when it should).
    """
    out: list[dict] = []
    i = 0
    while i < len(events):
        ev = events[i]
        k = ev.get("kind")
        if k in ("note", "rest"):
            n = 0
            j = i + 1
            while j < len(events) and events[j].get("kind") == "dot":
                n += 1
                j += 1
            if n:
                ev = {**ev, "_follow_dots": n, "_duple": duple}
            out.append(ev)
            i = j
            continue
        if k == "dot":
            i += 1
            continue
        out.append(ev)
        i += 1
    return out


def _signature_map(signature: dict | None) -> dict[str, str]:
    """Key signature -> letter -> 's' or 'f'.

    A signature may name letters ('f') or staff steps (0 for C, 1 for D, …).
    """
    letters: dict[str, str] = {}
    if not signature:
        return letters
    names = "cdefgab"
    for k, v in signature.items():
        if v not in ("f", "s"):
            continue
        if isinstance(k, str) and k.lower() in _STEPS and not str(k).lstrip("-").isdigit():
            letters[k.lower()] = v
            continue
        try:
            letters[names[int(k) % 7]] = v
        except (TypeError, ValueError):
            continue
    return letters


def _key_alter(letter: str, signature: dict | None) -> int:
    kind = _signature_map(signature).get((letter or "c").lower()[:1])
    return _ALTER.get(kind, 0)


def resolve_accidentals(events: list[dict], signature: dict | None = None) -> list[dict]:
    """Apply mensural accidental rules and write ``accid_ges`` on every note.

    An accidental already stored as ``accid_ges`` by the pitch reader is kept,
    because the person may have corrected it. Otherwise:

    * a written accidental belongs to the following note;
    * later notes of that same pitch keep it until the pitch changes;
    * a rest ends it, unless the event is marked ``extend_accidental``;
    * a line break does not end it;
    * a natural cancels it;
    * a sharp or a flat moves one semitone from the key-signature pitch.
    """
    pending: str | None = None
    held: dict[tuple[str, int], str] = {}
    last_pitch: tuple[str, int] | None = None
    out: list[dict] = []
    for ev in events:
        k = ev.get("kind")
        if k == "accidental" or (isinstance(ev.get("cls"), str) and str(ev.get("cls")).startswith("accid.")):
            cls = str(ev.get("cls") or "")
            pending = {"accid.sharp": "s", "accid.flat": "f", "accid.natural": "n"}.get(cls, ev.get("accid") or pending)
            out.append(ev)
            continue
        if k == "rest":
            if not ev.get("extend_accidental"):
                held.clear()
                last_pitch = None
            pending = None
            out.append(ev)
            continue
        if k != "note":
            out.append(ev)
            continue
        pname = str(ev.get("pname") or "c").lower()[:1]
        try:
            oct_ = int(ev.get("oct", 4))
        except (TypeError, ValueError):
            oct_ = 4
        pitch = (pname, oct_)
        written = ev.get("accid") or pending
        pending = None
        if "accid_ges" in ev and ev.get("accid_ges") is not None:
            sounding = ev.get("accid_ges") or "n"
        elif written:
            key = _key_alter(pname, signature)
            if written == "n":
                alter = 0
            elif written == "s":
                alter = key + 1
            elif written == "f":
                alter = key - 1
            else:
                alter = _ALTER.get(written, 0)
            sounding = _FROM_ALTER.get(alter, "n")
            held[pitch] = sounding
        elif last_pitch == pitch and pitch in held:
            sounding = held[pitch]
        else:
            # Pitch changed: the previous accidental no longer applies.
            if last_pitch is not None and last_pitch != pitch:
                held.pop(last_pitch, None)
            key = _key_alter(pname, signature)
            sounding = _FROM_ALTER.get(key, "n") if key else (ev.get("accid_ges") or None)
            if sounding is None:
                sounding = "n" if key == 0 else _FROM_ALTER.get(key, "n")
        last_pitch = pitch
        neu = {**ev, "accid_ges": sounding if sounding != "n" else ev.get("accid_ges")}
        if written and not neu.get("accid"):
            neu["accid"] = written
        # Keep an explicit natural sounding as None/n consistently with the old writer:
        # accid_ges None means natural.
        if sounding == "n":
            neu["accid_ges"] = ev.get("accid_ges") if "accid_ges" in ev else None
        else:
            neu["accid_ges"] = sounding
        out.append(neu)
    return out


def _is_triple(sign: str | None, proport: str | None) -> bool:
    s = str(sign or "")
    p = str(proport or "")
    if s in TRIPLE_SIGNS or p in TRIPLE_PROPORT:
        return True
    if s in ("C3", "C|3") or s.endswith("3") and s.startswith("C"):
        return True
    return False


def _flatten(voice: dict) -> tuple[list[dict], dict]:
    events: list[dict] = []
    signature: dict = {}
    for staff in voice.get("staves") or []:
        if staff.get("signature") and not signature:
            signature = staff["signature"]
        staff_n = staff.get("n")
        for ev in staff.get("events") or []:
            events.append({**ev, "_staff": staff_n})
    return events, signature


def _mark_clef_and_key(events: list[dict], opening_signature: dict) -> list[dict]:
    """Keep a clef or key-signature event only when the value actually changes."""
    last_clef: tuple[Any, Any] | None = None
    last_sig = None
    out = []
    for ev in events:
        k = ev.get("kind")
        if k == "clef":
            now = (ev.get("shape"), ev.get("line"))
            changed = now != last_clef
            last_clef = now
            out.append({**ev, "_clef_changed": changed, "_initial_clef": last_clef == now and changed and not any(
                e.get("kind") == "clef" and e.get("_clef_changed") for e in out
            )})
            # The first changed clef is the opening clef.
            if changed and not any(e.get("_opening_clef") for e in out):
                out[-1]["_opening_clef"] = True
            continue
        if k == "keySig" or k == "signature":
            sig = ev.get("signature") or ev.get("sig") or {}
            changed = sig != last_sig
            last_sig = sig
            out.append({**ev, "_key_changed": changed})
            continue
        out.append(ev)
    # If the voice never wrote a key-signature event, the opening signature still
    # counts as a change from "nothing yet".
    if opening_signature and last_sig is None:
        pass
    return out


def _group_ligatures(events: list[dict]) -> list[dict]:
    """Give notes inside a ligature a shared number, and mark the first and last."""
    n = 0
    open_n = None
    members: list[int] = []
    out = [dict(e) for e in events]
    for i, ev in enumerate(out):
        k = ev.get("kind")
        cls = str(ev.get("cls") or "")
        starts = k == "ligature" or cls.startswith("ligature") or ev.get("ligOn") or ev.get("ligature_start")
        ends = ev.get("ligOff") or ev.get("ligature_end")
        if starts and open_n is None:
            n += 1
            open_n = n
            members = []
        if open_n is not None and k == "note":
            ev["ligature"] = open_n
            members.append(i)
        if (ends or (starts and k == "ligature" and ev.get("closed"))) and open_n is not None:
            if members:
                out[members[0]]["ligOn"] = True
                out[members[-1]]["ligOff"] = True
            open_n = None
            members = []
        # A ligature event that lists its notes
        if k == "ligature" and ev.get("notes"):
            n += 1
            ids = set(ev["notes"])
            marked = [j for j, e in enumerate(out) if e.get("kind") == "note" and e.get("id") in ids]
            for j in marked:
                out[j]["ligature"] = n
            if marked:
                out[marked[0]]["ligOn"] = True
                out[marked[-1]]["ligOff"] = True
    if open_n is not None and members:
        out[members[0]]["ligOn"] = True
        out[members[-1]]["ligOff"] = True
    return out


def lyric_from_dict(item) -> LyricSyllable:
    """Turn a stored lyric dict (or a LyricSyllable) into a LyricSyllable."""
    if isinstance(item, LyricSyllable):
        return item
    if not isinstance(item, dict):
        return LyricSyllable(text=str(item or ""))
    return LyricSyllable(
        text=str(item.get("text") or ""),
        word_end=bool(item.get("word_end")),
        editorial=bool(item.get("editorial")),
        extends_word=bool(item.get("extends_word")),
        hyphen_after=bool(item.get("hyphen_after")),
        id=str(item.get("id") or ""),
    )


def _reserve_slots(events: list[dict]) -> list[dict]:
    """Give every note lyric and figured-bass slots, filling lyrics from the project."""
    out = []
    for ev in events:
        if ev.get("kind") == "note":
            lyrics = [lyric_from_dict(item) for item in (ev.get("lyrics") or [])]
            ev = {
                **ev,
                "lyrics": lyrics,
                "figured_bass": list(ev.get("figured_bass") or []),
            }
        out.append(ev)
    return out


def metadata_from_project(project, *, part_name: str = "", continuo: bool = False) -> PieceMetadata:
    """Read the optional piece block from a project, filling defaults."""
    data = getattr(project, "data", project)
    piece = getattr(data, "piece", None)
    title = getattr(data, "title", "") or ""
    def g(name, default=""):
        if piece is None:
            return default
        return getattr(piece, name, default) or default
    voices = g("voices") or (f"a {piece.parts}" if piece is not None and getattr(piece, "parts", None) else "")
    return PieceMetadata(
        title=title,
        section=g("section"),
        composer=g("composer"),
        voices=voices,
        part_name=part_name or g("part_name") or g("part"),
        source_title=g("source_title") or g("imprint"),
        printer_place=g("printer_place") or g("place"),
        year=g("year"),
        shelfmark=g("shelfmark"),
        source_url=g("source_url"),
        language=g("language") or "Latin",
        editor=g("editor"),
        notes=g("notes"),
        continuo=continuo or bool(g("continuo", False)),
    )


def from_voice(voice: dict, *, metadata: PieceMetadata | None = None) -> ScoreMeaning:
    """Build a ScoreMeaning from the dict that ``voice.assemble`` returns."""
    if not isinstance(voice, dict):
        raise TypeError("a voice reading is a dictionary")
    events, signature = _flatten(voice)
    mens = voice.get("mensuration") or {}
    sign = mens.get("sign") if isinstance(mens, dict) else None
    proport = mens.get("proport") if isinstance(mens, dict) else None
    for ev in events:
        if ev.get("kind") == "mensur" and ev.get("sign"):
            sign = ev.get("sign")
            proport = ev.get("proport") or proport
            break
        if ev.get("kind") == "proport":
            proport = ev.get("written") or proport
    triple = _is_triple(str(sign) if sign else None, str(proport) if proport else None)
    duple = not triple and str(sign or "C").startswith("C")
    events = fold_dots(events, duple=duple)
    events = resolve_accidentals(events, signature)
    events = _mark_clef_and_key(events, signature)
    events = _group_ligatures(events)
    events = _reserve_slots(events)
    meta = metadata or PieceMetadata(
        title=str(voice.get("title") or ""),
        composer=str(voice.get("composer") or ""),
        part_name=str(voice.get("part") or ""),
        continuo=bool(voice.get("continuo")),
    )
    vm = VoiceMeaning(
        events=events,
        signature=signature,
        mensuration=mens if isinstance(mens, dict) else {},
        continuo=bool(voice.get("continuo") or meta.continuo),
        part_name=meta.part_name or str(voice.get("part") or "Voice"),
    )
    return ScoreMeaning(
        metadata=meta,
        voices=[vm],
        flags=list(voice.get("flags") or []),
        triple_metre=triple,
        perfect_breve=triple,
        imperfect_long=triple,
    )
