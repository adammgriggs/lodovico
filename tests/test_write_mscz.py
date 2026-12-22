"""MuseScore 3 .mscz export: format, round trip through our importer, graceful errors."""
import io
import zipfile
from fractions import Fraction as Fr
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

from lodovico import errors as E
from lodovico.editions.mscx import read_mscx, read_mscz
from lodovico.editions.write_mscz import (MSCX_VERSION, PROGRAM_VERSION, pack_mscz, write_mscx,
                                         write_mscz)


def _voice(events, *, title="Test", signature=None, mensur="C", extra_staves=None):
    st = {"n": 1, "events": events, "signature": signature or {}}
    return {"staves": [st] + (extra_staves or []), "flags": [], "mensuration": {"sign": mensur},
            "profile": "late16", "title": title}


def _note(dur, pname, oct_, *, accid=None, accid_ges=None, minims=None, **kw):
    ev = {"kind": "note", "dur": dur, "pname": pname, "oct": oct_}
    if accid:
        ev["accid"] = accid
    if accid_ges:
        ev["accid_ges"] = accid_ges
    if minims is not None:
        ev["minims"] = minims
    ev.update(kw)
    return ev


def _rest(dur, minims=None):
    ev = {"kind": "rest", "dur": dur}
    if minims is not None:
        ev["minims"] = minims
    return ev


def _clef(shape="C", line=3):
    return {"kind": "clef", "shape": shape, "line": line}


# ---------------------------------------------------------------------- format

def test_mscx_is_musescore_3_02():
    v = _voice([_clef(), _note("minima", "c", 4, minims=1), _rest("minima", 1)])
    data, _ = write_mscx(v, title="Hello")
    root = ET.fromstring(data)
    assert root.tag == "museScore" and root.get("version") == MSCX_VERSION == "3.02"
    assert root.findtext("programVersion") == PROGRAM_VERSION == "3.6.2"
    assert b'<?xml version="1.0" encoding="UTF-8"?>' in data
    assert root.find("Score/Staff") is not None


def test_mscz_zip_layout(tmp_path):
    v = _voice([_clef(), _note("semibrevis", "g", 3, minims=2)])
    out = write_mscz(v, tmp_path / "song.mscz", title="Song", label="Cantus")
    assert Path(out.path).is_file() and out.notes == 1
    with zipfile.ZipFile(out.path) as z:
        names = z.namelist()
        assert "META-INF/container.xml" in names and "score.mscx" in names
        root = ET.fromstring(z.read("META-INF/container.xml"))
        assert root.find("rootfiles/rootfile").get("full-path") == "score.mscx"
        assert b'version="3.02"' in z.read("score.mscx")


def test_never_overwrites(tmp_path):
    v = _voice([_clef(), _note("minima", "c", 4, minims=1)])
    p = write_mscz(v, tmp_path / "x.mscz").path
    with pytest.raises(E.UsageError, match="already exists"):
        write_mscz(v, p)


# ---------------------------------------------------------------------- musical content / round trip

def test_round_trip_notes_rests_clef_time_key(tmp_path):
    events = [
        _clef("C", 3),
        {"kind": "mensur", "sign": "C|"},
        _note("brevis", "d", 4, minims=4),
        _note("semibrevis", "e", 4, minims=2),
        _note("minima", "f", 4, accid="s", accid_ges="s", minims=1),
        _rest("minima", 1),
        _note("semiminima", "g", 4, minims=Fr(1, 2)),
        _note("minima", "b", 3, accid="f", accid_ges="f", minims=1),
        _note("longa", "c", 4, minims=8),
    ]
    v = _voice(events, signature={"6": "f"}, mensur="C|")   # b-flat (diatonic step 6 = B)
    out = write_mscz(v, tmp_path / "rt.mscz", title="Round trip", label="Altus")
    ed = read_mscz(Path(out.path).read_bytes())
    assert ed.fmt.startswith("mscz/mscx-3.02")
    assert ed.title == "Round trip"
    st = next(iter(ed.staves.values()))
    assert st["clefs"][0]["type"] == "C3"
    assert st["timesigs"][0]["n"] == "2" and st["timesigs"][0]["d"] == "1"
    evs = st["events"]
    # breve, semibreve, minima F#, rest, semiminim, minima Bb, longa
    kinds = [e.kind for e in evs]
    assert kinds == ["note", "note", "note", "rest", "note", "note", "note"]
    durs = [e.dur for e in evs]
    assert durs == [Fr(2), Fr(1), Fr(1, 2), Fr(1, 2), Fr(1, 4), Fr(1, 2), Fr(4)]
    # sounding pitches: D4=62, E4=64, F#4=66, G4=67, Bb3=58, C4=60
    midis = [e.pitch for e in evs if e.kind == "note"]
    assert midis == [62, 64, 66, 67, 58, 60]
    assert evs[2].accid == "s" and evs[5].accid == "f"
    # longs and breves kept as one event, not split into tied wholes
    assert evs[0].dur == Fr(2) and evs[-1].dur == Fr(4)
    assert not evs[0].tie_next and not evs[-1].tie_prev


def test_dotted_minima_round_trip(tmp_path):
    v = _voice([_clef(), _note("minima", "a", 3, minims=Fr(3, 2)), _rest("semiminima", Fr(1, 2))])
    ed = read_mscz(Path(write_mscz(v, tmp_path / "dot.mscz").path).read_bytes())
    evs = next(iter(ed.staves.values()))["events"]
    assert evs[0].dur == Fr(3, 4) and evs[1].dur == Fr(1, 4)   # dotted half + quarter, in wholes


def test_g_and_f_clefs(tmp_path):
    for shape, line, typ in (("G", 2, "G"), ("F", 4, "F"), ("C", 4, "C4"), ("C", 1, "C1")):
        v = _voice([_clef(shape, line), _note("minima", "c", 4, minims=1)])
        ed = read_mscz(Path(write_mscz(v, tmp_path / f"{typ}.mscz").path).read_bytes())
        assert next(iter(ed.staves.values()))["clefs"][0]["type"] == typ


def test_clef_change_mid_voice(tmp_path):
    v = _voice([
        _clef("C", 1),
        _note("semibrevis", "c", 5, minims=2),
        _clef("C", 3),
        _note("semibrevis", "c", 4, minims=2),
    ])
    ed = read_mscz(Path(write_mscz(v, tmp_path / "ch.mscz").path).read_bytes())
    clefs = next(iter(ed.staves.values()))["clefs"]
    assert [c["type"] for c in clefs] == ["C1", "C3"]


def test_key_signature_flats_and_sharps():
    # two flats (B, E): accidental -2
    v = _voice([_clef(), _note("minima", "b", 3, accid_ges="f", minims=1)],
               signature={"6": "f", "2": "f"})
    data, _ = write_mscx(v)
    assert b"<accidental>-2</accidental>" in data
    v2 = _voice([_clef(), _note("minima", "f", 4, accid_ges="s", minims=1)],
                signature={"3": "s"})  # F sharp (diatonic 3 = F? c=0 d=1 e=2 f=3)
    data2, _ = write_mscx(v2)
    assert b"<accidental>1</accidental>" in data2


def test_xml_specials_in_title_do_not_break_file(tmp_path):
    v = _voice([_clef(), _note("minima", "c", 4, minims=1)])
    out = write_mscz(v, tmp_path / "q.mscz", title='A & B <C> "D"')
    ed = read_mscz(Path(out.path).read_bytes())
    assert "A & B <C>" in ed.title or "A & B" in ed.title


def test_time_signature_from_mensuration():
    v = _voice([_clef(), {"kind": "mensur", "sign": "O"}, _note("semibrevis", "c", 4, minims=2)])
    data, _ = write_mscx(v)
    # 3/1 for tempus perfectum
    assert b"<sigN>3</sigN>" in data and b"<sigD>1</sigD>" in data


# ---------------------------------------------------------------------- errors and limits

def test_empty_or_unreadable_voice():
    with pytest.raises(E.UsageError, match="no voice"):
        write_mscx({})
    with pytest.raises(E.UsageError, match="no notes or rests"):
        write_mscx(_voice([_clef()]))


def test_note_without_pitch_becomes_rest_and_is_reported(tmp_path):
    v = _voice([_clef(), {"kind": "note", "dur": "minima", "minims": 1}, _note("minima", "c", 4, minims=1)])
    out = write_mscz(v, tmp_path / "np.mscz")
    assert out.warnings and "no pitch" in out.warnings[0]
    evs = next(iter(read_mscz(Path(out.path).read_bytes()).staves.values()))["events"]
    assert evs[0].kind == "rest" and evs[1].kind == "note"


def test_custos_and_dots_are_left_out_of_the_score(tmp_path):
    v = _voice([
        _clef(),
        _note("minima", "c", 4, minims=Fr(3, 2)),
        {"kind": "dot"},
        {"kind": "custos", "pname": "d", "oct": 4},
    ])
    out = write_mscz(v, tmp_path / "c.mscz")
    evs = next(iter(read_mscz(Path(out.path).read_bytes()).staves.values()))["events"]
    assert len(evs) == 1 and evs[0].dur == Fr(3, 4)


def test_unknown_duration_is_plain_error():
    with pytest.raises(E.UsageError, match="duration"):
        write_mscx(_voice([_clef(), {"kind": "note", "pname": "c", "oct": 4}]))  # no dur, no minims


def test_corrections_are_the_pitches_written(tmp_path):
    """A reading already carries the person's staff-position and heeded corrections;
    the file must use those sounding pitches, not a pre-correction guess."""
    # the person moved a note to A3 and marked a source flat heeded (sounding Ab)
    v = _voice([
        _clef("C", 4),
        _note("minima", "a", 3, accid="f", accid_ges="f", minims=1),
        _note("minima", "g", 3, minims=1),
    ])
    evs = next(iter(read_mscz(Path(write_mscz(v, tmp_path / "corr.mscz").path).read_bytes())
                    .staves.values()))["events"]
    assert evs[0].pitch == 56 and evs[0].accid == "f"   # Ab3
    assert evs[1].pitch == 55                            # G3


def _dots_and_rests(data: bytes):
    root = ET.fromstring(data)
    chords, rests = [], []
    for el in root.iter():
        if el.tag == "Chord":
            chords.append((el.findtext("durationType"), el.findtext("dots")))
        elif el.tag == "Rest":
            rests.append((el.findtext("durationType"), el.findtext("dots")))
    return chords, rests


def test_an_addition_dot_is_a_dotted_note_and_not_a_rest():
    """A wide note box used to sort its centre to the right of the dot, so the
    dot was not added and the time after it shifted. The dot belongs to the
    note that starts before it, and the file holds one dotted note."""
    from lodovico.voice import assemble
    def lines(_x):
        return [100 + i * 20 for i in range(5)]
    # the note starts at x=120 (centre 155). The dot's centre is 154, so a
    # centre-only order would put the dot first and then drop its time.
    syms = [
        {"cls": "clef.C", "box": [20, 140, 28, 70], "id": "c", "user_pos": 0},
        {"cls": "mensur.C.slash", "box": [70, 150, 28, 40], "id": "m"},
        {"cls": "note.minima", "box": [120, 120, 70, 80], "id": "n", "user_pos": 4},
        {"cls": "dot", "box": [150, 168, 8, 8], "id": "d"},
        {"cls": "note.semibrevis", "box": [210, 160, 22, 20], "id": "n2", "user_pos": 4},
    ]
    voice = assemble([{"n": 1, "symbols": syms, "line_ys_at": lines, "space": 20}])
    note = next(e for s in voice["staves"] for e in s["events"] if e.get("kind") == "note" and e.get("dur") == "minima")
    assert note["minims"] == Fr(3, 2)
    data, rep = write_mscx(voice, title="Dotted", label="Canto", composer="A Composer")
    chords, rests = _dots_and_rests(data)
    assert ("half", "1") in chords
    assert rests == []
    assert rep.rests == 0 and rep.notes == 2
    root = ET.fromstring(data)
    assert root.find(".//metaTag[@name='composer']").text == "A Composer"
    assert root.find(".//metaTag[@name='workTitle']").text == "Dotted"
    assert "Canto" in root.findtext(".//trackName")


def test_a_division_dot_adds_no_time_and_no_rest():
    """Triple time: a dot the rhythm engine did not lengthen is a dot of division.
    It is not written as a dotted note, and it is not written as a rest."""
    v = _voice([
        _clef("C", 1),
        {"kind": "mensur", "sign": "O"},
        _note("semibrevis", "c", 4, minims=2),
        {"kind": "dot"},
        _note("semibrevis", "d", 4, minims=2),
    ], mensur="O")
    data, rep = write_mscx(v)
    chords, rests = _dots_and_rests(data)
    assert chords == [("whole", None), ("whole", None)]
    assert rests == []
    assert rep.notes == 2 and rep.rests == 0


def test_a_dot_already_in_the_length_is_not_doubled():
    v = _voice([
        _clef(),
        _note("minima", "c", 4, minims=Fr(3, 2)),
        {"kind": "dot"},
        _note("semiminima", "d", 4, minims=Fr(1, 2)),
    ])
    chords, rests = _dots_and_rests(write_mscx(v)[0])
    assert chords == [("half", "1"), ("quarter", None)]
    assert rests == []


def test_cli_export_mscz_plain_errors(tmp_path):
    import os, subprocess, sys
    def run(*a):
        return subprocess.run([sys.executable, "-m", "lodovico", *map(str, a)], capture_output=True, text=True,
                              env={**os.environ})
    r = run("export-mscz", tmp_path / "nope", tmp_path / "x.mscz")
    assert r.returncode != 0 and "No Lodovico project" in r.stderr + r.stdout
    from lodovico.project import Project
    Project.create(tmp_path / "p", title="Empty")
    r = run("export-mscz", tmp_path / "p", tmp_path / "x.mscz")
    assert r.returncode != 0 and "no pages" in (r.stderr + r.stdout).lower()
    r = run("export-mscz", "-h")
    assert r.returncode == 0 and "MuseScore 3.02" in r.stdout


@pytest.mark.live
def test_musescore_3_opens_the_file(tmp_path):
    """Open the exported file in MuseScore 3.6.2 headless and convert it to PDF (skipped unless
    LODOVICO_MSCORE points at a MuseScore 3 binary, e.g. the 3.6.2 AppImage or its extracted AppRun)."""
    import os, shutil, subprocess
    bin = os.environ.get("LODOVICO_MSCORE") or ""
    if not bin or not Path(bin).exists():
        pytest.skip("Set LODOVICO_MSCORE to a MuseScore 3.6.2 binary to run this check.")
    v = _voice([
        _clef("C", 3),
        _note("brevis", "d", 4, minims=4),
        _note("minima", "f", 4, accid="s", accid_ges="s", minims=1),
        _rest("minima", 1),
        _note("longa", "c", 4, minims=8),
    ], signature={"6": "f"})
    src = tmp_path / "in.mscz"
    write_mscz(v, src, title="MuseScore 3 check")
    pdf = tmp_path / "out.pdf"
    env = {**os.environ, "QT_QPA_PLATFORM": os.environ.get("QT_QPA_PLATFORM", "xcb")}
    r = subprocess.run([bin, "-o", str(pdf), str(src)], capture_output=True, text=True, timeout=90, env=env)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "success" in (r.stdout + r.stderr).lower() or pdf.is_file()
    assert pdf.is_file() and pdf.stat().st_size > 1000
