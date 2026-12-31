"""LilyPond export templates: storage, presets, placement, escaping and preview."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from lodovico import errors as E
from lodovico.editions.ly_store import (
    create_template,
    delete_template,
    list_templates,
    resolve_template,
    set_active,
    store_path,
    update_template,
)
from lodovico.editions.ly_template import DEFAULT_TEMPLATE, LyTemplate, validate_template
from lodovico.editions.write_ly import write_ly_text
from lodovico.symbols.profiles import user_config_dir


PHASE1_SIMPLE = """\\version "2.26.0"

%{
  T — Canto
%}

#(ly:set-option 'crop #t)

music =
\\relative c''
{
  c2
}

\\score {
  \\new MensuralStaff {
    \\new MensuralVoice {
      <<
        \\omit Score.MetronomeMark
        \\tempo 2=120
        \\clef "mensural-g"
        \\omit Staff.TimeSignature
        \\cadenzaOn
        \\music
      >>
    }
  }
  \\layout {
    \\context {
      \\Score
      \\override SpacingSpanner.spacing-increment = #1/5
      \\override SpacingSpanner.shortest-duration-space = #2
    }
    \\context {
      \\MensuralStaff
      \\override KeySignature.flat-positions = #'((-4 . 4))
      \\override TimeSignature.style = #'mensural
    }
    \\context {
      \\MensuralVoice
      \\override NoteHead.style = #'petrucci
      \\override Stem.neutral-direction = #up
    }
  }
}
"""


def _voice(events, *, title="Test", signature=None, mensur=None):
    st = {"n": 1, "events": events, "signature": signature if signature is not None else {}}
    out = {"staves": [st], "flags": [], "profile": "late16", "title": title}
    if mensur:
        out["mensuration"] = {"sign": mensur}
    return out


def _note(dur, pname, oct_, **kw):
    ev = {"kind": "note", "dur": dur, "pname": pname, "oct": oct_}
    ev.update(kw)
    return ev


def _clef(shape="G", line=2):
    return {"kind": "clef", "shape": shape, "line": line}


def test_default_template_matches_phase1_export():
    text, _ = write_ly_text(_voice([_clef(), _note("minima", "c", 5, minims=1)]), title="T", label="Canto")
    assert text == PHASE1_SIMPLE
    assert "music =" in text and text.index("music =") < text.index("\\score {")
    assert "\\music" in text.split("\\score {", 1)[1]


def test_storage_create_list_rename_delete_and_active():
    listed = list_templates()
    assert listed["active"] == "default"
    assert listed["templates"][0]["id"] == "default"
    assert listed["templates"][0]["read_only"] is True
    created = create_template(name="Zither", text=DEFAULT_TEMPLATE, options={"pitches": "absolute"})
    assert created["id"] != "default" and len(created["id"]) >= 8
    create_template(name="Alpha", text=DEFAULT_TEMPLATE)
    names = [t["name"] for t in list_templates()["templates"]]
    assert names[0] == "Mensural diplomatic (default)"
    assert names[1:] == ["Alpha", "Zither"]
    update_template(created["id"], name="Concert")
    set_active(created["id"])
    assert list_templates()["active"] == created["id"]
    assert resolve_template("Concert").options()["pitches"] == "absolute"
    delete_template(created["id"])
    assert list_templates()["active"] == "default"
    assert store_path() == user_config_dir() / "lilypond-templates.json"
    assert store_path().is_file()


def test_duplicate_names_and_builtin_protection():
    create_template(name="House", text=DEFAULT_TEMPLATE)
    with pytest.raises(E.UsageError, match="already exists"):
        create_template(name="house", text=DEFAULT_TEMPLATE)
    with pytest.raises(E.UsageError, match="built-in"):
        update_template("default", text=DEFAULT_TEMPLATE)
    with pytest.raises(E.UsageError, match="built-in"):
        delete_template("default")
    with pytest.raises(E.UsageError, match="reserved"):
        create_template(name="Mensural diplomatic (default)", text=DEFAULT_TEMPLATE)
    again = create_template(name="House", text=DEFAULT_TEMPLATE, uniquify=True)
    assert again["name"] == "House (2)"


def test_corrupt_storage_is_not_overwritten():
    path = user_config_dir() / "lilypond-templates.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(E.UsageError, match="could not be read"):
        list_templates()
    assert path.read_text(encoding="utf-8") == "{not json"


def test_every_placement_option():
    v = _voice([_clef("C", 1), _note("minima", "c", 5, minims=1)], signature={"b": "f"}, mensur="C|")
    relative, _ = write_ly_text(v, title="T", label="V")
    assert "\\relative c''" in relative and "c''2" not in relative.split("music =")[1].split("\\score")[0]
    absolute, _ = write_ly_text(v, title="T", label="V", template=LyTemplate(pitches="absolute"))
    assert "\\absolute" in absolute and "c''2" in absolute
    inside, _ = write_ly_text(v, title="T", label="V", template=LyTemplate(opening_clef="inside"))
    assert '\\clef "mensural-c1"' in inside.split("music =")[1].split("\\score")[0]
    assert '\\clef "mensural-c1"' not in inside.split("\\score")[1]
    parallel, _ = write_ly_text(v, title="T", label="V", template=LyTemplate(opening_clef="parallel"))
    assert '\\clef "mensural-c1"' in parallel.split("\\score")[1]
    glob, _ = write_ly_text(v, title="T", label="V", template=LyTemplate(key_time="global"))
    assert "global = {" in glob and "\\global" in glob
    assert "\\key f \\major" not in glob.split("music =")[1].split("global =")[0]
    no_breaks, _ = write_ly_text(v, title="T", label="V", template=LyTemplate(breaks=False))
    assert "breaks =" not in no_breaks
    no_tempo, _ = write_ly_text(v, title="T", label="V", template=LyTemplate(tempo=False))
    assert "\\tempo" not in no_tempo and "MetronomeMark" not in no_tempo


def test_escaping_unknown_placeholders_and_sa():
    v = _voice([_clef(), _note("minima", "c", 4, minims=1)])
    nasty = 'A "quote" \\ and %}'
    text, _ = write_ly_text(v, title=nasty, label="Voice\nX")
    comment = text.split("%{")[1].split("%}")[0]
    assert "%}" not in comment and "% }" in comment
    quoted = DEFAULT_TEMPLATE.replace("%{\n  {{title}} — {{voice}}\n%}", '\\header {\n  title = "{{title}}"\n}')
    text, _ = write_ly_text(v, title='A "quote" \\ x', label="V", template=LyTemplate(text=quoted))
    assert 'title = "A \\"quote\\" \\\\ x"' in text
    with pytest.raises(E.UsageError, match="quotes"):
        write_ly_text(v, title="T", template=LyTemplate(text=DEFAULT_TEMPLATE.replace("%{\n  {{title}} — {{voice}}\n%}", "{{title}}")))
    with pytest.raises(E.UsageError, match="unknown placeholder"):
        validate_template(DEFAULT_TEMPLATE.replace("{{tempo}}", "{{melody}}"))
    with pytest.raises(E.UsageError, match="prefix music function"):
        validate_template(DEFAULT_TEMPLATE.replace("#(ly:set-option 'crop #t)\n",
                                                   "#(ly:set-option 'crop #t)\n\nsa = -\\markup \"sa\"\n"))
    with pytest.raises(E.UsageError, match="64 KiB"):
        validate_template(DEFAULT_TEMPLATE + ("%" * (64 * 1024)))
    missing = DEFAULT_TEMPLATE.replace("        {{clef}}\n", "")
    text, report = write_ly_text(v, title="T", label="V", template=LyTemplate(text=missing))
    assert '\\clef "mensural-g"' in text
    assert any("missing from the template" in w for w in report.warnings)


def test_cli_template_and_list(tmp_path):
    def run(*a):
        return subprocess.run([sys.executable, "-m", "lodovico", *map(str, a)], capture_output=True, text=True,
                              env={**os.environ})
    r = run("ly-templates", "list")
    assert r.returncode == 0 and "Mensural diplomatic (default)" in r.stdout
    created = create_template(name="CLI style", text=DEFAULT_TEMPLATE, options={"tempo": False})
    r = run("ly-templates", "list")
    assert "CLI style" in r.stdout
    r = run("export-ly", "-h")
    assert r.returncode == 0 and "--template" in r.stdout
    from lodovico.project import Project
    Project.create(tmp_path / "p", title="Empty")
    r = run("export-ly", tmp_path / "p", tmp_path / "x.ly", "--template", created["id"])
    assert r.returncode != 0


def test_api_templates_preview_and_export(tmp_path, monkeypatch):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from lodovico.service import create_app

    token = "test-token"
    headers = {"X-Lodovico-Token": token}
    with TestClient(create_app(token), base_url="http://127.0.0.1", raise_server_exceptions=False) as client:
        listed = client.get("/api/lilypond-templates", headers=headers)
        assert listed.status_code == 200
        assert listed.json()["templates"][0]["id"] == "default"
        created = client.post("/api/lilypond-templates", json={
            "name": "API style", "text": DEFAULT_TEMPLATE, "options": {"pitches": "absolute"},
        }, headers=headers)
        assert created.status_code == 200, created.text
        ident = created.json()["id"]
        dup = client.post("/api/lilypond-templates", json={"name": "api style", "text": DEFAULT_TEMPLATE}, headers=headers)
        assert dup.status_code == 400
        assert client.put("/api/lilypond-templates/default", json={"text": DEFAULT_TEMPLATE}, headers=headers).status_code == 400
        saved = client.put(f"/api/lilypond-templates/{ident}", json={"name": "API renamed"}, headers=headers)
        assert saved.status_code == 200 and saved.json()["name"] == "API renamed"
        assert client.post("/api/lilypond-templates/active", json={"id": ident}, headers=headers).json()["active"] == ident
        imported = client.post("/api/lilypond-templates/import", json={
            "version": 1, "name": "API renamed", "text": DEFAULT_TEMPLATE, "options": {},
        }, headers=headers)
        assert imported.status_code == 200 and imported.json()["name"] == "API renamed (2)"

        path = str(tmp_path / "proj")
        h = client.post("/api/session/create", json={"path": path, "title": "Cantus"}, headers=headers).json()["handle"]

        def fake_voice(project, page_ids=None, **kw):
            return {"staves": [{"n": 1, "events": [
                {"kind": "clef", "shape": "G", "line": 2},
                {"kind": "note", "dur": "minima", "pname": "c", "oct": 5, "minims": 1, "accid_ges": None},
            ], "signature": {}}], "flags": []}

        import lodovico.editions.write_mscz as W
        monkeypatch.setattr(W, "voice_from_pages", fake_voice)
        preview = client.post(f"/api/p/{h}/export/ly/preview", json={
            "page": "p-0001", "staff": 1,
            "template": {"text": DEFAULT_TEMPLATE, "options": {"tempo": False}},
        }, headers=headers)
        assert preview.status_code == 400
        exported = client.post(f"/api/p/{h}/export/ly", json={"template_id": ident}, headers=headers)
        assert exported.status_code == 200, exported.text
        assert exported.json()["name"].endswith(".ly")
        both = client.post(f"/api/p/{h}/export/ly", json={"template_id": ident, "template": {"text": DEFAULT_TEMPLATE}},
                           headers=headers)
        assert both.status_code == 400
        assert client.get("/api/lilypond-templates").status_code == 401
        gone = client.delete(f"/api/lilypond-templates/{ident}", headers=headers)
        assert gone.status_code == 200
        monkeypatch.undo()


def test_preview_on_a_real_page_creates_no_file(project):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from lodovico import ops
    from lodovico.detect import detect_page, read_layout
    from lodovico.importer import import_files
    from lodovico.reading import _staff_lines
    from lodovico.service import create_app
    from conftest import FIXTURES

    import_files(project, [FIXTURES / "bsb" / "frottole1-2r.jpg"])
    pid = project.data.pages[-1].id
    detect_page(project, pid)
    lines = _staff_lines(read_layout(project, pid)["layout"]["staves"])
    L = lines[0]
    mid = int(round(L["at"](300)[2]))
    sp = L["space"]
    hgt = int(round(sp))
    ops.add_region(project, pid, (300, mid - 2 * hgt, int(2 * sp), 4 * hgt), kind="symbol", cls="clef.G",
                   status="confirmed", pos=2)
    ops.add_region(project, pid, (380, mid - hgt, int(sp), 3 * hgt), kind="symbol", cls="note.minima",
                   status="confirmed", pos=4)

    token = "test-token"
    headers = {"X-Lodovico-Token": token}
    with TestClient(create_app(token), base_url="http://127.0.0.1", raise_server_exceptions=False) as client:
        opened = client.post("/api/session/open", json={"path": str(project.path)}, headers=headers)
        assert opened.status_code == 200, opened.text
        h = opened.json()["handle"]
        before = list(Path(project.path).rglob("*.ly"))
        r = client.post(f"/api/p/{h}/export/ly/preview", json={
            "page": pid, "staff": 1,
            "template": {"text": DEFAULT_TEMPLATE, "options": {"tempo": False}},
        }, headers=headers)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["staff"] == 1 and "music =" in body["text"] and "\\score" in body["text"]
        assert "\\tempo" not in body["text"]
        assert list(Path(project.path).rglob("*.ly")) == before
