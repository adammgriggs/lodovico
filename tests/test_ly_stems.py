"""LilyPond export writes a stem command only for middle-line notes with downward stems."""
from __future__ import annotations

from pathlib import Path

import pytest

from lodovico.editions.lilypond import read_ly
from lodovico.editions.write_ly import _MusicWriter, write_ly, write_ly_text
from test_write_ly import _compile


def _note(down=False, **kw):
    """A minim on the middle line of the alto clef (C on the third line)."""
    ev = {"kind": "note", "dur": "minima", "pname": "c", "oct": 4, "minims": 1}
    if down:
        ev["stem_up"] = False
    ev.update(kw)
    return ev


def _clef(shape, line):
    return {"kind": "clef", "shape": shape, "line": line}


def _voice(events):
    return {"staves": [{"n": 1, "events": [_clef("C", 3)] + events, "signature": {}}], "flags": []}


def _music(text):
    return text.split("music =", 1)[1].split("\n\\score", 1)[0]


def _stems(data):
    ed = read_ly(data)
    return [e.stem_down for st in ed.staves.values() for e in st["events"] if e.kind == "note"]


def _written_stems(events):
    """Stem commands written before each note, found by reading the exported file back."""
    text = write_ly_text(_voice(events))[0]
    music = _music(text)
    assert "\\stemNeutral" not in music and "\\stemUp" not in music
    assert music.count("stemDown") == music.count("\\once \\stemDown")
    stems = _stems(text.encode("utf-8"))
    assert music.count("\\once \\stemDown") == sum(stems)
    return stems


# Each clef and the note that lies on the middle line under it.
MIDDLE = [
    ("C", 1, "g", 4), ("C", 2, "e", 4), ("C", 3, "c", 4), ("C", 4, "a", 3), ("C", 5, "f", 3),
    ("F", 3, "f", 3), ("F", 4, "d", 3), ("F", 5, "b", 2),
    ("G", 1, "d", 5), ("G", 2, "b", 4),
]


def _shift(letter, octave, steps):
    n = octave * 7 + "cdefgab".index(letter) + steps
    return "cdefgab"[n % 7], n // 7


@pytest.mark.parametrize("shape,line,letter,octave", MIDDLE)
def test_only_middle_line_notes_get_stem_commands(shape, line, letter, octave):
    expected = []
    events: list[dict] = [_clef(shape, line)]
    for pos in range(-2, 11):
        p, o = _shift(letter, octave, pos - 4)
        for direction in (False, True, None):
            events.append(_note(pname=p, oct=o, stem_up=direction))
            expected.append(pos == 4 and direction is False)
    voice = {"staves": [{"n": 1, "events": events, "signature": {}}], "flags": []}
    text = write_ly_text(voice)[0]
    music = _music(text)
    assert "\\stemNeutral" not in music and "\\stemUp" not in music
    assert music.count("stemDown") == 1
    assert _stems(text.encode("utf-8")) == expected


def test_middle_line_follows_clef_changes():
    events = [
        _note(True),                                   # C4, middle line in C3
        _note(True, accid="s", accid_ges="s"),         # a sharp does not move the note
        _clef("G", 2),
        _note(True),                                   # C4 is below the staff in treble clef
        _note(True, pname="b", oct=4),                 # B4, middle line in treble clef
        _note(pname="b", oct=4, stem_up=True),
        _clef("F", 4),
        _note(True, pname="d", oct=3),                 # D3, middle line in bass clef
    ]
    assert _written_stems(events) == [True, True, False, True, False, True]


def test_consecutive_middle_line_notes_keep_individual_commands(tmp_path):
    events = [_note(True), _note(True), {"kind": "dot"}, _note(True), _note(True, colored=True), _note()]
    assert _written_stems(events) == [True, True, True, True, False]
    out = write_ly(_voice(events), tmp_path / "stems.ly")
    _compile(Path(out.path), tmp_path)


@pytest.mark.parametrize("kind", ["note", "rest", "note_plain", "rest_plain"])
def test_duplicate_prefixes_are_removed(kind, monkeypatch):
    """Even if a prefix were carried over, each note or rest gets it only once."""
    original = _MusicWriter._timed

    def with_leftovers(self, ev):
        prefix = (r"\once \override Rest.staff-position = #0" if kind.startswith("rest")
                  else r"\once \stemDown")
        self.pending.extend([prefix, prefix])
        return original(self, ev)

    monkeypatch.setattr(_MusicWriter, "_timed", with_leftovers)
    events = {
        "note": _note(True),
        "note_plain": _note(),
        "rest": {"kind": "rest", "dur": "minima", "minims": 1, "rest_staff_position": 0},
        "rest_plain": {"kind": "rest", "dur": "minima", "minims": 1},
    }
    music = " ".join(_music(write_ly_text(_voice([events[kind]]))[0]).split())
    prefix = (r"\once \override Rest.staff-position = #0" if kind.startswith("rest")
              else r"\once \stemDown")
    assert music.count(prefix) == 1, music


@pytest.mark.parametrize("body,expected", [
    (r"\once \stemDown c2 d e", [True, False, False]),
    (r"\stemDown c2 d e \stemNeutral f", [True, True, True, False]),
    (r"\stemDown c2 d e \stemNeutral", [True, True, True]),
    (r"\stemDown c2 d \stemUp e f", [True, True, False, False]),
])
def test_reader_reads_both_stem_forms(body, expected):
    data = ("\\score { \\new MensuralStaff { \\new MensuralVoice { " + body + " } } }").encode("utf-8")
    assert _stems(data) == expected
