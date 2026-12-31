r"""LilyPond export: stem-down notes are written once each, and long runs use \stemDown ... \stemNeutral."""
from __future__ import annotations

import re
from fractions import Fraction as Fr

from lodovico.editions.lilypond import read_ly
from lodovico.editions.write_ly import write_ly_text


def _note(down=False, **kw):
    ev = {"kind": "note", "dur": "minima", "pname": "c", "oct": 4, "minims": 1}
    if down:
        ev["stem_up"] = False
    ev.update(kw)
    return ev


def _voice(events):
    return {"staves": [{"n": 1, "events": [{"kind": "clef", "shape": "C", "line": 3}] + events, "signature": {}}],
            "flags": []}


def _music(text):
    return text.split("music =", 1)[1].split("\n\\score", 1)[0]


def _stems(text):
    ed = read_ly(text.encode("utf-8"))
    return [e.stem_down for st in ed.staves.values() for e in st["events"] if e.kind == "note"]


def test_no_prefix_is_written_twice_in_a_row():
    events = [_note(True), {"kind": "dot"}, _note(True), {"kind": "custos", "pname": "c", "oct": 4},
              _note(True, colored=True), _note(True, ligOn=True), _note(True), _note(True, ligOff=True),
              {"kind": "rest", "dur": "minima", "minims": 1, "rest_staff_position": 0},
              {"kind": "rest", "dur": "minima", "minims": 1, "rest_staff_position": 0},
              _note(True, editorial=True), _note(True)]
    music = _music(write_ly_text(_voice(events))[0])
    flat = " ".join(music.split())
    for prefix in (r"\once \stemDown", r"\col", r"\once \override Rest.staff-position = #0"):
        assert f"{prefix} {prefix}" not in flat, music
    assert not re.search(r"(\\(?:once|stemDown|col)\b[^\\]*)\1", flat.replace("\n", " ")), music


def test_three_or_more_stems_down_use_one_run():
    events = [_note(True), _note(True), _note(True), _note(True), _note(), _note(True), _note(True)]
    text = write_ly_text(_voice(events))[0]
    music = _music(text)
    assert len(re.findall(r"(?<!once )\\stemDown", music)) == 1
    assert "\\once \\stemDown" in music          # the pair of two keeps the one-note form
    assert music.count("\\once \\stemDown") == 2
    assert music.count("\\stemNeutral") == 1
    assert _stems(text) == [True, True, True, True, False, True, True]


def test_a_rest_ends_a_stem_run_and_runs_round_trip():
    rest = {"kind": "rest", "dur": "semibrevis", "minims": 2}
    events = [_note(True), _note(True), rest, _note(True), _note(True), _note(True, ligOff=False)]
    text = write_ly_text(_voice(events))[0]
    music = _music(text)
    assert "\\stemNeutral" in music
    assert music.count("\\once \\stemDown") == 2   # the two before the rest
    assert _stems(text) == [True, True, True, True, True]


def test_ligature_run_round_trips():
    events = [_note(True, ligOn=True), _note(True), _note(True, ligOff=True), _note()]
    text = write_ly_text(_voice(events))[0]
    music = _music(text)
    assert "\\stemDown" in music and "\\stemNeutral" in music
    assert _stems(text) == [True, True, True, False]
