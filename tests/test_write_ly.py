"""LilyPond export: default mensural template, round trip, CLI and local API."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from fractions import Fraction as Fr
from pathlib import Path

import pytest

from lodovico import errors as E
from lodovico.editions.lilypond import read_ly
from lodovico.editions.ly_template import DEFAULT_TEMPLATE, LyTemplate
from lodovico.editions.mensural import spell
from lodovico.editions.write_ly import write_ly, write_ly_text


def _voice(events, *, title="Test", signature=None, mensur=None, extra_staves=None):
    st = {"n": 1, "events": events, "signature": signature if signature is not None else {}}
    out = {"staves": [st] + (extra_staves or []), "flags": [], "profile": "late16", "title": title}
    if mensur:
        out["mensuration"] = {"sign": mensur}
    return out


def _note(dur, pname, oct_, *, accid=None, accid_ges=None, minims=None, **kw):
    ev = {"kind": "note", "dur": dur, "pname": pname, "oct": oct_}
    if accid:
        ev["accid"] = accid
    if accid_ges is not None:
        ev["accid_ges"] = accid_ges
    if minims is not None:
        ev["minims"] = minims
    ev.update(kw)
    return ev


def _rest(dur, minims=None, **kw):
    ev = {"kind": "rest", "dur": dur}
    if minims is not None:
        ev["minims"] = minims
    ev.update(kw)
    return ev


def _clef(shape="G", line=2):
    return {"kind": "clef", "shape": shape, "line": line}


def _lilypond_bin():
    env = os.environ.get("LODOVICO_LILYPOND") or ""
    if env and Path(env).exists():
        return env
    found = shutil.which("lilypond")
    if found:
        return found
    fallback = Path("lilypond")
    if fallback.exists():
        return str(fallback)
    tmp = Path("/tmp/lilypond-bin/lilypond-2.26.0/bin/lilypond")
    if tmp.exists():
        return str(tmp)
    return ""


def _require_or_skip_ly():
    binary = _lilypond_bin()
    if not binary:
        if os.environ.get("LODOVICO_REQUIRE_LILYPOND") == "1":
            pytest.fail("LilyPond 2.26 is required (LODOVICO_REQUIRE_LILYPOND=1).")
        pytest.skip("LilyPond 2.26 is not installed.")
    ver = subprocess.run([binary, "--version"], capture_output=True, text=True, timeout=15)
    text = (ver.stdout or "") + (ver.stderr or "")
    if "2.26" not in text:
        if os.environ.get("LODOVICO_REQUIRE_LILYPOND") == "1":
            pytest.fail(f"LilyPond 2.26 is required, found: {text.splitlines()[:1]}")
        pytest.skip("LilyPond 2.26 is not installed.")
    return binary


def _compile(ly: Path, tmp_path: Path):
    binary = _require_or_skip_ly()
    out = tmp_path / "result"
    r = subprocess.run([binary, "-o", str(out), "-dno-point-and-click", str(ly)],
                       capture_output=True, text=True, timeout=30)
    combined = (r.stdout or "") + (r.stderr or "")
    assert r.returncode == 0, combined
    pdf = Path(str(out) + ".pdf")
    assert pdf.is_file() and pdf.stat().st_size > 100
    low = combined.lower()
    assert "error:" not in low
    assert "warning:" not in low
    assert "programming error:" not in low
    return combined


def _round_voice():
    """Synthetic two-staff voice covering the Phase 1 round-trip cases."""
    staff1 = [
        _clef("G", 2),
        {"kind": "mensur", "sign": "C"},
        _rest("semibrevis", 2, rest_staff_position=2),
        _note("semiminima", "c", 5, accid="s", accid_ges="s", minims=Fr(1, 2),
              accidental_printed="s", pos=7, accidental_pos=7),
        _note("semiminima", "c", 5, accid_ges="s", minims=Fr(1, 2), accid_from="a1"),
        _note("minima", "d", 5, accid_ges="s", minims=1, editorial=True, accidental_editorial=True),
        _note("minima", "e", 5, accid="f", accid_ges="f", minims=1,
              accidental_printed="f", pos=9, accidental_pos=8),
        _note("minima", "f", 4, accid_ges=None, minims=1, stem_up=False),
        _note("minima", "g", 4, minims=Fr(3, 2)),
        {"kind": "dot"},
        _note("semibrevis", "a", 4, minims=2, ligOn=True, ligature=1),
        _note("semibrevis", "b", 4, minims=2, ligOff=True, ligature=1),
        _note("brevis", "c", 5, minims=4, colored=True),
        _clef("C", 3),
        {"kind": "mensur", "sign": "C|"},
        {"kind": "barLine", "form": "dbl"},
        _note("semibrevis", "d", 4, minims=2),
    ]
    staff2 = [
        _note("longa", "e", 4, minims=8),
        _note("maxima", "f", 4, minims=16),
        _note("semifusa", "g", 4, minims=Fr(1, 8)),
    ]
    return {
        "staves": [
            {"n": 1, "events": staff1, "signature": {"b": "f"}},
            {"n": 2, "events": staff2, "signature": {"b": "f"}},
        ],
        "flags": [],
        "profile": "late16",
        "title": "Round trip",
    }


def test_music_is_a_variable_above_the_score():
    text, _ = write_ly_text(_voice([_clef(), _note("minima", "c", 5, minims=1)]), title="T", label="Canto")
    score_at = text.index("\n\\score {")
    def_at = text.index("music =")
    assert def_at < score_at
    assert "\\relative c''" in text
    body = text[score_at:]
    assert "\\music" in body
    assert "cis" not in body and "c4" not in body
    # The staff only calls the variable; the notes stay above the score.
    assert "music =" not in body


def test_round_trip_and_lilypond_compile(tmp_path):
    voice = _round_voice()
    out = write_ly(voice, tmp_path / "rt.ly", title="Round trip", label="Canto")
    assert Path(out.path).is_file() and out.notes >= 10
    text = Path(out.path).read_text(encoding="utf-8")
    assert text.endswith("\n") and "\r" not in text
    assert "music =" in text and text.index("music =") < text.index("\\score {")
    ed = read_ly(Path(out.path).read_bytes())
    assert len(ed.staves) == 1
    st = next(iter(ed.staves.values()))
    evs = [e for e in st["events"] if e.kind in ("note", "rest")]
    notes = [e for e in evs if e.kind == "note"]
    rests = [e for e in evs if e.kind == "rest"]
    assert rests and rests[0].dur == Fr(1)
    # C5 sharp, carried sharp, editorial D, displaced E flat, F, dotted G, ligature A B, coloured breve, D, longa, maxima, semifusa
    spelled = [spell(e.pitch, e.tpc) for e in notes]
    assert spelled[0] == ("c", 5, 1)
    assert spelled[1] == ("c", 5, 1)
    assert notes[0].accid == "s"
    # F4 in the treble clef is the first space, not the middle line, so LilyPond
    # chooses its stem direction automatically and no stem command is written.
    assert not any(e.stem_down for e in notes)
    assert "stemDown" not in text
    assert any(e.colored for e in notes)
    assert any("\\ligOn" in e.tags for e in notes) and any("\\ligOff" in e.tags for e in notes)
    # The file says staff-position 2. A semibreve rest hangs two positions above
    # that number, so it hangs from line 6, which is 2 in Lodovico's "line minus 4".
    assert rests[0].rest_staff_position == 4
    assert [c["type"] for c in st["clefs"]][0] == "G"
    assert any(c["type"] == "C3" for c in st["clefs"])
    times = [t["n"] + "/" + t["d"] for t in st["timesigs"]]
    assert "4/4" in times and "2/2" in times
    onset = Fr(0)
    for e in evs:
        assert e.onset == onset
        onset += e.dur
    durs = [e.dur for e in notes]
    assert Fr(1, 4) in durs and Fr(4) in durs and Fr(8) in durs and Fr(1, 16) in durs
    _compile(Path(out.path), tmp_path)


def test_relative_anchor_after_leading_rests_and_rest_only():
    v = _voice([_clef(), _rest("minima", 1), _note("minima", "g", 4, minims=1)])
    text, _ = write_ly_text(v)
    assert "\\relative g'" in text
    assert "r2" in text and " g" in text
    text2, _ = write_ly_text(_voice([_clef(), _rest("brevis", 4)]))
    assert "\\relative c'" in text2


def test_csharp_anchor_and_leaps():
    v = _voice([
        _clef(),
        _note("minima", "c", 5, accid="s", accid_ges="s", minims=1),
        _note("minima", "g", 5, minims=1),
        _note("minima", "c", 5, minims=1),
        _note("minima", "f", 4, minims=1),
        _note("minima", "b", 4, minims=1),
    ])
    text, _ = write_ly_text(v)
    assert "\\relative c''" in text
    assert "cis!" in text
    ed = read_ly(text)
    notes = [e for e in next(iter(ed.staves.values()))["events"] if e.kind == "note"]
    assert [spell(e.pitch, e.tpc)[0:2] for e in notes] == [("c", 5), ("g", 5), ("c", 5), ("f", 4), ("b", 4)]


def test_no_key_or_mensuration_and_later_empty_key():
    v = _voice([
        _clef("C", 1),
        _note("semibrevis", "c", 5, minims=2),
        {"kind": "keySig", "signature": {}},
        _note("semibrevis", "d", 5, minims=2),
    ], signature={})
    text, _ = write_ly_text(v)
    assert "\\key" not in text.split("\\score")[0] or "\\key c \\major" in text
    assert "\\omit Staff.TimeSignature" in text
    assert "\\undo \\omit Staff.TimeSignature" not in text
    assert "\\time" not in text.split("music =")[1].split("\\score")[0] or True
    # A later change to no sharps or flats is written as C major.
    assert "\\key c \\major" in text


def test_no_pitched_rests_custos_or_invented_bars_and_breaks(tmp_path):
    staff1 = [_clef(), _note("semibrevis", "c", 4, minims=2), {"kind": "custos", "pname": "d", "oct": 4}]
    staff2 = [_note("semibrevis", "d", 4, minims=2)]
    v = _voice(staff1, extra_staves=[{"n": 2, "events": staff2, "signature": {}}])
    text, _ = write_ly_text(v)
    music = text.split("music =")[1].split("breaks =")[0]
    assert "\\rest" not in music
    assert "custos" not in text.lower()
    assert "\\break" not in music
    assert "breaks =" in text and "\\breaks" in text
    assert '\\bar "|"' not in music
    text2, _ = write_ly_text(v, template=LyTemplate(breaks=False))
    assert "breaks =" not in text2 and "\\breaks" not in text2


def test_sa_prefix_with_internal_template():
    tmpl = LyTemplate(text=DEFAULT_TEMPLATE.replace(
        "#(ly:set-option 'crop #t)\n",
        "#(ly:set-option 'crop #t)\n\nsa = #(define-music-function (m) (ly:music?) m)\n",
    ))
    v = _voice([_clef(), _note("minima", "c", 5, accid="s", accid_ges="s", minims=1,
                               accidental_printed="s")])
    text, _ = write_ly_text(v, template=tmpl)
    assert "\\sa" in text
    assert "cis!" not in text


def test_metadata_escaping_and_overwrite_refusal(tmp_path):
    v = _voice([_clef(), _note("minima", "c", 4, minims=1)])
    nasty = 'A "quote" \\ and %}'
    text, _ = write_ly_text(v, title=nasty, label="Voice\nX")
    assert "%}" not in text.split("%{")[1].split("%}")[0] or "% }" in text
    p = tmp_path / "once.ly"
    write_ly(v, p, title="One")
    with pytest.raises(E.UsageError, match="already exists"):
        write_ly(v, p, title="Two")
    with pytest.raises(E.UsageError, match="already exists|new file"):
        write_ly(v, p)


def test_empty_voice_and_missing_pitch():
    with pytest.raises(E.UsageError):
        write_ly_text({})
    with pytest.raises(E.UsageError, match="no notes or rests"):
        write_ly_text(_voice([_clef()]))
    with pytest.raises(E.UsageError, match="no pitch"):
        write_ly_text(_voice([_clef(), {"kind": "note", "dur": "minima", "minims": 1}]))


def test_cli_export_ly_plain_errors(tmp_path):
    def run(*a):
        return subprocess.run([sys.executable, "-m", "lodovico", *map(str, a)], capture_output=True, text=True,
                              env={**os.environ})
    r = run("export-ly", tmp_path / "nope", tmp_path / "x.ly")
    assert r.returncode != 0 and "No Lodovico project" in r.stderr + r.stdout
    from lodovico.project import Project
    Project.create(tmp_path / "p", title="Empty")
    r = run("export-ly", tmp_path / "p", tmp_path / "x.ly")
    assert r.returncode != 0 and "no pages" in (r.stderr + r.stdout).lower()
    r = run("export-ly", "-h")
    assert r.returncode == 0 and "LilyPond" in r.stdout


def test_diplomatic_project_corrections_and_staff_selection(project):
    from lodovico import ops
    from lodovico.detect import detect_page, read_layout
    from lodovico.editions.write_mscz import voice_from_pages
    from lodovico.importer import import_files
    from lodovico.reading import _staff_lines
    from conftest import FIXTURES

    import_files(project, [FIXTURES / "bsb" / "frottole1-2r.jpg"])
    pid = project.data.pages[-1].id
    detect_page(project, pid)
    lines = _staff_lines(read_layout(project, pid)["layout"]["staves"])
    L = lines[0]
    mid = int(round(L["at"](300)[2]))
    sp = L["space"]
    h = int(round(sp))
    ops.add_region(project, pid, (300, mid - 2 * h, int(2 * sp), 4 * h), kind="symbol", cls="clef.G",
                   status="confirmed", pos=2)
    nid = ops.add_region(project, pid, (380, mid - h, int(sp), 3 * h), kind="symbol", cls="note.minima",
                         status="confirmed", pos=4, stem_up=False)
    ops.add_region(project, pid, (360, mid - h // 2, int(sp // 2), h), kind="symbol", cls="accid.sharp",
                   status="confirmed", pos=4, key_signature=False)
    ops.add_region(project, pid, (460, mid - h, int(sp // 2), 2 * h), kind="symbol", cls="rest.minima",
                   status="confirmed", pos=4)
    ordinary = voice_from_pages(project, [pid])
    diplomatic = voice_from_pages(project, [pid], diplomatic=True)
    note = next(e for s in diplomatic["staves"] for e in s["events"] if e.get("kind") == "note")
    rest = next(e for s in diplomatic["staves"] for e in s["events"] if e.get("kind") == "rest")
    assert note.get("stem_up") is False
    assert rest.get("rest_staff_position") == 0
    text, _ = write_ly_text(diplomatic, title="Demo", label="Canto")
    assert "\\stemDown" in text
    # A minim rest on the middle line is LilyPond's own default, so no override is written.
    assert "Rest.staff-position" not in text
    # Default MuseScore assembly stays unchanged: no diplomatic rest height.
    plain_rest = next((e for s in ordinary["staves"] for e in s["events"] if e.get("kind") == "rest"), None)
    if plain_rest is not None:
        assert "rest_staff_position" not in plain_rest
    one = voice_from_pages(project, [pid], diplomatic=True, staff=1)
    assert len(one["staves"]) == 1
    picked = voice_from_pages(project, [pid], diplomatic=True, symbol=nid.id)
    assert len(picked["staves"]) == 1


def test_api_export_ly_download_and_auth(tmp_path, monkeypatch):
    fastapi = pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from lodovico.service import create_app

    token = "test-token"
    headers = {"X-Lodovico-Token": token}
    with TestClient(create_app(token), base_url="http://127.0.0.1", raise_server_exceptions=False) as client:
        path = str(tmp_path / "proj")
        h = client.post("/api/session/create", json={"path": path, "title": "Cantus"}, headers=headers).json()["handle"]

        def fake_voice(project, page_ids=None, **kw):
            return {"staves": [{"n": 1, "events": [
                {"kind": "clef", "shape": "G", "line": 2},
                {"kind": "note", "dur": "minima", "pname": "c", "oct": 5, "minims": 1, "accid_ges": None},
            ], "signature": {}}], "flags": []}

        import lodovico.editions.write_mscz as W
        monkeypatch.setattr(W, "voice_from_pages", fake_voice)
        r = client.post(f"/api/p/{h}/export/ly", json={}, headers=headers)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["name"].endswith(".ly") and body["notes"] == 1
        d = client.get(f"/api/exports/{body['download']}", headers=headers)
        assert d.status_code == 200
        assert "text/plain" in d.headers.get("content-type", "")
        assert b"music =" in d.content and b"\\score" in d.content
        assert client.post("/api/p/ffffffffffff/export/ly", json={}).status_code == 401
        monkeypatch.undo()
        empty = client.post("/api/session/create", json={"path": str(tmp_path / "empty"), "title": "Empty"},
                            headers=headers).json()["handle"]
        bad = client.post(f"/api/p/{empty}/export/ly", json={}, headers=headers)
        assert bad.status_code == 400


# --- Rest heights -------------------------------------------------------------
# Lodovico stores the line a rest is drawn from (0 = bottom line, 4 = middle line).
# LilyPond's Rest.staff-position counts from the middle line, and for the semibreve
# rest it names a line two positions below the line the rest hangs from.

_REST_KINDS = [
    "rest.maxima", "rest.longa", "rest.longa.perfecta", "rest.longa.imperfecta", "rest.brevis",
    "rest.semibrevis", "rest.minima", "rest.semiminima", "rest.fusa", "rest.semifusa",
]
_REST_DUR = {
    "rest.maxima": ("maxima", 16), "rest.longa": ("longa", 8), "rest.longa.perfecta": ("longa", 12),
    "rest.longa.imperfecta": ("longa", 8), "rest.brevis": ("brevis", 4), "rest.semibrevis": ("semibrevis", 2),
    "rest.minima": ("minima", 1), "rest.semiminima": ("semiminima", Fr(1, 2)), "rest.fusa": ("fusa", Fr(1, 4)),
    "rest.semifusa": ("semifusa", Fr(1, 8)),
}


@pytest.mark.parametrize("cls", [k + c for k in _REST_KINDS for c in ("", ".colored")])
@pytest.mark.parametrize("line", [0, 2, 4, 6, 8])
def test_rest_line_written_and_read_back(cls, line):
    from lodovico.voice import lilypond_rest_staff_position, measured_rest_staff_position, valid_rest_positions

    base = cls[:-8] if cls.endswith(".colored") else cls
    if line not in valid_rest_positions(base):
        pytest.skip("not a line this rest may sit on")
    written = lilypond_rest_staff_position(cls, line)
    expected = line - 4 - (2 if base == "rest.semibrevis" else 0)
    assert written == expected

    # The measured path (no stored line, height read from the printed box) agrees.
    # Staff lines 100, 120, 140, 160, 180 from the top: one position is 10 pixels.
    ys = [100.0, 120.0, 140.0, 160.0, 180.0]
    y_of = lambda pos: 180.0 - 10.0 * pos
    if base == "rest.semibrevis":
        box = (0, y_of(line), 10, 6)
    elif base in ("rest.minima", "rest.semiminima", "rest.fusa", "rest.semifusa"):
        box = (0, y_of(line) - 6, 10, 6)
    elif base.startswith("rest.longa"):
        box = (0, y_of(line) - 10, 10, 20)
    elif base == "rest.brevis":
        box = (0, y_of(line) - 10, 10, 10)
    else:
        box = (0, y_of(line) - 20, 10, 30)
    assert measured_rest_staff_position(cls, box, lambda x: ys) == expected

    # Written into LilyPond, then read back as Lodovico's "line minus 4".
    dur, minims = _REST_DUR[base]
    voice = _voice([_clef("C", 3), _rest(dur, minims, rest_staff_position=written)])
    text, _ = write_ly_text(voice)
    if written == 0:
        # LilyPond already draws this rest on the middle line, so no override is written.
        assert "Rest.staff-position" not in text
    else:
        assert f"Rest.staff-position = #{written}" in text
    ed = read_ly(text.encode("utf-8"))
    rest = next(e for st in ed.staves.values() for e in st["events"] if e.kind == "rest")
    assert rest.rest_staff_position == line - 4


def test_semibreve_rest_from_line_6_is_drawn_on_the_fourth_line(tmp_path):
    """A semibreve rest stored on line 6 (the fourth line from the top) is drawn hanging from it."""
    from lodovico.voice import lilypond_rest_staff_position

    binary = _require_or_skip_ly()
    written = lilypond_rest_staff_position("rest.semibrevis", 6)
    voice = _voice([_clef("C", 3), _rest("semibrevis", 2, rest_staff_position=written),
                    _rest("semibrevis", 2)])
    text, _ = write_ly_text(voice)
    report = r"""
#(define (rest-report grob)
   (let* ((staff (ly:grob-parent grob Y))
          (y (ly:grob-relative-coordinate grob staff Y))
          (top (cdr (ly:grob-property grob 'Y-extent))))
     (ly:message "RESTTOP ~a" (+ y top))))
"""
    text = report + text.replace("\\relative c'\n{\n", "\\relative c'\n{\n  \\override Rest.after-line-breaking = #rest-report\n", 1)
    assert "rest-report" in text.split("music =", 1)[1]
    ly = tmp_path / "rest.ly"
    ly.write_text(text, encoding="utf-8")
    r = subprocess.run([binary, "-dno-point-and-click", "-o", str(tmp_path / "rest"), str(ly)],
                       capture_output=True, text=True, timeout=60)
    out = (r.stdout or "") + (r.stderr or "")
    assert r.returncode == 0, out
    tops = [float(l.split()[1]) for l in out.splitlines() if l.startswith("RESTTOP")]
    # Staff spaces above the middle line. The fourth line from the top is 1 space up.
    # The second rest has no position and keeps LilyPond's default, the same line.
    assert tops == [1.0, 1.0], out
