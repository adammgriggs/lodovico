"""Pitch reading: staff positions, clefs, signatures, source accidentals (heeded/unheeded), MEI voice."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
from hypothesis import given, settings as hsettings, strategies as st

from lodovico import errors as E
from lodovico.pitch import PitchSettings, read_staff_pitches, staff_position
from lodovico.pitch.read import diatonic, name

ROOT = Path(__file__).resolve().parents[1]
SP = 10.0
LINES = [100.0, 110.0, 120.0, 130.0, 140.0]          # top first; bottom line at y 140


def at(_x):
    return LINES


def sym(cls, x, pos, w=8, h=8, **kw):
    """A symbol whose box middle sits at staff position pos (0 = bottom line)."""
    y = 140 - pos * SP / 2
    return {"cls": cls, "box": [x, y - h / 2, w, h], **kw}


def clef_c(line, x=0):                 # line 1 = bottom
    return sym("clef.C", x, 2 * (line - 1), h=20)


def pitches(r):
    return [f"{i['pname']}{i['oct']}{i['accid_ges'] or ''}" for i in r["items"] if "pname" in i]


def test_positions():
    assert staff_position(140, LINES) == (0, 0.0)
    assert staff_position(135, LINES)[0] == 1
    assert staff_position(100, LINES)[0] == 8
    assert staff_position(150, LINES)[0] == -2


def test_user_pos_sets_a_clef_line_and_does_not_pitch_a_rest():
    """The box of this C clef sits on the bottom line, but the person put it on line 4.
    The rest's stored position is only where it was drawn."""
    clef = sym("clef.C", 0, 0, h=30)
    clef["user_pos"] = 6
    rest = sym("rest.minima", 40, 4)
    rest["user_pos"] = 12
    note = sym("note.semibrevis", 80, 0)
    r = read_staff_pitches([clef, rest, note], at, SP)
    assert r["clef"]["line"] == 4 and r["clef"]["pos"] == 6
    assert pitches(r) == ["d3"]
    rests = [it for it in r["items"] if str(it["cls"]).startswith("rest.")]
    assert rests and "pname" not in rests[0] and rests[0]["how"] != "user" and rests[0]["pos"] == 4
    g = sym("clef.G", 0, 4, h=30)
    g["user_pos"] = 2
    r = read_staff_pitches([g, sym("note.semibrevis", 40, 2)], at, SP)
    assert r["clef"]["line"] == 2 and pitches(r) == ["g4"]
    assert not any(f["code"] == "CLEF_UNSURE" for f in r["flags"])
    f = sym("clef.F", 0, 0, h=30)
    f["user_pos"] = 4
    r = read_staff_pitches([f, sym("note.semibrevis", 40, 4)], at, SP)
    assert r["clef"]["line"] == 3 and pitches(r) == ["f3"]


def test_c_clefs_and_f_g_clefs():
    for line, first in ((1, "c4"), (2, "a3"), (3, "f3"), (4, "d3")):
        r = read_staff_pitches([clef_c(line), sym("note.semibrevis", 20, 0)], at, SP)
        assert pitches(r) == [first], line
    r = read_staff_pitches([sym("clef.F", 0, 6, h=30), sym("note.semibrevis", 20, 6)], at, SP)
    assert pitches(r) == ["f3"] and any(f["code"] == "CLEF_UNSURE" for f in r["flags"])
    r = read_staff_pitches([sym("clef.G", 0, 2, h=30), sym("note.semibrevis", 20, 2)], at, SP)
    assert pitches(r) == ["g4"]


def test_signature_flat_all_octaves_and_written():
    syms = [clef_c(1), sym("accid.flat", 10, 6, h=8), sym("note.semibrevis", 20, 6), sym("note.semibrevis", 30, -1)]
    # the flat's bowl: put the box so its lower part is at position 6 (b4)
    syms[1]["box"][1] = 140 - 6 * SP / 2 - 0.72 * 8
    r = read_staff_pitches(syms, at, SP)
    assert [i.get("role") for i in r["items"] if "accid" in i and "pname" not in i] == ["signature"]
    assert pitches(r) == ["b4f", "b3f"]
    r = read_staff_pitches(syms, at, SP, settings={"signature_octaves": "written"})
    assert pitches(r) == ["b4f", "b3"]


def test_source_accidental_heeded_unheeded_and_repeats():
    syms = [clef_c(1), sym("note.semibrevis", 10, 0), sym("accid.sharp", 20, 3, id="acc1"),
            sym("note.minima", 30, 3), sym("note.minima", 40, 3), sym("note.minima", 50, 2), sym("note.minima", 60, 3)]
    r = read_staff_pitches(syms, at, SP)
    assert pitches(r) == ["c4", "f4s", "f4s", "e4", "f4"]
    notes = [i for i in r["items"] if "pname" in i]
    assert notes[1]["accid"] == "s" and notes[2]["accid"] is None and notes[2]["accid_from"] == "acc1"
    assert pitches(read_staff_pitches(syms, at, SP, settings={"accidental_scope": "note"})) == ["c4", "f4s", "f4", "e4", "f4"]
    un = read_staff_pitches(syms, at, SP, settings={"unheeded": ["acc1"]})
    assert pitches(un) == ["c4", "f4", "f4", "e4", "f4"]
    assert [i for i in un["items"] if "pname" in i][1]["accid"] == "s"       # still written
    assert pitches(read_staff_pitches(syms, at, SP, settings={"heed_accidentals": False}))[1] == "f4"


def test_sharp_cancels_signature_flat():
    syms = [clef_c(1), sym("accid.flat", 5, 6), sym("note.semibrevis", 15, 0), sym("accid.sharp", 20, 6),
            sym("note.semibrevis", 30, 6)]
    syms[1]["box"][1] = 140 - 6 * SP / 2 - 0.72 * 8
    r = read_staff_pitches(syms, at, SP)
    assert pitches(r) == ["c4", "b4"]


def test_sharp_before_a_note_at_the_staff_start_is_no_signature():
    """Iubilemus Cantus m93: a sharp right after the clef, before a note at its own position, was
    taken as a C-sharp signature for that staff and the next."""
    syms = [clef_c(1), sym("accid.sharp", 10, 7), sym("note.semibrevis", 20, 7), sym("note.semibrevis", 40, 7)]
    r = read_staff_pitches(syms, at, SP)
    assert r["signature"] == {} and [i["role"] for i in r["items"] if "accid" in i and "pname" not in i] == ["source"]
    assert pitches(r) == ["c5s", "c5s"]
    # a flat in the same place is still the signature; so is a sharp far from the note
    syms2 = [clef_c(1), sym("accid.sharp", 10, 7), sym("note.semibrevis", 60, 7)]
    assert read_staff_pitches(syms2, at, SP)["signature"]


def test_orphan_accidental_and_no_clef_flagged():
    r = read_staff_pitches([clef_c(1), sym("note.semibrevis", 10, 0), sym("accid.sharp", 20, 3),
                            sym("note.minima", 60, 7)], at, SP)
    assert any(f["code"] == "ORPHAN_ACCIDENTAL" for f in r["flags"])
    r = read_staff_pitches([sym("note.semibrevis", 10, 0)], at, SP)
    assert pitches(r) == [] and r["flags"][0]["code"] == "NO_CLEF"


def test_clef_carried_to_next_staff():
    r1 = read_staff_pitches([clef_c(4), sym("note.brevis", 10, 0)], at, SP)
    r2 = read_staff_pitches([sym("note.brevis", 10, 0)], at, SP, clef=r1["clef"], signature=r1["signature"])
    assert pitches(r2) == ["d3"]


def test_settings_validation():
    for bad in ({"x": 1}, {"signature_octaves": "some"}, {"accidental_scope": 3}, {"heed_accidentals": "yes"},
                {"unheeded": "acc1"}):
        with pytest.raises(E.UsageError):
            PitchSettings.make(bad)
    with pytest.raises(E.UsageError):
        read_staff_pitches([], at, 0)


def test_names():
    assert name(diatonic("c", 4)) == ("c", 4) and name(diatonic("b", 3) + 1) == ("c", 4)


CLASSES = ["clef.C", "clef.F", "clef.G", "accid.flat", "accid.sharp", "accid.natural", "note.minima", "note.brevis",
           "note.semiminima", "rest.minima", "custos", "dot", "mensur.C", "barLine", "other", "note.longa"]


@hsettings(max_examples=300, deadline=None)
@given(st.lists(st.tuples(st.sampled_from(CLASSES), st.floats(-50, 400), st.floats(-200, 400),
                          st.floats(0.5, 80), st.floats(0.5, 120)), max_size=40),
       st.fixed_dictionaries({}, optional={"accidental_scope": st.sampled_from(["note", "repeats"]),
                                           "signature_octaves": st.sampled_from(["all", "written"]),
                                           "heed_accidentals": st.booleans()}))
def test_fuzz_never_crashes(raw, sett):
    import numpy as np
    g = (np.random.default_rng(0).random((300, 400)) * 255).astype("uint8")
    syms = [{"cls": c, "box": [x, y, w, h]} for c, x, y, w, h in raw]
    for gray in (None, g):
        r = read_staff_pitches(syms, at, SP, gray, sett)
        for i in r["items"]:
            if "pname" in i:
                assert i["pname"] in "cdefgab" and isinstance(i["oct"], int)


# ------------------------------------------------------------ the Gabrieli page

def test_gabrieli_pitches_and_mei_voice(tmp_path):
    sys.path.insert(0, str(ROOT / "tools"))
    import pitch_page
    import voice_page
    from lodovico import mei, voice
    rep, _ = pitch_page.evaluate()
    s1, s9 = rep["staves"]
    assert s1["clef"]["line"] == 1 and s9["clef"]["line"] == 1           # C1: the Cantus clef
    notes9 = [i for i in s9["items"] if "pname" in i]
    sharp = [i for i in notes9 if i.get("accid") == "s"]
    assert len(sharp) == 1 and sharp[0]["accid_ges"] == "s"
    v = voice_page.build()
    data = voice.to_mei(v, title="test")
    assert mei.schema_errors(data) == []
    assert str(voice.minims_total(v)) == "66"           # 26 + 40, as the owner verified
    assert data.count(b"<note ") == 45 and b'notationtype="mensural.white"' in data


def test_gabrieli_staff9_rests_pass_through_pitch_voice_and_mei():
    """Owner review: the rests on staff 9 must survive pitch, voice and MEI, in order."""
    import json
    sys.path.insert(0, str(ROOT / "tools"))
    import pitch_page
    import voice_page
    from lodovico import voice
    path = ROOT / "tests/fixtures/rhythm/gabrieli_c32_verified.json"
    if not path.is_file():
        pytest.skip("verified Gabrieli reading is not in this tree")
    ver = json.loads(path.read_text(encoding="utf-8"))
    want = [e for e in ver["staves"][1]["entries"] if e["kind"] == "rest"]
    names = {"M": "minima", "S": "semibrevis", "Sm": "semiminima", "B": "brevis"}
    assert [names[e["species"]] for e in want] == ["minima", "semibrevis", "semiminima", "semiminima"]
    rep, _ = pitch_page.evaluate()
    got = [i["rest"] for i in rep["staves"][1]["items"] if "rest" in i]
    assert got == [names[e["species"]] for e in want]
    v = voice_page.build()
    ev9 = v["staves"][1]["events"]
    assert [e["dur"] for e in ev9 if e["kind"] == "rest"] == got
    # in the right places: the rests sit between the same notes as in the verified reading
    seq = [("r" if e["kind"] == "rest" else "n") + str(e["minims"]) for e in ev9 if e["kind"] in ("note", "rest")]
    assert seq == [("r" if e["kind"] == "rest" else "n") + e["minims"] for e in ver["staves"][1]["entries"]]
    data = voice.to_mei(v, title="t")
    body = data.split(b'<sb n="9"')[1]
    assert [r for r in __import__("re").findall(rb'<rest dur="(\w+)"', body)] == [g.encode() for g in got]


# --- clef lines from the image (owner's Iubilemus partbooks, 2026-12-01) ------------------

def _staff_img(w=60, h=200):
    import numpy as np
    g = np.full((h, w), 235, np.uint8)
    for ly in LINES:
        g[int(ly), :] = 40
    return g


def _frame_clef(g, x0, x1, line_i, cap=False):
    """A C clef drawn like the 1597 Gardano partbooks: a frame (two thin uprights over the
    staff) with two solid blocks filling the spaces above and below its line; with cap, a dark
    smear just above the top line (what made the old test pick the top line)."""
    g[int(LINES[0] - 0.6 * SP):int(LINES[4]) + 1, x0] = 40
    g[int(LINES[0] - 0.6 * SP):int(LINES[4]) + 1, x1 - 1] = 40
    ly = LINES[line_i]
    g[int(ly - SP) + 1:int(ly + SP), x0:x1] = 40
    if cap:
        g[int(LINES[0] - 0.5 * SP):int(LINES[0] - 0.1 * SP), x0:x1] = 40


def test_c_clef_line_ignores_a_cap_above_the_staff():
    from lodovico.pitch.staffpos import c_clef_line
    g = _staff_img()
    _frame_clef(g, 10, 22, 1, cap=True)              # C4 clef (line 2 from the top)
    box = [10, LINES[0] - 0.6 * SP, 12, LINES[4] - LINES[0] + 0.6 * SP]
    assert c_clef_line(g, box, LINES, SP)[0] == 1
    for li in range(5):
        g = _staff_img()
        _frame_clef(g, 10, 22, li)
        assert c_clef_line(g, box, LINES, SP)[0] == li, li


def test_f_clef_line_read_from_the_image_not_the_box_middle():
    """The F clef's box reaches well below its line (Bassus, Sextus 1597): the line is the one
    with blocks on both sides, as for the C clef."""
    g = _staff_img()
    ly = LINES[1]                                      # F4 clef (bass): line 2 from the top
    g[int(ly - SP) + 1:int(ly + SP), 10:20] = 40       # the square blocks
    g[int(ly - SP) + 1:int(LINES[4] + 2 * SP), 21] = 40  # the long stem down
    box = [10, ly - SP, 12, LINES[4] + 2 * SP - (ly - SP)]   # box middle near the bottom line
    r = read_staff_pitches([{"cls": "clef.F", "box": box}, sym("note.semibrevis", 40, 6)], at, SP, gray=g)
    assert r["clef"]["line"] == 4 and pitches(r) == ["f3"]
    assert not any(f["code"] == "CLEF_UNSURE" for f in r["flags"])


def test_two_equal_candidate_lines_are_unsure():
    from lodovico.pitch.staffpos import c_clef_line
    g = _staff_img()
    g[int(LINES[0]) + 1:int(LINES[3]), 10:22] = 40   # three solid spaces: lines 1 and 2 tie
    box = [10, LINES[0], 12, LINES[4] - LINES[0]]
    assert c_clef_line(g, box, LINES, SP)[0] is None


def test_tiny_clef_is_ignored_and_the_clef_kept():
    """Octavus page 27 staff 3: a sharp read as an F clef (box 1.2 spaces tall) turned every later
    pitch on the staff wrong."""
    syms = [clef_c(4), sym("note.semibrevis", 10, 6), sym("clef.F", 20, 6, h=12), sym("note.semibrevis", 30, 6)]
    r = read_staff_pitches(syms, at, SP)
    assert pitches(r) == ["c4", "c4"]
    assert any(f["code"] == "CLEF_TOO_SMALL" for f in r["flags"])


def test_missed_first_clef_borrowed_from_the_next_staff():
    from lodovico import voice as V
    st1 = {"n": 1, "symbols": [sym("note.semibrevis", 10, 6), sym("note.semibrevis", 20, 4)], "line_ys_at": at, "space": SP}
    st2 = {"n": 2, "symbols": [clef_c(4), sym("note.semibrevis", 10, 6)], "line_ys_at": at, "space": SP}
    v = V.assemble([st1, st2])
    n1 = [(e["pname"], e["oct"]) for e in v["staves"][0]["events"] if e.get("kind") == "note"]
    assert n1 == [("c", 4), ("a", 3)]
    assert any(f["code"] == "CLEF_BORROWED" and f["staff"] == 1 for f in v["flags"])
    # nothing to borrow: no pitches, no crash
    v = V.assemble([st1])
    assert all("pname" not in e for e in v["staves"][0]["events"])


def test_source_accidental_only_for_a_note_just_after_it():
    """Iubilemus Quintus m60: a sharp half a staff earlier (orphaned) was given to e4 because
    'just before' compared list indexes, not reading order or distance."""
    syms = [clef_c(1), sym("note.semibrevis", 300, 6), sym("note.semibrevis", 320, 4), sym("accid.sharp", 20, 6),
            sym("note.semibrevis", 10, 0)]
    r = read_staff_pitches(syms, at, SP)
    assert pitches(r) == ["c4", "b4", "g4"]
    assert any(f["code"] == "ORPHAN_ACCIDENTAL" for f in r["flags"])


def _flat(x, pos):
    f = sym("accid.flat", x, pos, h=8)
    f["box"][1] = 140 - pos * SP / 2 - 0.72 * 8
    return f


def test_g2_signature_b_flat_does_not_flatten_the_next_e():
    """G clef on the second line, one signature flat on B (position 4).

    The following E stays E. A later B is B-flat. A sharp before that B raises
    it to B-natural. Stepping the same note down from F gives F, E, D, C, B-flat.
    """
    clef = {"cls": "clef.G", "box": [0, 90, 16, 30], "user_pos": 2}
    flat = {"cls": "accid.flat", "box": [16, 80, 10, 22], "user_pos": 4, "id": "sig"}

    def note(x, pos):
        y = 140 - pos * SP / 2
        return {"cls": "note.semibrevis", "box": [x, y - 4, 8, 8], "user_pos": pos}

    r = read_staff_pitches([clef, flat, note(40, 7), note(60, 4)], at, SP)
    assert pitches(r) == ["e5", "b4f"]
    assert r["signature"]

    sharp = {"cls": "accid.sharp", "box": [50, 80, 10, 16], "user_pos": 4, "id": "sh"}
    r = read_staff_pitches([clef, flat, note(36, 7), sharp, note(70, 4)], at, SP)
    assert pitches(r) == ["e5", "b4"]

    stepped = []
    for pos in (8, 7, 6, 5, 4):
        one = read_staff_pitches([clef, flat, note(40, pos)], at, SP)
        stepped.append(pitches(one)[0])
    assert stepped == ["f5", "e5", "d5", "c5", "b4f"]


def test_owner_can_mark_staff_start_e_flat_as_not_key_signature():
    """G2, signature B-flat, then a flat on E before the first note.

    Automatically the E-flat is the next signature flat, so every E on the
    staff is E-flat. Marked not a key signature, it flats only the E that
    follows it; a later E after another pitch stays natural. B stays B-flat.
    """
    clef = {"cls": "clef.G", "box": [0, 90, 16, 30], "user_pos": 2}
    bflat = {"cls": "accid.flat", "box": [16, 80, 10, 22], "user_pos": 4, "id": "sigb"}
    eflat = {"cls": "accid.flat", "box": [28, 70, 10, 22], "user_pos": 7, "id": "srce"}

    def note(x, pos):
        y = 140 - pos * SP / 2
        return {"cls": "note.semibrevis", "box": [x, y - 4, 8, 8], "user_pos": pos}

    notes = [note(40, 7), note(60, 4), note(80, 7)]
    auto = read_staff_pitches([clef, bflat, eflat, *notes], at, SP)
    assert pitches(auto) == ["e5f", "b4f", "e5f"]
    assert [i.get("role") for i in auto["items"] if i.get("cls") == "accid.flat"] == ["signature", "signature"]

    eflat = {**eflat, "user_key_signature": False}
    r = read_staff_pitches([clef, bflat, eflat, *notes], at, SP)
    assert pitches(r) == ["e5f", "b4f", "e5"]
    assert [i.get("role") for i in r["items"] if i.get("cls") == "accid.flat"] == ["signature", "source"]
    # B-flat is still the signature; the E-flat is not in it.
    assert any(v == "f" for v in r["signature"].values())
    assert all(k % 7 != 2 for k in r["signature"])          # 2 is the letter E


def test_owner_can_mark_an_accidental_as_key_signature():
    """A sharp that sits on the next note is normally a source accidental.
    Marked as a key signature, that letter stays sharp along the staff,
    including a later note of the same letter after the pitch has changed.
    """
    clef = {"cls": "clef.C", "box": [0, 100, 14, 30], "user_pos": 0}
    sharp = {"cls": "accid.sharp", "box": [16, 80, 10, 16], "user_pos": 7, "id": "sh"}

    def note(x, pos):
        y = 140 - pos * SP / 2
        return {"cls": "note.semibrevis", "box": [x, y - 4, 8, 8], "user_pos": pos}

    notes = [note(28, 7), note(48, 0), note(68, 7)]
    auto = read_staff_pitches([clef, sharp, *notes], at, SP)
    assert pitches(auto) == ["c5s", "c4", "c5"]
    assert [i.get("role") for i in auto["items"] if i.get("cls") == "accid.sharp"] == ["source"]

    sharp = {**sharp, "user_key_signature": True}
    r = read_staff_pitches([clef, sharp, *notes], at, SP)
    # A signature sharp holds for that letter in every octave.
    assert pitches(r) == ["c5s", "c4s", "c5s"]
    assert [i.get("role") for i in r["items"] if i.get("cls") == "accid.sharp"] == ["signature"]
    assert r["signature"]


def test_misread_signature_flat_does_not_flatten_the_next_note():
    """A staff-start flat read on D is not a one-flat signature. It is flagged,
    and it must not act as a local accidental on the E or the B."""
    clef = {"cls": "clef.G", "box": [0, 90, 16, 30], "user_pos": 2}
    flat = {"cls": "accid.flat", "box": [16, 70, 10, 22], "user_pos": 6, "id": "sig"}
    e = {"cls": "note.semibrevis", "box": [40, 100, 8, 8], "user_pos": 7}
    b = {"cls": "note.semibrevis", "box": [60, 116, 8, 8], "user_pos": 4}
    r = read_staff_pitches([clef, flat, e, b], at, SP)
    assert r["signature"] == {}
    assert pitches(r) == ["e5", "b4"]
    assert any(f["code"] == "SIGNATURE_UNLIKELY" for f in r["flags"])
    assert [i.get("role") for i in r["items"] if i.get("cls") == "accid.flat"] == ["unlikely"]


def test_flat_bowl_is_read_from_the_ink_when_the_box_sits_high():
    """A detector box can sit high on the stem. The bowl, not a fraction of the
    box, names the staff step."""
    import numpy as np
    from PIL import Image, ImageDraw, ImageFont
    from pathlib import Path
    font = ImageFont.truetype(str(Path(__file__).resolve().parents[1] / "tools/symbols/assets/Bravura.otf"), 36)
    canvas = np.full((180, 120), 250, np.uint8)
    for ly in LINES:
        canvas[int(ly), :] = 40
    tmp = Image.new("L", (80, 80), 255)
    ImageDraw.Draw(tmp).text((10, 60), chr(0xE9E0), font=font, fill=0, anchor="ls")
    glyph = np.asarray(tmp)
    ys, xs = np.where(glyph < 200)
    glyph = glyph[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    # Place the bowl on B under a G clef on the second line: position 4, y = 120.
    bowl_rows = [r for r in range(glyph.shape[0])
                 if (glyph[r] < 200).any() and np.where(glyph[r] < 200)[0][-1] >= glyph.shape[1] * 0.4]
    bowl_c = (bowl_rows[0] + bowl_rows[-1]) / 2
    top = int(round(120 - bowl_c))
    left = 40
    for r in range(glyph.shape[0]):
        for c in range(glyph.shape[1]):
            if glyph[r, c] < 200:
                canvas[top + r, left + c] = min(int(canvas[top + r, left + c]), int(glyph[r, c]))
    # The box starts well above the bowl, as a loose detection can.
    box = [left - 2, top - 12, glyph.shape[1] + 6, glyph.shape[0] + 8]
    clef = {"cls": "clef.G", "box": [4, 90, 16, 30], "user_pos": 2}
    flat = {"cls": "accid.flat", "box": box, "id": "sig"}
    note = {"cls": "note.semibrevis", "box": [80, 116, 8, 8], "user_pos": 4}
    r = read_staff_pitches([clef, flat, note], at, SP, gray=canvas)
    flat_it = next(i for i in r["items"] if i.get("cls") == "accid.flat")
    assert flat_it["pos"] == 4 and flat_it["role"] == "signature"
    assert pitches(r) == ["b4f"]


def test_signature_flats_out_of_order_are_no_signature():
    """Iubilemus Tenor staff 9: a semiminim at the staff start read as a flat on a made every a an
    a-flat for two staves. Signature flats come b, e, a...; one out of order is flagged and is
    not treated as a local accidental on the next note."""
    r = read_staff_pitches([clef_c(1), _flat(10, 5), sym("note.semibrevis", 40, 0), sym("note.semibrevis", 60, 5)],
                           at, SP)
    assert r["signature"] == {} and pitches(r) == ["c4", "a4"]
    assert any(f["code"] == "SIGNATURE_UNLIKELY" for f in r["flags"])
    # b then e (in any octave) is a signature; a repeated b in another octave too
    r = read_staff_pitches([clef_c(1), _flat(10, 6), _flat(16, 2), _flat(22, -1), sym("note.semibrevis", 40, 5),
                            sym("note.semibrevis", 60, 2)], at, SP)
    assert len(r["signature"]) == 3 and pitches(r) == ["a4", "e4f"]
    assert not any(f["code"] == "SIGNATURE_UNLIKELY" for f in r["flags"])


def _notes(syms, **kw):
    return [sym("note.semibrevis", 20 + i * 20, p, **kw) for i, p in enumerate(syms)]


def test_accidental_holds_for_the_same_pitch_until_the_pitch_changes():
    """Sharp, then F F F F, G, F: four F-sharps, G, then F natural."""
    syms = [clef_c(1), sym("accid.sharp", 12, 3, id="sh"),
            *_notes([3, 3, 3, 3, 4, 3])]
    for i, s in enumerate(syms[2:], start=2):
        s["box"][0] = 30 + (i - 2) * 22
    r = read_staff_pitches(syms, at, SP)
    assert pitches(r) == ["f4s", "f4s", "f4s", "f4s", "g4", "f4"]
    notes = [i for i in r["items"] if "pname" in i]
    assert notes[0]["accid"] == "s" and notes[1]["accid"] is None and notes[1]["accid_from"] == "sh"
    assert notes[5]["accid"] is None and "accid_from" not in notes[5]


def test_rest_ends_an_accidental_and_an_emendation_can_extend_or_supply_it():
    """A rest ends the run. A note marked as an emendation can carry it on.
    An emendation accidental supplies one the source does not print."""
    base = [clef_c(1), sym("accid.sharp", 12, 3, id="sh"), sym("note.minima", 30, 3),
            sym("rest.minima", 50, 4), sym("note.minima", 70, 3)]
    assert pitches(read_staff_pitches(base, at, SP)) == ["f4s", "f4"]
    extended = [dict(s) for s in base]
    extended[-1] = dict(base[-1], intent="emendation")
    r = read_staff_pitches(extended, at, SP)
    assert pitches(r) == ["f4s", "f4s"]
    second = [i for i in r["items"] if "pname" in i][1]
    assert second["accid"] is None and second["extended"] is True and second["accid_from"] == "sh"
    # a rest with nothing after leaves the accidental suspended, not still active
    held = read_staff_pitches(base[:-1], at, SP)
    assert held["active"] is None and held["suspended"]["accid"] == "s" and held["suspended"]["d"]
    # the editor supplies a sharp the print does not have
    supplied = sym("accid.sharp", 12, 3, id="ed")
    supplied["intent"] = "emendation"
    r = read_staff_pitches([clef_c(1), supplied, sym("note.minima", 30, 3), sym("note.minima", 50, 3)], at, SP)
    notes = [i for i in r["items"] if "pname" in i]
    assert pitches(r) == ["f4s", "f4s"]
    assert notes[0]["accid"] is None and notes[0]["editorial"] is True and notes[0]["accid_ges"] == "s"
    assert notes[1]["accid"] is None and notes[1]["accid_from"] == "ed"


def test_accidental_persists_across_a_staff_break():
    """A custos, or the end of the staff, does not cancel the accidental."""
    from lodovico import voice as V
    first = [clef_c(1), sym("accid.sharp", 12, 3, id="sh"), sym("note.minima", 30, 3), sym("custos", 55, 3)]
    second = [sym("note.minima", 10, 3), sym("note.minima", 30, 4), sym("note.minima", 50, 3)]
    r1 = read_staff_pitches(first, at, SP)
    r2 = read_staff_pitches(second, at, SP, clef=r1["clef"], signature=r1["signature"], active=r1["active"])
    assert pitches(r1) == ["f4s"] and pitches(r2) == ["f4s", "g4", "f4"]
    v = V.assemble([
        {"n": 1, "symbols": first, "line_ys_at": at, "space": SP},
        {"n": 2, "symbols": second, "line_ys_at": at, "space": SP},
    ])
    notes = [e for s in v["staves"] for e in s["events"] if e["kind"] == "note"]
    assert [(e["pname"], e.get("accid_ges")) for e in notes] == [("f", "s"), ("f", "s"), ("g", None), ("f", None)]
    # a rest at the end of the line does end it, on the next staff too
    rested = [clef_c(1), sym("accid.sharp", 12, 3, id="sh"), sym("note.minima", 30, 3), sym("rest.minima", 50, 4)]
    r1 = read_staff_pitches(rested, at, SP)
    r2 = read_staff_pitches([sym("note.minima", 10, 3)], at, SP, clef=r1["clef"], signature=r1["signature"],
                            active=r1["active"], suspended=r1["suspended"])
    assert pitches(r2) == ["f4"]
    carried = sym("note.minima", 10, 3)
    carried["intent"] = "emendation"
    r2 = read_staff_pitches([carried], at, SP, clef=r1["clef"], signature=r1["signature"],
                            active=r1["active"], suspended=r1["suspended"])
    assert pitches(r2) == ["f4s"]


def test_natural_cancels_an_accidental():
    """A natural cancels a sharp, and the notes repeated after it stay natural.
    The same natural cancels a signature flat, until the pitch changes."""
    syms = [clef_c(1), sym("accid.sharp", 12, 3, id="sh"), sym("note.minima", 30, 3),
            sym("accid.natural", 48, 3, id="na"), sym("note.minima", 66, 3), sym("note.minima", 86, 3)]
    r = read_staff_pitches(syms, at, SP)
    notes = [i for i in r["items"] if "pname" in i]
    assert pitches(r) == ["f4s", "f4", "f4"]
    assert notes[1]["accid"] == "n" and notes[2]["accid"] is None and notes[2]["accid_from"] == "na"
    sig = [clef_c(1), _flat(10, 6), sym("note.semibrevis", 30, 0),
           sym("accid.natural", 48, 6, id="na"), sym("note.semibrevis", 66, 6),
           sym("note.semibrevis", 86, 6), sym("note.semibrevis", 106, 0), sym("note.semibrevis", 126, 6)]
    r = read_staff_pitches(sig, at, SP)
    assert pitches(r) == ["c4", "b4", "b4", "c4", "b4f"]


def test_sharp_and_flat_move_the_signature_by_one_semitone():
    """Three flats (B, E, A): a sharp before A sounds A natural, not A sharp.
    A flat on a signature sharp sounds natural, one semitone lower."""
    from lodovico import voice as V
    from lodovico.editions.write_mscz import write_mscx
    syms = [clef_c(1), _flat(8, 6), _flat(16, 2), _flat(24, 5),
            sym("note.semibrevis", 46, 0),
            sym("accid.sharp", 64, 5, id="sh"),
            sym("note.semibrevis", 82, 5), sym("note.semibrevis", 102, 5),
            sym("note.semibrevis", 122, 4), sym("note.semibrevis", 142, 5)]
    r = read_staff_pitches(syms, at, SP)
    assert pitches(r) == ["c4", "a4", "a4", "g4", "a4f"]
    altered = [i for i in r["items"] if "pname" in i][1]
    assert altered["accid"] == "s" and altered["accid_ges"] is None
    v = V.assemble([{"n": 1, "symbols": syms, "line_ys_at": at, "space": SP}])
    xml, _ = write_mscx(v)
    text = xml.decode() if isinstance(xml, bytes) else xml
    # A4 natural is midi 69. A sharp would be 70.
    assert text.count("<pitch>69</pitch>") == 2 and "<pitch>70</pitch>" not in text
    assert '<subtype>accidentalSharp</subtype>' in text
    data = V.to_mei(v, title="sig")
    assert b'accid="s"' in data and b'accid.ges="n"' in data
    sharp_sig = [clef_c(1), sym("accid.sharp", 10, 3), sym("note.semibrevis", 80, 3),
                 sym("accid.flat", 100, 3, id="fl"), sym("note.semibrevis", 120, 3)]
    r = read_staff_pitches(sharp_sig, at, SP)
    assert r["signature"] and pitches(r) == ["f4s", "f4"]
    assert [i for i in r["items"] if "pname" in i][1]["accid"] == "f"


def test_smudged_clef_keeps_the_line_of_the_clef_before():
    """Iubilemus Quintus page 27 staff 5: a smudge filling the space above a C3 clef's top block made
    line 2 score a little higher than line 3 (C4 for C3, 23 pitches a third low). With the same
    clef on line 3 on the staff before, a close second line 3 is kept; a clear change is not."""
    from lodovico.pitch.staffpos import c_clef_line
    g = _staff_img()
    _frame_clef(g, 10, 22, 2)                                    # C3
    g[int(LINES[0]) + 2:int(LINES[1]) - 1, 10:22] = 40           # the smudge in the top space
    g[int(LINES[2]) + 2:int(LINES[3]) - 1, 15:16] = 235        # the lower block printed faint
    box = [10, LINES[0] - 0.6 * SP, 12, LINES[4] - LINES[0] + 0.6 * SP]
    li, _ = c_clef_line(g, box, LINES, SP)
    assert li == 1                                               # alone, it reads C4
    li, why = c_clef_line(g, box, LINES, SP, prefer=2)
    assert li == 2 and "staff before" in why
    # a clef really changing (its new line clearly best) is read as written
    g = _staff_img()
    _frame_clef(g, 10, 22, 1)
    assert c_clef_line(g, box, LINES, SP, prefer=3)[0] == 1
    # through read_staff_pitches: the clef carried in is the preference
    g = _staff_img()
    _frame_clef(g, 10, 22, 2)
    g[int(LINES[0]) + 2:int(LINES[1]) - 1, 10:22] = 40
    g[int(LINES[2]) + 2:int(LINES[3]) - 1, 15:16] = 235
    c3 = {"shape": "C", "pos": 4, "line": 3}
    r = read_staff_pitches([{"cls": "clef.C", "box": box}], at, SP, gray=g, clef=c3)
    assert r["clef"]["line"] == 3
