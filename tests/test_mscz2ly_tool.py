"""tools/mscz2ly.py: the experimental stopgap that turns a MuseScore export into LilyPond."""
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import mscz2ly as M  # noqa: E402

BS = chr(92)


def note(pitch, tpc, dur, dots=0):
    d = f"<dots>{dots}</dots>" if dots else ""
    return (f"<Chord><durationType>{dur}</durationType>{d}<Note><pitch>{pitch}</pitch>"
            f"<tpc>{tpc}</tpc></Note></Chord>")


def rest(dur):
    return f"<Rest><durationType>{dur}</durationType></Rest>"


CLEF = "<Clef><concertClefType>C3</concertClefType></Clef>"
# A tiny made-up score: two longa rests and some notes, then a repeated clef (a new staff line).
SCORE = (
    '<museScore version="3.02"><Score><Staff id="1">'
    f'<Measure><voice>{CLEF}<TimeSig><sigN>2</sigN><sigD>1</sigD></TimeSig>'
    f'{rest("long")}{rest("long")}{note(67, 15, "whole")}{note(66, 20, "half")}</voice></Measure>'
    f'<Measure><voice>{note(57, 17, "half", dots=1)}{CLEF}{note(64, 18, "breve")}</voice></Measure>'
    "</Staff></Score></museScore>"
)


def write_mscz(path: Path, xml: str) -> Path:
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("META-INF/container.xml", "<container/>")
        z.writestr("score.mscx", xml)
    return path


def music(text: str) -> str:
    """The music inside the braces, without the '% staff N' comments, as one line."""
    body = text.split(chr(10) + "{" + chr(10), 1)[1]
    return " ".join(w for line in body.splitlines() if not line.lstrip().startswith("%") for w in line.split())


def test_pitches_values_and_staff_break(tmp_path):
    src = write_mscz(tmp_path / "s.mscz", SCORE)
    assert M.main([str(src), "-o", str(tmp_path / "s.ly")]) == 0
    text = (tmp_path / "s.ly").read_text()
    assert "Experimental stopgap" in text and "custodes" in text
    assert music(text) == " ".join([
        BS + 'clef "petrucci-c3"', BS + "once", BS + "override Staff.TimeSignature.style = #'mensural",
        BS + "time 2/1", "r" + BS + "longa", "r" + BS + "longa", "g'1", "fis'2", "a2.",
        BS + 'bar "" ' + BS + "break", "e'" + BS + "breve", "}",
    ])


def test_staves_option_picks_a_line(tmp_path):
    src = tmp_path / "s.mscx"
    src.write_text(SCORE)
    assert M.main([str(src), "--staves", "2", "-o", str(tmp_path / "two.ly")]) == 0
    assert music((tmp_path / "two.ly").read_text()) == " ".join([BS + 'clef "petrucci-c3"', "e'" + BS + "breve", "}"])


def test_dutch_spelling_of_flats():
    assert M.lily_pitch(63, 11) == "es'"     # e-flat 4
    assert M.lily_pitch(68, 10) == "as'"     # a-flat 4
    assert M.lily_pitch(70, 12) == "bes'"    # b-flat 4
    assert M.lily_pitch(48, 14) == "c"       # c3
    assert M.lily_pitch(61, 21) == "cis'"


def test_bad_input_gives_a_plain_message(tmp_path, capsys):
    assert M.main([str(tmp_path / "missing.mscz")]) == 1
    junk = tmp_path / "junk.mscx"
    junk.write_text("not xml at all")
    assert M.main([str(junk), "-o", str(tmp_path / "o.ly")]) == 1
    bad = tmp_path / "bad.mscz"
    bad.write_bytes(b"PK" + bytes([3, 4]) + b"garbage")
    assert M.main([str(bad), "-o", str(tmp_path / "o.ly")]) == 1
    src = write_mscz(tmp_path / "s.mscz", SCORE)
    assert M.main([str(src), "--staves", "5-6", "-o", str(tmp_path / "o.ly")]) == 1
    assert M.main([str(src), "--staves", "x", "-o", str(tmp_path / "o.ly")]) == 1
    assert M.main([str(src), "-o", str(src)]) == 1
    err = capsys.readouterr().err
    assert "Traceback" not in err and err.count("mscz2ly:") == 6
    assert not (tmp_path / "o.ly").exists()
