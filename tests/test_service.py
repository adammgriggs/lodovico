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


def test_requires_token_and_localhost(client):
    assert client.get("/health").status_code == 401
    assert client.get("/health", headers={"X-Lodovico-Token": "wrong"}).status_code == 401
    assert client.get("/health", headers=h()).json()["ok"]
    r = client.get("/health", headers={**h(), "Host": "evil.example.com"})
    assert r.status_code == 403


def test_operations(client, tmp_path, write):
    path = str(tmp_path / "proj")
    assert client.post("/projects", json={"path": path, "title": "T"}, headers=h()).status_code == 200
    r = client.post("/projects/import", json={"project": path, "files": [str(write("a.png", png_bytes(100, 80))),
                                                                          str(write("d.pdf", pdf_bytes(2)))],
                                              "dpi": 72}, headers=h())
    assert r.status_code == 200 and r.json()["pages_added"] == 3
    r = client.post("/projects/regions", json={"project": path, "page": "p-0001", "box": [1, 2, 30, 40],
                                               "rotate": 90, "label": "Cantus"}, headers=h())
    assert r.status_code == 200 and r.json()["id"] == "r-0001"
    r = client.patch("/projects/regions/r-0001", json={"project": path, "rotate": 180}, headers=h())
    assert r.json()["rotate"] == 180
    assert len(client.get("/projects/regions", params={"path": path}, headers=h()).json()) == 1
    assert client.get("/projects/info", params={"path": path}, headers=h()).json()["pages"] == 3
    assert client.post("/projects/validate", params={"path": path}, headers=h()).json()["ok"]
    assert client.delete("/projects/regions/r-0001", params={"path": path}, headers=h()).status_code == 200


def test_errors_are_plain_json(client, tmp_path, write):
    r = client.get("/projects/info", params={"path": str(tmp_path / "none")}, headers=h())
    assert r.status_code == 404 and "No Lodovico project" in r.json()["message"]
    r = client.post("/projects/regions", json={"project": "x", "page": "p", "box": [1, 2]}, headers=h())
    assert r.status_code == 400 and r.json()["error"] == "UsageError"
    path = str(tmp_path / "p")
    client.post("/projects", json={"path": path}, headers=h())
    r = client.post("/projects/import", json={"project": path, "files": [str(write("x.png", b"nope"))]}, headers=h())
    assert r.status_code == 422 and "Traceback" not in r.text
    r = client.post("/projects/regions", json={"project": path, "page": "p-0001", "box": [0, 0, 5, 5]}, headers=h())
    assert r.status_code == 400 and "no page" in r.json()["message"]


def test_serve_refuses_public_host():
    from lodovico import errors as E
    from lodovico.service import serve
    with pytest.raises(E.UsageError):
        serve(host="0.0.0.0")
