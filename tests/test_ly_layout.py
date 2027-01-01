"""LilyPond music layout: rest runs, line breaks, and round trip."""
from __future__ import annotations

from fractions import Fraction as Fr

from lodovico.editions.lilypond import read_ly
from lodovico.editions.write_ly import write_ly_text
from test_write_ly import _clef, _note, _rest, _voice


def _music(text: str) -> str:
    return text.split("music =", 1)[1].split("\n\\score", 1)[0]


def test_owner_rest_run_example_round_trips():
    events = [
        _clef("C", 3),
        _rest("longa", 8, rest_staff_position=0),
        _rest("longa", 8, rest_staff_position=0),
        _rest("longa", 8, rest_staff_position=2),
        _rest("longa", 8, rest_staff_position=2),
        _rest("longa", 8, rest_staff_position=0),
        _rest("longa", 8, rest_staff_position=0),
        _rest("longa", 8, rest_staff_position=-2),
        _rest("longa", 8, rest_staff_position=-2),
        _rest("longa", 8, rest_staff_position=0),
        _rest("brevis", 4, rest_staff_position=0),
        _rest("semibrevis", 2, rest_staff_position=0),
        _note("brevis", "d", 4, minims=6),
        {"kind": "dot"},
        _note("semibrevis", "e", 4, minims=2),
    ]
    text, _ = write_ly_text(_voice(events))
    music = _music(text)
    assert r"\override Rest.staff-position = #2" in music
    assert r"\override Rest.staff-position = #-2" in music
    assert r"\revert Rest.staff-position" in music
    assert r"\once \override Rest.staff-position" not in music
    # Each override and revert sits on its own line.
    for line in music.splitlines():
        stripped = line.strip()
        if stripped.startswith(r"\override") or stripped.startswith(r"\revert"):
            assert stripped in (
                r"\override Rest.staff-position = #2",
                r"\override Rest.staff-position = #-2",
                r"\revert Rest.staff-position",
            )
    ed = read_ly(text.encode("utf-8"))
    rests = [e for st in ed.staves.values() for e in st["events"] if e.kind == "rest"]
    notes = [e for st in ed.staves.values() for e in st["events"] if e.kind == "note"]
    # Semibreve rests hang two positions above the written staff-position, so
    # a default semibreve (written 0) reads back as 2.
    assert [r.rest_staff_position for r in rests] == [0, 0, 2, 2, 0, 0, -2, -2, 0, 0, 2]
    assert len(notes) == 2


def test_repeated_pitch_on_a_line_and_round_trip():
    events = [_clef("G", 2)] + [_note("minima", "a", 4, minims=1) for _ in range(3)]
    events += [_note("semiminima", "a", 4, minims=Fr(1, 2)) for _ in range(2)]
    text, _ = write_ly_text(_voice(events))
    music = _music(text)
    assert "a2 2 2" in music.replace("\n", " ")
    ed = read_ly(text.encode("utf-8"))
    notes = [e for st in ed.staves.values() for e in st["events"] if e.kind == "note"]
    assert len(notes) == 5


def test_existing_round_voice_still_reads_back():
    from test_write_ly import _round_voice
    text, _ = write_ly_text(_round_voice())
    ed = read_ly(text.encode("utf-8"))
    notes = [e for st in ed.staves.values() for e in st["events"] if e.kind == "note"]
    rests = [e for st in ed.staves.values() for e in st["events"] if e.kind == "rest"]
    assert len(notes) >= 10
    assert rests
