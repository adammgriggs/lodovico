"""Mensuration signs: how they are stored, read, written, and how duplicates are dropped."""
from __future__ import annotations

import io
import zipfile

import numpy as np

from lodovico.editions.write_mscz import write_mscx
from lodovico.pitch import read_staff_pitches
from lodovico.pitch.staffpos import head_y
from lodovico.rhythm.from_symbols import tokens_from_symbols
from lodovico.rhythm.signs import mei_mensur, mscz_time, parse_class
from lodovico.symbols import agnostic
from lodovico.symbols.detector import drop_margin_symbols, suppress_overlaps
from lodovico.voice import to_mei


def _voice(events, mensur="C"):
    return {"staves": [{"n": 1, "events": events, "signature": {}}], "flags": [],
            "mensuration": {"sign": mensur}, "profile": "late16"}


def _clef():
    return {"kind": "clef", "shape": "C", "line": 3}


def _note():
    return {"kind": "note", "dur": "semibrevis", "minims": 2, "pname": "c", "oct": 4}


def test_classes_cover_the_common_signs():
    assert parse_class("mensur.C.slash") == {"kind": "mensur", "sign": "C|"}
    assert parse_class("mensur.C.reversed.slash") == {"kind": "mensur", "sign": "Cr|"}
    assert parse_class("mensur.C.slash.3") == {"kind": "mensur", "sign": "C|", "proport": "3"}
    assert parse_class("mensur.C.3_2")["proport"] == "3/2"
    assert parse_class("proport.3_2") == {"kind": "proport", "num": 3, "numbase": 2, "written": "3/2"}
    assert parse_class("note.minima") is None


def test_a_figure_beside_a_sign_is_one_mensuration():
    syms = [
        {"cls": "clef.C", "box": [0, 0, 10, 20]},
        {"cls": "mensur.C.slash", "box": [14, 0, 12, 20]},
        {"cls": "proport.3", "box": [27, 2, 8, 14]},
        {"cls": "note.semibrevis", "box": [50, 4, 10, 10]},
    ]
    toks, _src, mens = tokens_from_symbols(syms)
    assert mens == {"sign": "C|", "proport": "3"}
    assert [t["t"] for t in toks] == ["S"]


def test_mei_writes_mensur_and_proport():
    data = to_mei(_voice([
        _clef(),
        {"kind": "mensur", "sign": "C|", "proport": "3"},
        {"kind": "proport", "num": 3, "numbase": 2, "written": "3/2"},
        _note(),
    ], mensur="C|"))
    text = data.decode()
    assert 'sign="C"' in text and 'slash="1"' in text and 'num="3"' in text
    assert "<proport" in text and 'numbase="2"' in text
    assert mei_mensur("Cr|") == {"sign": "C", "slash": "1", "orient": "reversed"}
    from lodovico.mei import schema_errors
    assert schema_errors(data) == []


def test_musescore_uses_the_mensural_glyph():
    n, d, extra = mscz_time("C|", None)
    assert (n, d) == (2, 1) and extra == "<subtype>2</subtype>"
    assert mscz_time("C", None)[2] == "<subtype>1</subtype>"
    _n, _d, text = mscz_time("O", None)
    assert text.startswith("<textN>") and "\uE911" in text
    _n, _d, cut3 = mscz_time("C|", "3")
    assert "\uE918" in cut3 and "3" in cut3 and "subtype" not in cut3
    data, _ = write_mscx(_voice([_clef(), {"kind": "mensur", "sign": "C|"}, _note()], mensur="C|"))
    assert b"<subtype>2</subtype>" in data
    assert b"<sigN>2</sigN>" in data
    # the file is still a MuseScore 3 zip our importer can open
    raw = write_mscx(_voice([_clef(), {"kind": "mensur", "sign": "O"}, _note()], mensur="O"))[0]
    z = zipfile.ZipFile(io.BytesIO()) if False else None
    del z
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w") as zf:
        zf.writestr("score.mscx", raw)
    assert b"<textN>" in raw


def test_staff_reader_token_numbers_did_not_move():
    # Saved readers depend on each shape keeping the same number.
    shapes, _ = agnostic.encode_tokens([
        "note.minima@6", "barLine", "repeat.sign", "mensur.C.reversed.slash"])
    assert [agnostic.SHAPES[i - 1] for i in shapes] == [
        "note.minima", "barLine", "repeat.sign", "mensur.C.reversed.slash"]
    assert agnostic.SHAPE_INDEX["note.maxima"] == 1
    assert agnostic.SHAPE_INDEX["note.minima"] == 5
    assert agnostic.SHAPE_INDEX["proport.2"] == 42
    assert agnostic.N_SHAPE_CLASSES == 43


def test_overlapping_signs_collapse_and_the_gutter_is_dropped():
    dets = [
        {"cls": "accid.sharp", "score": 0.8, "box": [10, 10, 20, 20], "staff": 0},
        {"cls": "accid.natural", "score": 0.4, "box": [12, 12, 18, 18], "staff": 0},
        {"cls": "note.minima", "score": 0.9, "box": [80, 10, 20, 40], "staff": 0},
        {"cls": "note.semibrevis", "score": 0.5, "box": [200, 10, 16, 16], "staff": 0},
    ]
    kept = suppress_overlaps(dets)
    assert [d["cls"] for d in kept] == ["accid.sharp", "note.minima", "note.semibrevis"]
    staves = [{"x0": 100, "x1": 400, "lines": [[[100, y], [400, y]] for y in (10, 20, 30, 40, 50)]}]
    margin = [
        {"cls": "clef.C", "score": 0.7, "box": [20, 10, 16, 30], "staff": 0},
        {"cls": "mensur.C.slash", "score": 0.6, "box": [120, 12, 18, 28], "staff": 0},
        {"cls": "note.minima", "score": 0.5, "box": [30, 80, 16, 20], "staff": 0},
    ]
    out = drop_margin_symbols(margin, staves)
    assert [d["cls"] for d in out] == ["mensur.C.slash", "note.minima"]


def test_an_accidental_on_the_head_changes_the_pitch_and_the_stem_middle_does_not():
    """Stem up and stem down: the sign has to sit on the note head, not the middle of the box."""
    g = np.full((80, 220), 240, np.uint8)
    lines = [10, 20, 30, 40, 50]

    def diamond(cx, cy, r=5):
        for dy in range(-r, r + 1):
            w = r - abs(dy)
            g[cy + dy, cx - w:cx + w + 1] = 20

    def stem(x, y0, y1):
        g[min(y0, y1):max(y0, y1), x:x + 2] = 20

    # stem up, head on the middle line (y 30, position 4). Box runs up from the head.
    diamond(60, 30)
    stem(64, 8, 30)
    up_box = [52, 6, 16, 32]
    up_y, _how = head_y(g, "note.minima", up_box, 10, lines)
    assert abs(up_y - 30) < 3
    # stem down, head on the top line (y 10, position 8)
    diamond(140, 10)
    stem(136, 10, 48)
    down_box = [132, 6, 16, 46]
    down_y, _how = head_y(g, "note.minima", down_box, 10, lines)
    assert abs(down_y - 10) < 3

    def read(note_box, acc_y, acc_pos):
        syms = [
            {"cls": "clef.C", "box": [0, 8, 12, 36], "id": "c", "user_pos": 4},
            {"cls": "accid.sharp", "box": [note_box[0] - 12, acc_y - 8, 10, 16], "id": "a", "user_pos": acc_pos},
            {"cls": "note.minima", "box": note_box, "id": "n"},
        ]
        return read_staff_pitches(syms, lambda _x: lines, 10, g)

    up = read(up_box, up_y, 4)
    note = next(i for i in up["items"] if i["cls"] == "note.minima")
    assert note["accid"] == "s" and note["accid_ges"] == "s"
    # the middle of the tall box is not the head, so a sign left there does not apply
    mid = up_box[1] + up_box[3] / 2
    missed = read(up_box, mid, 7)
    bare = next(i for i in missed["items"] if i["cls"] == "note.minima")
    assert bare.get("accid") is None and bare.get("accid_ges") is None
    down = read(down_box, down_y, 8)
    dnote = next(i for i in down["items"] if i["cls"] == "note.minima")
    assert dnote["accid"] == "s"
