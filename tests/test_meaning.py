"""Shared musical meaning: dots, accidentals, triple metre, metadata slots."""
from fractions import Fraction as Fr

from lodovico.meaning import from_voice, fold_dots, resolve_accidentals
from lodovico.meaning.score import PieceMetadata, _is_triple


def _note(pname, oct_, **kw):
    ev = {"kind": "note", "dur": "minima", "pname": pname, "oct": oct_, "minims": 1}
    ev.update(kw)
    return ev


def test_fold_dots_attaches_to_the_note_before():
    events = [_note("c", 4), {"kind": "dot"}, _note("d", 4)]
    out = fold_dots(events, duple=True)
    assert [e["kind"] for e in out] == ["note", "note"]
    assert out[0]["_follow_dots"] == 1
    assert "_follow_dots" not in out[1]


def test_accidental_holds_for_same_pitch_until_pitch_changes():
    events = [
        {"kind": "accidental", "cls": "accid.sharp"},
        _note("f", 4),
        _note("f", 4),
        _note("g", 4),
    ]
    out = resolve_accidentals(events, {})
    notes = [e for e in out if e["kind"] == "note"]
    assert notes[0]["accid_ges"] == "s"
    assert notes[1]["accid_ges"] == "s"
    assert notes[2]["accid_ges"] in (None, "n")


def test_rest_ends_an_accidental_by_default():
    events = [
        {"kind": "accidental", "cls": "accid.flat"},
        _note("b", 3),
        {"kind": "rest", "dur": "minima", "minims": 1},
        _note("b", 3),
    ]
    notes = [e for e in resolve_accidentals(events, {}) if e["kind"] == "note"]
    assert notes[0]["accid_ges"] == "f"
    assert notes[1]["accid_ges"] in (None, "n")


def test_natural_cancels_and_sharp_moves_from_key_pitch():
    # B is flat in the key. A natural makes B natural. A later sharp on B
    # (after a pitch change) raises one semitone from the key pitch: B natural.
    events = [
        {"kind": "accidental", "cls": "accid.natural"},
        _note("b", 3),
        _note("c", 4),
        {"kind": "accidental", "cls": "accid.sharp"},
        _note("b", 3),
    ]
    notes = [e for e in resolve_accidentals(events, {"6": "f"}) if e["kind"] == "note"]
    assert notes[0]["accid_ges"] in (None, "n")
    assert notes[2]["accid_ges"] in (None, "n")  # Bb + sharp = B natural


def test_triple_metre_marks_perfect_breve():
    assert _is_triple("O", None)
    assert _is_triple("C", "3")
    assert _is_triple("C3", None)
    meaning = from_voice({
        "staves": [{"n": 1, "events": [
            {"kind": "clef", "shape": "C", "line": 1},
            {"kind": "mensur", "sign": "O"},
            _note("c", 4, dur="brevis", minims=6),
        ], "signature": {}}],
        "mensuration": {"sign": "O"},
    })
    assert meaning.triple_metre and meaning.perfect_breve and meaning.imperfect_long


def test_clef_marked_only_when_it_changes():
    meaning = from_voice({
        "staves": [{"n": 1, "events": [
            {"kind": "clef", "shape": "C", "line": 1},
            _note("c", 5, dur="semibrevis", minims=2),
            {"kind": "clef", "shape": "C", "line": 1},
            _note("c", 5, dur="semibrevis", minims=2),
            {"kind": "clef", "shape": "C", "line": 3},
            _note("c", 4, dur="semibrevis", minims=2),
        ], "signature": {}}],
        "mensuration": {"sign": "C"},
    })
    clefs = [e for e in meaning.voices[0].events if e["kind"] == "clef"]
    assert [c["_clef_changed"] for c in clefs] == [True, False, True]


def test_notes_reserve_lyric_and_figured_bass_slots():
    meaning = from_voice({
        "staves": [{"n": 1, "events": [_note("c", 4)], "signature": {}}],
        "mensuration": {"sign": "C"},
    })
    note = next(e for e in meaning.voices[0].events if e["kind"] == "note")
    assert note["lyrics"] == []
    assert note["figured_bass"] == []


def test_lyric_slot_keeps_printed_breaks():
    meaning = from_voice({
        "staves": [{"n": 1, "events": [_note("c", 4) | {"lyrics": [
            {"text": "Iu", "extends_word": True, "hyphen_after": True, "word_end": False},
        ]}], "signature": {}}],
        "mensuration": {"sign": "C"},
    })
    note = next(e for e in meaning.voices[0].events if e["kind"] == "note")
    assert note["lyrics"][0].text == "Iu"
    assert note["lyrics"][0].extends_word is True
    assert note["lyrics"][0].hyphen_after is True


def test_metadata_defaults_language_to_latin():
    meta = PieceMetadata()
    assert meta.language == "Latin"
    assert meta.header_title() == "Untitled"
    meta.title = "Iubilemus"
    meta.section = "Secunda pars"
    assert "Secunda pars" in meta.header_title()
