import time

import pytest

fastapi = pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from lodovico.service import create_app  # noqa: E402

from conftest import pdf_bytes, png_bytes  # noqa: E402

TOKEN = "test-token"


@pytest.fixture
def client():
    return TestClient(create_app(TOKEN), base_url="http://127.0.0.1", raise_server_exceptions=False)


def h():
    return {"X-Lodovico-Token": TOKEN}


def wait_job(client, jid, timeout=60):
    end = time.time() + timeout
    while time.time() < end:
        j = client.get(f"/api/jobs/{jid}", headers=h()).json()
        if j["status"] in ("done", "failed", "cancelled"):
            return j
        time.sleep(0.05)
    raise AssertionError("job did not finish")


def test_requires_token_and_localhost(client):
    assert client.get("/health").status_code == 401
    assert client.get("/health", headers={"X-Lodovico-Token": "wrong"}).status_code == 401
    assert client.get("/health", headers=h()).json()["ok"]
    r = client.get("/health", headers={**h(), "Host": "evil.example.com"})
    assert r.status_code == 403


def test_operations(client, tmp_path, write):
    path = str(tmp_path / "proj")
    created = client.post("/api/session/create", json={"path": path, "title": "T"}, headers=h())
    assert created.status_code == 200
    handle = created.json()["handle"]
    imported = client.post(f"/api/p/{handle}/import/paths", json={"files": [str(write("a.png", png_bytes(100, 80))),
                                                                              str(write("d.pdf", pdf_bytes(2)))],
                                                                "dpi": 72}, headers=h())
    assert imported.status_code == 200
    job = wait_job(client, imported.json()["id"])
    assert job["status"] == "done" and job["result"]["pages_added"] == 3
    r = client.post(f"/api/p/{handle}/regions", json={"page": "p-0001", "box": [1, 2, 30, 40],
                                                      "rotate": 90, "label": "Cantus"}, headers=h())
    assert r.status_code == 200 and r.json()["id"] == "r-0001"
    r = client.patch(f"/api/p/{handle}/regions/r-0001", json={"rotate": 180}, headers=h())
    assert r.json()["rotate"] == 180
    assert len(client.get(f"/api/p/{handle}", headers=h()).json()["regions"]) == 1
    assert len(client.get(f"/api/p/{handle}", headers=h()).json()["pages"]) == 3
    started = client.post(f"/api/p/{handle}/validate", json={}, headers=h())
    assert started.status_code == 200
    checked = wait_job(client, started.json()["id"])
    assert checked["status"] == "done" and checked["result"]["ok"]
    assert client.delete(f"/api/p/{handle}/regions/r-0001", headers=h()).status_code == 200


def test_errors_are_plain_json(client, tmp_path, write):
    r = client.post("/api/session/open", json={"path": str(tmp_path / "none")}, headers=h())
    assert r.status_code == 404 and "No Lodovico project" in r.json()["message"]
    path = str(tmp_path / "p")
    handle = client.post("/api/session/create", json={"path": path}, headers=h()).json()["handle"]
    r = client.post(f"/api/p/{handle}/regions", json={"page": "p", "box": [1, 2]}, headers=h())
    assert r.status_code == 400 and r.json()["error"] == "UsageError"
    imported = client.post(f"/api/p/{handle}/import/paths", json={"files": [str(write("x.png", b"nope"))]}, headers=h())
    job = wait_job(client, imported.json()["id"])
    assert job["status"] in ("done", "failed")
    assert "Traceback" not in str(job)
    r = client.post(f"/api/p/{handle}/regions", json={"page": "p-0001", "box": [0, 0, 5, 5]}, headers=h())
    assert r.status_code == 400 and "no page" in r.json()["message"]


def test_serve_refuses_public_host():
    from lodovico import errors as E
    from lodovico.service import serve
    with pytest.raises(E.UsageError):
        serve(host="0.0.0.0")
