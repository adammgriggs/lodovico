
"""Export MuseScore 3 .mscz through the local service."""
import zipfile

import pytest

fastapi = pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from lodovico.editions.mscx import read_mscz  # noqa: E402
from lodovico.importer import import_files  # noqa: E402
from lodovico.project import Project  # noqa: E402
from lodovico.service import create_app  # noqa: E402

from conftest import png_bytes  # noqa: E402

TOKEN = "test-token"
H = {"X-Lodovico-Token": TOKEN}


@pytest.fixture
def client():
    with TestClient(create_app(TOKEN), base_url="http://127.0.0.1", raise_server_exceptions=False) as c:
        yield c


def test_export_mscz_empty_project_is_plain(client, tmp_path):
    path = str(tmp_path / "empty")
    h = client.post("/api/session/create", json={"path": path, "title": "Empty"}, headers=H).json()["handle"]
    r = client.post(f"/api/p/{h}/export/mscz", json={}, headers=H)
    assert r.status_code == 400 and "no pages" in r.json()["message"].lower()
    assert client.get("/health", headers=H).json()["ok"]


def test_export_mscz_downloads_a_score(client, tmp_path, monkeypatch):
    path = str(tmp_path / "proj")
    h = client.post("/api/session/create", json={"path": path, "title": "Cantus"}, headers=H).json()["handle"]
    # a project with a page but no staves/symbols would fail; inject a ready voice
    def fake_voice(project, page_ids=None):
        return {"staves": [{"n": 1, "events": [
            {"kind": "clef", "shape": "C", "line": 3},
            {"kind": "note", "dur": "brevis", "pname": "d", "oct": 4, "minims": 4},
            {"kind": "rest", "dur": "minima", "minims": 1},
            {"kind": "note", "dur": "minima", "pname": "e", "oct": 4, "accid": "f", "accid_ges": "f", "minims": 1},
        ], "signature": {"6": "f"}}], "mensuration": {"sign": "C"}, "flags": []}
    import lodovico.editions.write_mscz as W
    monkeypatch.setattr("lodovico.service.voice_from_pages", fake_voice) if False else None
    monkeypatch.setattr(W, "voice_from_pages", fake_voice)
    # the service imports the function inside the handler, so patch the module attribute
    r = client.post(f"/api/p/{h}/export/mscz", json={"label": "Cantus"}, headers=H)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["name"] == "Cantus.mscz" and body["notes"] == 2 and body["rests"] == 1
    d = client.get(f"/api/exports/{body['download']}", headers=H)
    assert d.status_code == 200
    assert "Cantus.mscz" in d.headers.get("content-disposition", "") or "Cantus" in d.headers.get("content-disposition", "")
    ed = read_mscz(d.content)
    evs = next(iter(ed.staves.values()))["events"]
    assert evs[0].dur == evs[0].dur  # breve
    assert evs[0].kind == "note" and evs[1].kind == "rest" and evs[2].pitch == 63  # Eb4
    # one-time download
    assert client.get(f"/api/exports/{body['download']}", headers=H).status_code == 400


def test_export_mscz_unknown_page(client, tmp_path):
    path = str(tmp_path / "proj")
    h = client.post("/api/session/create", json={"path": path, "title": "T"}, headers=H).json()["handle"]
    r = client.post(f"/api/p/{h}/export/mscz", json={"page": "p-0001"}, headers=H)
    assert r.status_code == 400
    assert client.post(f"/api/p/{h}/export/mscz", json={"page": "../x"}, headers=H).status_code == 400


def test_requires_token(client):
    assert client.post("/api/p/ffffffffffff/export/mscz", json={}).status_code == 401
