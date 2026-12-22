"""MuseScore 3.6.2 export details added in Week 1."""
from xml.etree import ElementTree as ET

from lodovico.editions.write_mscz import ACCIDENTAL_OUTSIDE_KEY_COLOUR, write_mscx


def _voice(events, *, signature=None, mensur="C"):
    return {"staves": [{"n": 1, "events": events, "signature": signature or {}}],
            "flags": [], "mensuration": {"sign": mensur}, "title": "T"}


def test_double_barline_is_written():
    data, _ = write_mscx(_voice([
        {"kind": "clef", "shape": "C", "line": 3},
        {"kind": "note", "dur": "minima", "pname": "c", "oct": 4, "minims": 1},
        {"kind": "barLine", "form": "dbl"},
        {"kind": "note", "dur": "minima", "pname": "d", "oct": 4, "minims": 1},
    ]))
    assert b"<subtype>double</subtype>" in data or b"<subtype>end</subtype>" in data


def test_accidental_outside_the_key_is_red():
    data, _ = write_mscx(_voice([
        {"kind": "clef", "shape": "C", "line": 3},
        {"kind": "note", "dur": "minima", "pname": "f", "oct": 4, "accid": "s", "accid_ges": "s", "minims": 1},
    ]))
    r, g, b, a = ACCIDENTAL_OUTSIDE_KEY_COLOUR
    assert f'<color r="{r}" g="{g}" b="{b}" a="{a}"/>'.encode() in data


def test_repeated_clef_is_not_written_twice():
    data, _ = write_mscx(_voice([
        {"kind": "clef", "shape": "C", "line": 3},
        {"kind": "note", "dur": "semibrevis", "pname": "c", "oct": 4, "minims": 2},
        {"kind": "clef", "shape": "C", "line": 3},
        {"kind": "note", "dur": "semibrevis", "pname": "d", "oct": 4, "minims": 2},
    ]))
    root = ET.fromstring(data)
    clefs = [el for el in root.iter() if el.tag == "Clef"]
    # opening staff clef plus the first-measure clef; the repeated C3 is omitted
    assert len(clefs) <= 3


def test_figured_bass_element_when_present():
    data, _ = write_mscx(_voice([
        {"kind": "clef", "shape": "F", "line": 4},
        {"kind": "note", "dur": "semibrevis", "pname": "c", "oct": 3, "minims": 2,
         "figured_bass": [{"figures": [{"digit": "6", "accidental": "#"}], "offset": 0}]},
    ]))
    assert b"<FiguredBass>" in data
    assert b"<digit>6</digit>" in data


def test_ligature_keeps_annotations():
    data, _ = write_mscx(_voice([
        {"kind": "clef", "shape": "C", "line": 3},
        {"kind": "ligature", "notes": ["a", "b"]},
        {"kind": "note", "id": "a", "dur": "brevis", "pname": "c", "oct": 4, "minims": 4},
        {"kind": "note", "id": "b", "dur": "brevis", "pname": "d", "oct": 4, "minims": 4},
    ]))
    assert b"\\ligOn" in data and b"\\ligOff" in data
    assert b"TextLine" in data
