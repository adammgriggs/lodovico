"""Underlay OCR, language lists, historical breaks, alignment, learning, and the API."""
from __future__ import annotations

import json

import numpy as np
import pytest
from fastapi.testclient import TestClient

from lodovico import ops
from lodovico.detect import analysis_file
from lodovico.importer import import_files
from lodovico.project import Project
from lodovico.service import create_app
from lodovico.symbols import profiles
from lodovico.underlay.align import align_syllables, is_minim_or_longer
from lodovico.underlay.learn import load_learning, record_align_correction, record_ocr_correction
from lodovico.underlay.lexicon import available_lexicons, load_lexicon, match_words, normalise
from lodovico.underlay.ocr import MISSING_HINT, ocr_available, read_strip, split_printed_token
from lodovico.underlay.run import edit_syllable, read_page, reconnect_syllable

TOKEN = "web-token"
H = {"X-Lodovico-Token": TOKEN}


def _page_with_staff(project, tmp_path, height=220):
    """One page, a saved staff, and room under it for underlay."""
    from PIL import Image
    img = tmp_path / "page.png"
    Image.fromarray(np.full((height, 400), 240, np.uint8)).save(img)
    import_files(project, [str(img)])
    pg = project.data.pages[0]
    lines = [[[20, 80 + i * 10], [380, 80 + i * 10]] for i in range(5)]
    rec = {"image_sha256": pg.image_sha256, "layout": {
        "version": "test", "width": 400, "height": height, "skew_deg": 0, "staff_space": 10,
        "warnings": [], "systems": [[0]],
        "staves": [{"lines": lines, "x0": 20, "x1": 380, "spacing": 10, "confidence": 1}]}}
    f = analysis_file(project, pg)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(rec), encoding="utf-8")
    return pg


def test_ocr_fallback_when_tesseract_is_missing(monkeypatch):
    monkeypatch.setattr("lodovico.underlay.ocr.ocr_available", lambda: False)
    gray = np.full((40, 120), 240, np.uint8)
    out = read_strip(gray)
    assert out["ok"] is False
    assert out["words"] == []
    assert "Tesseract" in out["message"]
    assert MISSING_HINT.split(".")[0] in out["message"]


def test_ocr_hook_reads_a_strip_without_tesseract():
    gray = np.full((40, 120), 240, np.uint8)

    def hook(_img):
        return [{"text": "Iu-", "x": 4, "y": 6, "w": 20, "h": 12, "confidence": 0.9}]

    out = read_strip(gray, ocr_fn=hook)
    assert out["ok"] is True and out["engine"] == "hook"
    assert out["words"][0]["text"] == "Iu-"


def test_printed_hyphen_and_spaces_are_kept():
    assert split_printed_token("Iu-") == [("Iu", True)]
    assert split_printed_token("bi le") == [("bi", False), ("le", False)]
    # A modern splitter might write Iu-bi-le-mus; we never invent those breaks.
    assert split_printed_token("Iubilemus") == [("Iubilemus", False)]


def test_latin_lexicon_and_historical_spelling():
    words = load_lexicon("Latin")
    assert "iubilemus" in words or normalise("iubilemus") in words
    assert normalise("Iubilemus") == normalise("jubilemus")
    assert normalise("caelum") == normalise("cælum")
    assert normalise("eius") == normalise("ejus")
    listed = available_lexicons()
    assert any(x["id"] == "latin" for x in listed)


def test_dictionary_match_joins_only_for_lookup():
    groups = match_words(["Iu", "bi", "le", "mus"], language="latin")
    assert groups[0]["matched"] is True
    assert groups[0]["syllables"] == ["Iu", "bi", "le", "mus"]
    # Unhyphenated spaced syllables still join for the lookup, and stay separate pieces.
    spaced = match_words(["Ky", "ri", "e"], language="latin")
    assert spaced[0]["syllables"] == ["Ky", "ri", "e"]
    assert spaced[0]["joined"] == "Kyrie"


def test_alignment_uses_minim_or_longer_only():
    assert is_minim_or_longer("note.minima")
    assert is_minim_or_longer("note.semibrevis.colored")
    assert not is_minim_or_longer("note.fusa")
    notes = [
        {"id": "r-0001", "staff": 0, "cls": "note.fusa", "x": 40, "w": 10},
        {"id": "r-0002", "staff": 0, "cls": "note.minima", "x": 80, "w": 10},
        {"id": "r-0003", "staff": 0, "cls": "note.semibrevis.colored", "x": 140, "w": 12},
    ]
    syllables = [
        {"staff": 0, "x": 78, "w": 12, "text": "Iu"},
        {"staff": 0, "x": 138, "w": 12, "text": "bi"},
    ]
    out = align_syllables(syllables, notes)
    assert out[0]["note_id"] == "r-0002"
    assert out[1]["note_id"] == "r-0003"


def test_read_page_stores_syllables_and_note_slots(project, tmp_path):
    pg = _page_with_staff(project, tmp_path)
    n1 = ops.add_region(project, pg.id, (70, 90, 16, 12), kind="symbol", cls="note.minima",
                        origin="user", status="confirmed")
    n2 = ops.add_region(project, pg.id, (130, 90, 16, 12), kind="symbol", cls="note.semibrevis",
                        origin="user", status="confirmed")
    ops.add_region(project, pg.id, (100, 90, 12, 10), kind="symbol", cls="note.fusa",
                   origin="user", status="confirmed")

    def hook(_img):
        return [
            {"text": "Iu-", "x": 50, "y": 8, "w": 18, "h": 12, "confidence": 0.8},
            {"text": "bi", "x": 110, "y": 8, "w": 16, "h": 12, "confidence": 0.8},
        ]

    result = read_page(project, pg.id, ocr_fn=hook, language="Latin")
    assert result["ok"] is True
    texts = [s["text"] for s in result["syllables"]]
    assert texts == ["Iu", "bi"]
    assert result["syllables"][0]["hyphen_after"] is True
    assert result["syllables"][0]["extends_word"] is True
    project = Project.open(project.path)
    by_note = {r.id: r.lyrics for r in project.data.regions if r.kind == "symbol"}
    assert by_note[n1.id] and by_note[n1.id][0]["text"] == "Iu"
    assert by_note[n2.id] and by_note[n2.id][0]["text"] == "bi"


def test_edit_and_reconnect_keep_printed_breaks(project, tmp_path):
    pg = _page_with_staff(project, tmp_path)
    n1 = ops.add_region(project, pg.id, (70, 90, 16, 12), kind="symbol", cls="note.minima",
                        origin="user", status="confirmed")
    n2 = ops.add_region(project, pg.id, (150, 90, 16, 12), kind="symbol", cls="note.brevis",
                        origin="user", status="confirmed")

    def hook(_img):
        return [{"text": "Kyrie", "x": 50, "y": 8, "w": 30, "h": 12, "confidence": 0.9}]

    result = read_page(project, pg.id, ocr_fn=hook)
    sid = result["syllables"][0]["id"]
    edited = edit_syllable(project, sid, text="Ky", split_at=None)
    assert edited["syllable"]["text"] == "Ky"
    split = edit_syllable(project, sid, split_at=1)
    assert split["created"]["text"] == "y"
    moved = reconnect_syllable(project, sid, n2.id)
    assert moved["syllable"]["note_id"] == n2.id
    assert n1.id != n2.id


def test_learning_writes_mutable_profile_not_base(project, tmp_path):
    pg = _page_with_staff(project, tmp_path)
    base_dir = profiles.profile_dir(profiles.BASE_ID)
    before = (base_dir / "underlay.json").exists()
    skipped = record_ocr_correction(project, "Iubi1emus", "Iubilemus")
    assert skipped["saved"] is False
    assert (base_dir / "underlay.json").exists() is before
    created = profiles.create_profile(name="Underlay prints")
    profiles.select_profile(project, created["id"])
    saved = record_ocr_correction(project, "Iubi1emus", "Iubilemus", category="print")
    assert saved["saved"] is True
    aligned = record_align_correction(project, syllable_x=80, note_x=86, category="print")
    assert aligned["saved"] is True
    data = load_learning(project)
    assert data["ocr"][0]["corrected"] == "Iubilemus"
    assert data["align"]["n"] == 1
    assert not (base_dir / "underlay.json").exists() or before


def test_underlay_api(tmp_path, monkeypatch):
    app = create_app(TOKEN)
    with TestClient(app, base_url="http://127.0.0.1", raise_server_exceptions=False) as client:
        lex = client.get("/api/underlay/lexicons", headers=H)
        assert lex.status_code == 200
        assert any(x["id"] == "latin" for x in lex.json()["lexicons"])
        r = client.post("/api/session/create", json={"path": str(tmp_path / "proj"), "title": "Web"}, headers=H)
        assert r.status_code == 200, r.text
        h = r.json()["handle"]
        from conftest import png_bytes
        up = client.put(f"/api/p/{h}/upload?name=a.png", content=png_bytes(400, 220), headers=H)
        assert up.status_code == 200, up.text
        job = client.post(f"/api/p/{h}/import/uploads", json={"uploads": [up.json()["upload"]]}, headers=H)
        assert job.status_code == 200, job.text
        import time
        jid = job.json()["id"]
        for _ in range(200):
            st = client.get(f"/api/jobs/{jid}", headers=H).json()
            if st["status"] in ("done", "failed"):
                break
            time.sleep(0.05)
        assert st["status"] == "done", st
        state = client.get(f"/api/p/{h}", headers=H).json()
        pid = state["pages"][0]["id"]
        # Without staves the reader asks for Find staves first.
        missing = client.post(f"/api/p/{h}/pages/{pid}/underlay", json={}, headers=H)
        assert missing.status_code in (400, 422)
        # Seed a staff analysis and two notes, then store syllables through the library
        # and exercise edit / reconnect on the API.
        proj = Project.open(tmp_path / "proj")
        pg = proj.data.pages[0]
        lines = [[[20, 80 + i * 10], [380, 80 + i * 10]] for i in range(5)]
        rec = {"image_sha256": pg.image_sha256, "layout": {
            "version": "test", "width": pg.width, "height": pg.height, "skew_deg": 0, "staff_space": 10,
            "warnings": [], "systems": [[0]],
            "staves": [{"lines": lines, "x0": 20, "x1": 380, "spacing": 10, "confidence": 1}]}}
        f = analysis_file(proj, pg)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(rec), encoding="utf-8")
        n1 = ops.add_region(proj, pg.id, (70, 90, 16, 12), kind="symbol", cls="note.minima",
                            origin="user", status="confirmed")
        n2 = ops.add_region(proj, pg.id, (150, 90, 16, 12), kind="symbol", cls="note.longa",
                            origin="user", status="confirmed")

        def hook(_img):
            return [{"text": "A-", "x": 50, "y": 8, "w": 16, "h": 12, "confidence": 0.9}]

        read_page(proj, pg.id, ocr_fn=hook)
        listed = client.get(f"/api/p/{h}/pages/{pid}/underlay", headers=H)
        assert listed.status_code == 200
        syl = listed.json()["syllables"][0]
        patched = client.patch(f"/api/p/{h}/underlay/{syl['id']}", json={"text": "Ave"}, headers=H)
        assert patched.status_code == 200, patched.text
        assert patched.json()["syllable"]["text"] == "Ave"
        recon = client.post(f"/api/p/{h}/underlay/{syl['id']}/reconnect", json={"note_id": n2.id}, headers=H)
        assert recon.status_code == 200, recon.text
        assert recon.json()["syllable"]["note_id"] == n2.id
        if not ocr_available():
            fallback = client.post(f"/api/p/{h}/pages/{pid}/underlay", json={}, headers=H)
            assert fallback.status_code == 200
            assert fallback.json()["ok"] is False
            assert "Tesseract" in fallback.json()["message"]
        assert n1.id
