"""The web screens' API: sessions, tiles, regions with undo ids, uploads, jobs, live updates, auth."""
import json
import time

import pytest
from fastapi.testclient import TestClient

from lodovico.service import create_app
from conftest import pdf_bytes, png_bytes
import iiif_mock

TOKEN = "web-token"
H = {"X-Lodovico-Token": TOKEN}
WSH = {"Host": "127.0.0.1:8765"}  # the test client would otherwise say "testserver"


@pytest.fixture
def lib():
    return iiif_mock.Library()


@pytest.fixture
def client(lib):
    app = create_app(TOKEN, fetcher_factory=lambda cancel: lib.fetcher(cancel=cancel))
    with TestClient(app, base_url="http://127.0.0.1", raise_server_exceptions=False) as c:
        yield c


def wait_job(client, jid, timeout=60):
    end = time.time() + timeout
    while time.time() < end:
        j = client.get(f"/api/jobs/{jid}", headers=H).json()
        if j["status"] in ("done", "failed", "cancelled"):
            return j
        time.sleep(0.05)
    raise AssertionError("job did not finish")


def open_project(client, tmp_path, name="proj", create=True):
    r = client.post("/api/session/create" if create else "/api/session/open",
                    json={"path": str(tmp_path / name), **({"title": "Web"} if create else {})}, headers=H)
    assert r.status_code == 200, r.text
    return r.json()["handle"]


def import_png(client, h, w=1200, hgt=900, name="a.png"):
    r = client.put(f"/api/p/{h}/upload?name={name}", content=png_bytes(w, hgt), headers=H)
    assert r.status_code == 200, r.text
    r = client.post(f"/api/p/{h}/import/uploads", json={"uploads": [r.json()["upload"]]}, headers=H)
    assert r.status_code == 200, r.text
    j = wait_job(client, r.json()["id"])
    assert j["status"] == "done", j
    return j


# ------------------------------------------------------------------ auth

def test_start_link_sets_cookie_and_strips_token(client):
    r = client.get("/", follow_redirects=False)
    assert r.status_code == 401 and "link that was printed" in r.text
    assert client.get("/?token=wrong", follow_redirects=False).status_code == 401
    r = client.get(f"/?token={TOKEN}", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/"
    cookie = r.headers["set-cookie"]
    assert "HttpOnly" in cookie and "samesite=strict" in cookie.lower() and TOKEN not in cookie
    r = client.get("/")
    assert r.status_code == 200 and "app.js" in r.text


def test_cookie_needs_csrf_header_for_changes(client, tmp_path):
    client.get(f"/?token={TOKEN}", follow_redirects=False)
    assert client.get("/api/recent").status_code == 200          # reading with the cookie is fine
    r = client.post("/api/session/create", json={"path": str(tmp_path / "x")})
    assert r.status_code == 403
    r = client.post("/api/session/create", json={"path": str(tmp_path / "x")}, headers={"X-Lodovico-CSRF": "1"})
    assert r.status_code == 200


def test_static_is_public_but_api_is_not(client):
    assert client.get("/static/app.js").status_code == 200
    assert client.get("/static/../service.py").status_code in (401, 404)
    assert client.get("/static/%2e%2e/service.py").status_code == 404
    assert client.get("/api/jobs").status_code == 401
    assert client.get("/api/jobs", headers={**H, "Host": "attacker.test"}).status_code == 403


def test_websocket_requires_auth_and_local_origin(client):
    from starlette.websockets import WebSocketDisconnect
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(f"/api/ws?token={TOKEN}", headers={"Host": "evil.test"}) as ws:
            ws.receive_json()
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/api/ws", headers=WSH) as ws:
            ws.receive_json()
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(f"/api/ws?token={TOKEN}", headers={**WSH, "Origin": "https://evil.test"}) as ws:
            ws.receive_json()
    with client.websocket_connect(f"/api/ws?token={TOKEN}", headers={**WSH, "Origin": "http://127.0.0.1:8765"}) as ws:
        assert ws.receive_json()["type"] == "hello"


# -------------------------------------------------------------- sessions

def test_create_open_state_and_recent(client, tmp_path):
    h = open_project(client, tmp_path)
    st = client.get(f"/api/p/{h}", headers=H).json()
    assert st["summary"]["title"] == "Web" and st["pages"] == []
    h2 = open_project(client, tmp_path, create=False)
    assert h2 == h
    recent = client.get("/api/recent", headers=H).json()
    assert recent[0]["path"] == str((tmp_path / "proj").resolve())
    assert client.get("/api/p/000000000000", headers=H).status_code == 404
    assert client.get("/api/p/..%2f..", headers=H).status_code in (404, 400)
    r = client.post("/api/session/open", json={"path": str(tmp_path / "nothing")}, headers=H)
    assert r.status_code == 404 and "Traceback" not in r.text and r.json()["message"]


def test_settings_roundtrip_and_limits(client):
    assert client.get("/api/settings", headers=H).json() == {}
    s = {"keymap": {"tool.draw": ["D"]}, "workspaces": {"auto": {"laptop": {"grid": {}}}}}
    assert client.put("/api/settings", content=json.dumps(s), headers=H).status_code == 200
    assert client.get("/api/settings", headers=H).json() == s
    assert client.put("/api/settings", content=b"[1,2]", headers=H).status_code == 400
    assert client.put("/api/settings", content=b"{not json", headers=H).status_code == 400
    assert client.put("/api/settings", content=b"{" * 100000, headers=H).status_code == 400
    assert client.put("/api/settings", content=b'{"a":"' + b"x" * 600_000 + b'"}', headers=H).status_code == 422


# ----------------------------------------------------------------- pages

def test_upload_import_tiles_and_thumb(client, tmp_path):
    h = open_project(client, tmp_path)
    import_png(client, h, 1500, 1000)
    st = client.get(f"/api/p/{h}", headers=H).json()
    page = st["pages"][0]
    r = client.get(f"/api/p/{h}/pages/{page['id']}/tiles", headers=H).json()
    if r["status"] == "building":
        assert wait_job(client, r["job"]["id"])["status"] == "done"
        r = client.get(f"/api/p/{h}/pages/{page['id']}/tiles", headers=H).json()
    assert r["status"] == "ready" and r["width"] == 1500 and r["height"] == 1000
    assert r["maxLevel"] == 11 and r["tileSize"] == 510 and r["overlap"] == 1
    t = client.get(f"/api/p/{h}/tiles/{r['key']}/{r['maxLevel']}/0_0.jpg", headers=H)
    assert t.status_code == 200 and t.headers["content-type"] == "image/jpeg"
    from PIL import Image
    import io
    assert Image.open(io.BytesIO(t.content)).size == (511, 511)
    last = client.get(f"/api/p/{h}/tiles/{r['key']}/{r['maxLevel']}/2_1.jpg", headers=H)
    assert Image.open(io.BytesIO(last.content)).size == (1500 - 1020 + 1, 1000 - 510 + 1)
    assert client.get(f"/api/p/{h}/tiles/{r['key']}/0/0_0.jpg", headers=H).status_code == 200
    assert client.get(f"/api/p/{h}/tiles/{r['key']}/thumb.jpg", headers=H).status_code == 200
    for bad in (f"{r['key']}/99/0_0.jpg", f"{r['key']}/11/9_9.jpg", "..%2f..%2fmanifest.json/1/0_0.jpg",
                f"{r['key']}/1/0_0.png", f"{r['key']}/-1/0_0.jpg", "p-0001-zz/1/0_0.jpg"):
        assert client.get(f"/api/p/{h}/tiles/{bad}", headers=H).status_code == 404, bad
    st = client.get(f"/api/p/{h}", headers=H).json()
    assert st["pages"][0]["tilesReady"] is True
    # the tile cache is not part of the project's checks
    v = wait_job(client, client.post(f"/api/p/{h}/validate", json={}, headers=H).json()["id"])
    assert v["status"] == "done" and v["result"]["ok"] and not v["result"]["orphans"]


def test_pyramid_job_is_deduplicated_and_page_delete_removes_tiles(client, tmp_path):
    h = open_project(client, tmp_path)
    import_png(client, h, 3000, 2000)
    pid = client.get(f"/api/p/{h}", headers=H).json()["pages"][0]["id"]
    a = client.get(f"/api/p/{h}/pages/{pid}/tiles", headers=H).json()
    b = client.get(f"/api/p/{h}/pages/{pid}/tiles", headers=H).json()
    if a["status"] == "building" and b["status"] == "building":
        assert a["job"]["id"] == b["job"]["id"]
        wait_job(client, a["job"]["id"])
    assert any((tmp_path / "proj" / "tiles").iterdir())
    r = client.delete(f"/api/p/{h}/pages/{pid}", headers=H)
    assert r.status_code == 200
    assert not any((tmp_path / "proj" / "tiles").iterdir())
    assert client.delete(f"/api/p/{h}/pages/{pid}", headers=H).status_code == 400
    assert client.delete(f"/api/p/{h}/pages/..%2fx", headers=H).status_code in (400, 404)


def test_remove_selected_pages(client, tmp_path):
    h = open_project(client, tmp_path)
    import_png(client, h, w=200, hgt=160, name="a.png")
    import_png(client, h, w=220, hgt=180, name="b.png")
    pages = client.get(f"/api/p/{h}", headers=H).json()["pages"]
    assert len(pages) >= 2
    ids = [pages[0]["id"], pages[1]["id"]]
    made = client.post(f"/api/p/{h}/regions", json={"page": ids[0], "box": [10, 10, 20, 16], "kind": "music"}, headers=H)
    assert made.status_code == 200, made.text
    r = client.post(f"/api/p/{h}/pages/remove", json={"ids": ids}, headers=H)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["removed"] == ids
    assert body["regions_removed"] >= 1
    left = {p["id"] for p in client.get(f"/api/p/{h}", headers=H).json()["pages"]}
    assert ids[0] not in left and ids[1] not in left


def test_bad_upload_reports_plainly(client, tmp_path):
    h = open_project(client, tmp_path)
    r = client.put(f"/api/p/{h}/upload?name=empty.png", content=b"", headers=H)
    assert r.status_code == 422 and "empty" in r.json()["message"]
    r = client.put(f"/api/p/{h}/upload?name=../../evil.png", content=b"not an image", headers=H)
    assert r.status_code == 200 and "/" not in r.json()["name"]
    job = client.post(f"/api/p/{h}/import/uploads", json={"uploads": [r.json()["upload"]]}, headers=H).json()
    j = wait_job(client, job["id"])
    assert j["status"] == "done" and j["result"]["pages_added"] == 0
    assert "not" in json.dumps(j["result"]).lower()
    assert not list((tmp_path / "proj" / ".staging" / "uploads").iterdir())
    for bad in (["zz"], ["0123456789abcdef"], ["../../../etc"]):
        assert client.post(f"/api/p/{h}/import/uploads", json={"uploads": bad}, headers=H).status_code == 400


def test_path_import_job_with_pdf(client, tmp_path, write):
    h = open_project(client, tmp_path)
    f = write("d.pdf", pdf_bytes(3))
    job = client.post(f"/api/p/{h}/import/paths", json={"files": [str(f)], "pages": "1,3", "dpi": 72}, headers=H).json()
    j = wait_job(client, job["id"])
    assert j["status"] == "done" and j["result"]["pages_added"] == 2 and j["total"] >= 1


# --------------------------------------------------------------- regions

def test_region_crud_and_restore_with_same_id(client, tmp_path):
    h = open_project(client, tmp_path)
    import_png(client, h)
    pid = client.get(f"/api/p/{h}", headers=H).json()["pages"][0]["id"]
    r = client.post(f"/api/p/{h}/regions", json={"page": pid, "box": [10, 20, 300, 200], "kind": "voice",
                                                "label": "Cantus", "rotate": 90}, headers=H)
    assert r.status_code == 200
    reg = r.json()
    assert reg["id"] == "r-0001" and reg["rotate"] == 90
    r = client.patch(f"/api/p/{h}/regions/r-0001", json={"box": [5, 5, 100, 100], "rotate": -90}, headers=H)
    assert r.json()["rotate"] == 270 and r.json()["x"] == 5
    assert client.delete(f"/api/p/{h}/regions/r-0001", headers=H).status_code == 200
    # undo of a delete: same id comes back
    r = client.post(f"/api/p/{h}/regions", json={"page": pid, "box": [5, 5, 100, 100], "id": "r-0001"}, headers=H)
    assert r.status_code == 200 and r.json()["id"] == "r-0001"
    r = client.post(f"/api/p/{h}/regions", json={"page": pid, "box": [5, 5, 100, 100], "id": "r-0001"}, headers=H)
    assert r.status_code == 400 and "already" in r.json()["message"]
    r = client.post(f"/api/p/{h}/regions", json={"page": pid, "box": [5, 5, 100, 100]}, headers=H)
    assert r.json()["id"] == "r-0002"
    for bad in ("p-0001", "x", "r-1", "../r-0001"):
        assert client.post(f"/api/p/{h}/regions", json={"page": pid, "box": [1, 1, 5, 5], "id": bad},
                           headers=H).status_code == 400
    # clipping to the page and refusing nonsense
    r = client.post(f"/api/p/{h}/regions", json={"page": pid, "box": [1100, 800, 500, 500], "clip": True}, headers=H)
    assert r.status_code == 200 and r.json()["w"] == 100 and r.json()["h"] == 100
    r = client.post(f"/api/p/{h}/regions", json={"page": pid, "box": [1100, 800, 500, 500]}, headers=H)
    assert r.status_code == 400
    assert client.patch(f"/api/p/{h}/regions/r-9999", json={"label": "x"}, headers=H).status_code == 400
    assert client.delete(f"/api/p/{h}/regions/nope", headers=H).status_code == 400


def test_project_events_over_websocket(client, tmp_path):
    h = open_project(client, tmp_path)
    import_png(client, h)
    pid = client.get(f"/api/p/{h}", headers=H).json()["pages"][0]["id"]
    with client.websocket_connect(f"/api/ws?token={TOKEN}", headers=WSH) as ws:
        assert ws.receive_json()["type"] == "hello"
        client.post(f"/api/p/{h}/regions", json={"page": pid, "box": [1, 1, 50, 50]}, headers=H)
        for _ in range(20):
            ev = ws.receive_json()
            if ev["type"] == "project":
                break
        assert ev == {"type": "project", "handle": h, "generation": ev["generation"]} and ev["generation"] > 0


# ----------------------------------------------------------------- IIIF

def test_iiif_import_job_and_plain_errors(client, lib, tmp_path):
    h = open_project(client, tmp_path)
    url = iiif_mock.cookbook_book(lib)
    j = wait_job(client, client.post(f"/api/p/{h}/import/iiif", json={"url": url, "pages": "1-2"},
                                     headers=H).json()["id"])
    assert j["status"] == "done" and j["result"]["pages_added"] == 2, j
    st = client.get(f"/api/p/{h}", headers=H).json()
    assert st["pages"][0]["iiif"]["canvas"].startswith("https://")
    lib.json("https://example.org/page.html", "<html></html>", ctype="text/html")
    j = wait_job(client, client.post(f"/api/p/{h}/import/iiif", json={"url": "https://example.org/page.html"},
                                     headers=H).json()["id"])
    assert j["status"] == "failed" and "web page" in j["error"]["message"].lower()
    r = client.post(f"/api/p/{h}/import/iiif", json={"url": "javascript:alert(1)"}, headers=H).json()
    j = wait_job(client, r["id"])
    assert j["status"] == "failed" and j["error"]["message"]


def test_demo_library_api(client, tmp_path, lib):
    es = client.get("/api/library", headers=H).json()
    onb = next(e for e in es if e["id"] == "gabrieli-1597-cantus-onb")
    assert onb["rights"]["note"] == "reuse with credit (ÖNB); commercial use unconfirmed" and onb["max_pages"] == 10
    h = open_project(client, tmp_path)
    url = iiif_mock.onb_gabrieli(lib)
    j = wait_job(client, client.post(f"/api/p/{h}/import/iiif", json={"url": url, "pages": "1-40"}, headers=H).json()["id"])
    assert j["status"] == "failed" and "bulk" in j["error"]["message"], j
    j = wait_job(client, client.post(f"/api/p/{h}/import/iiif", json={"url": url}, headers=H).json()["id"])
    assert j["status"] == "done" and j["result"]["pages_added"] == 2, j
    st = client.get(f"/api/p/{h}", headers=H).json()
    assert st["sources"][0]["rights"]["attribution"] == "Austrian National Library"


def test_cancel_job(client, tmp_path, lib):
    import threading
    h = open_project(client, tmp_path)
    gate = threading.Event()

    def slow(request):
        gate.wait(5)
        import httpx
        return httpx.Response(503)
    lib.routes["https://slow.example/manifest.json"] = slow
    jid = client.post(f"/api/p/{h}/import/iiif", json={"url": "https://slow.example/manifest.json"}, headers=H).json()["id"]
    time.sleep(0.2)
    assert client.post(f"/api/jobs/{jid}/cancel", headers=H).json()["cancelled"] is True
    gate.set()
    j = wait_job(client, jid)
    assert j["status"] in ("cancelled", "failed")
    assert client.post("/api/jobs/zzz/cancel", headers=H).json()["cancelled"] is False
    assert client.get("/api/jobs/zzz", headers=H).status_code == 400


# ------------------------------------------------------- detection (phase 2)

def _import_fixture(client, h, path):
    r = client.put(f"/api/p/{h}/upload?name={path.name}", content=path.read_bytes(), headers=H)
    assert r.status_code == 200, r.text
    r = client.post(f"/api/p/{h}/import/uploads", json={"uploads": [r.json()["upload"]]}, headers=H)
    assert wait_job(client, r.json()["id"])["status"] == "done"


def test_detect_suggestions_accept_reject(client, tmp_path):
    from conftest import FIXTURES
    h = open_project(client, tmp_path)
    _import_fixture(client, h, FIXTURES / "onb" / "gabrieli_ss1597_c32.jpg")
    st = client.get(f"/api/p/{h}", headers=H).json()
    pid = st["pages"][0]["id"]
    assert st["pages"][0]["hasLayout"] is False and st["sources"][0]["rights"] is None
    assert client.get(f"/api/p/{h}/pages/{pid}/layout", headers=H).json()["layout"] is None
    r = client.post(f"/api/p/{h}/detect", json={"pages": [pid]}, headers=H)
    assert r.status_code == 200, r.text
    j = wait_job(client, r.json()["id"], 120)
    assert j["status"] == "done" and j["result"]["pages"][0]["staves"] == 9
    lay = client.get(f"/api/p/{h}/pages/{pid}/layout", headers=H).json()["layout"]
    assert len(lay["staves"]) == 9 and "regions" not in lay
    st = client.get(f"/api/p/{h}", headers=H).json()
    assert st["pages"][0]["hasLayout"]
    sug = [x for x in st["regions"] if x["status"] == "suggested"]
    assert sug
    r = client.post(f"/api/p/{h}/suggestions", json={"action": "accept", "page": pid, "min_confidence": 0.9}, headers=H)
    n_acc = r.json()["count"]
    assert r.status_code == 200 and n_acc > 0
    r = client.post(f"/api/p/{h}/suggestions", json={"action": "reject", "page": pid, "kind": "custos"}, headers=H)
    assert r.json()["count"] > 0
    st = client.get(f"/api/p/{h}", headers=H).json()
    assert not [x for x in st["regions"] if x["kind"] == "custos"]
    n_rej = st["pages"][0]["rejected"]
    assert n_rej > 0
    # detecting again keeps them out; forgetting brings them back
    j = wait_job(client, client.post(f"/api/p/{h}/detect", json={"pages": [pid]}, headers=H).json()["id"], 120)
    assert j["status"] == "done"
    st = client.get(f"/api/p/{h}", headers=H).json()
    assert not [x for x in st["regions"] if x["kind"] == "custos"]
    r = client.delete(f"/api/p/{h}/pages/{pid}/rejections", headers=H)
    assert r.status_code == 200 and r.json()["forgotten"] == n_rej
    assert client.get(f"/api/p/{h}", headers=H).json()["pages"][0]["rejected"] == 0
    # turning: only valid quarter turns, as a job; the state shows the turn
    assert client.post(f"/api/p/{h}/pages/{pid}/turn", json={"degrees": 45}, headers=H).status_code == 400
    assert client.post(f"/api/p/{h}/pages/p-9999/turn", json={"degrees": 180}, headers=H).status_code >= 400
    r = client.post(f"/api/p/{h}/pages/{pid}/turn", json={"degrees": 180}, headers=H)
    assert wait_job(client, r.json()["id"], 120)["status"] == "done"
    pg = client.get(f"/api/p/{h}", headers=H).json()["pages"][0]
    assert pg["turned"] == 180 and pg["hasLayout"] is False and pg["image"].startswith("derived/")
    assert sum(1 for x in st["regions"] if x["status"] == "confirmed") == n_acc
    # undo of an accept: back to suggested
    rid = next(x["id"] for x in st["regions"] if x["status"] == "confirmed")
    r = client.patch(f"/api/p/{h}/regions/{rid}", json={"status": "suggested"}, headers=H)
    assert r.status_code == 200 and r.json()["status"] == "suggested"
    # undo of a reject: recreate with the same id, confidence and origin
    gone = next(x for x in sug if x["kind"] == "custos")
    r = client.post(f"/api/p/{h}/regions", json={"page": pid, "box": [gone["x"], gone["y"], gone["w"], gone["h"]],
                                                 "kind": "custos", "status": "suggested", "confidence": gone["confidence"],
                                                 "origin": gone["origin"], "id": gone["id"]}, headers=H)
    assert r.status_code == 200 and r.json()["id"] == gone["id"] and r.json()["confidence"] == gone["confidence"]


def test_detect_bad_requests(client, tmp_path):
    h = open_project(client, tmp_path)
    assert client.post(f"/api/p/{h}/detect", json={}, headers=H).status_code == 400   # no pages
    import_png(client, h)
    for body in ({"pages": ["p-9999"]}, {"pages": ["../x"]}, {"pages": "p-0001"}, {"suggest": "maybe"}):
        r = client.post(f"/api/p/{h}/detect", json=body, headers=H)
        assert r.status_code in (400, 422) and "message" in r.json(), body
    # a blank page: the job finishes with a plain warning, never a crash
    r = client.post(f"/api/p/{h}/detect", json={}, headers=H)
    j = wait_job(client, r.json()["id"], 60)
    assert j["status"] == "done" and j["result"]["pages"][0]["staves"] == 0
    assert j["result"]["pages"][0]["warnings"]
    for body in ({"action": "eat"}, {"action": "accept", "min_confidence": 7}, {"action": "accept", "ids": "x"}):
        r = client.post(f"/api/p/{h}/suggestions", json=body, headers=H)
        assert r.status_code in (400, 422), body
    assert client.get(f"/api/p/{h}/pages/..%2Fx/layout", headers=H).status_code in (400, 404)


def test_rights_and_vocabulary(client, tmp_path):
    h = open_project(client, tmp_path)
    import_png(client, h)
    v = client.get("/api/vocabulary", headers=H).json()
    assert "note.semibrevis" in v["symbol_classes"] and "PDM-1.0" in v["licences"]
    r = client.put(f"/api/p/{h}/rights", json={"licence": "CC-BY-NC-4.0", "attribution": "Lib"}, headers=H)
    assert r.status_code == 200 and r.json()["updated"] == 1
    src = client.get(f"/api/p/{h}/sources", headers=H).json()[0]
    assert src["rights"]["commercial"] is False and src["rights"]["licence_url"].startswith("https://creativecommons")
    for body in ({"licence": "GPL"}, {"licence": ""}, {"licence": "PDM-1.0", "sources": ["src-9999"]},
                 {"licence": "custom", "licence_url": "javascript:alert(1)"}):
        r = client.put(f"/api/p/{h}/rights", json=body, headers=H)
        assert r.status_code in (400, 422), body
    pid = client.get(f"/api/p/{h}", headers=H).json()["pages"][0]["id"]
    r = client.post(f"/api/p/{h}/regions", json={"page": pid, "box": [1, 1, 5, 5], "kind": "symbol", "cls": "clef.C"}, headers=H)
    assert r.status_code == 200 and r.json()["cls"] == "clef.C"
    r = client.post(f"/api/p/{h}/regions", json={"page": pid, "box": [1, 1, 5, 5], "kind": "symbol", "cls": "clef.X"}, headers=H)
    assert r.status_code == 400
    r = client.post(f"/api/p/{h}/regions", json={"page": pid, "box": [1, 1, 5, 5], "status": "approved"}, headers=H)
    assert r.status_code == 400
