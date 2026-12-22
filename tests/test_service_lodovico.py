"""Save as / Open .lodovico through the local service."""
import io
import json
import time
import zipfile
from pathlib import Path

import pytest

fastapi = pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from lodovico import ops  # noqa: E402
from lodovico.archive import INFO_NAME, MIMETYPE, MIMETYPE_NAME  # noqa: E402
from lodovico.importer import import_files  # noqa: E402
from lodovico.project import Project  # noqa: E402
from lodovico.service import create_app  # noqa: E402

from conftest import png_bytes  # noqa: E402

TOKEN = "test-token"
H = {"X-Lodovico-Token": TOKEN}


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("LODOVICO_PROJECTS_DIR", str(tmp_path / "Lodovico"))
    with TestClient(create_app(TOKEN), base_url="http://127.0.0.1", raise_server_exceptions=False) as c:
        yield c


@pytest.fixture
def proj(tmp_path, write):
    p = Project.create(tmp_path / "src-proj", title="Book one")
    import_files(p, [write("a.png", png_bytes(200, 150)), write("b.png", png_bytes(100, 80, color=50))])
    p = Project.open(p.path)
    ops.add_region(p, p.data.pages[0].id, (5, 5, 50, 30), label="Cantus")
    return Project.open(p.path)


def wait(client, job, timeout=30):
    t = time.time()
    while time.time() - t < timeout:
        j = client.get(f"/api/jobs/{job['id']}", headers=H).json()
        if j["status"] in ("done", "failed", "cancelled"):
            return j
        time.sleep(0.05)
    raise AssertionError("job did not finish")


def save_as(client, proj):
    h = client.post("/api/session/open", json={"path": str(proj.path)}, headers=H).json()["handle"]
    job = wait(client, client.post(f"/api/p/{h}/export/lodovico", json={}, headers=H).json())
    assert job["status"] == "done", job
    r = client.get(f"/api/exports/{job['result']['download']}", headers=H)
    assert r.status_code == 200
    return job, r


def upload(client, data: bytes, name="x.lodovico"):
    return client.put("/api/archive/upload", params={"name": name}, content=data, headers=H)


def test_save_as_downloads_a_lodovico_file(client, proj):
    job, r = save_as(client, proj)
    assert job["result"]["name"] == "Book one.lodovico"
    assert "attachment" in r.headers["content-disposition"] and "Book%20one.lodovico" in r.headers["content-disposition"]
    z = zipfile.ZipFile(io.BytesIO(r.content))
    assert z.infolist()[0].filename == MIMETYPE_NAME and z.read(MIMETYPE_NAME) == MIMETYPE
    assert client.get(f"/api/exports/{job['result']['download']}", headers=H).status_code == 400   # one-time


def test_save_as_then_open_round_trip(client, proj):
    _, r = save_as(client, proj)
    up = upload(client, r.content, "Book one.lodovico").json()
    assert up["size"] == len(r.content)
    ins = client.post("/api/archive/inspect", json={"upload": up["upload"]}, headers=H).json()
    assert ins["info"]["title"] == "Book one" and ins["info"]["pages"] == 2
    assert Path(ins["suggestion"]).parts[-2:] == ("Lodovico", "Book one")
    job = wait(client, client.post("/api/archive/open", json={"upload": up["upload"], "path": ins["suggestion"]},
                                   headers=H).json())
    assert job["status"] == "done", job
    assert job["result"]["checked"] == 2 and job["result"]["mismatches"] == []
    s = client.post("/api/session/open", json={"path": job["result"]["path"]}, headers=H).json()
    assert len(s["pages"]) == 2 and len(s["regions"]) == 1 and s["regions"][0]["label"] == "Cantus"
    # the upload is cleared once opened
    assert client.post("/api/archive/inspect", json={"upload": up["upload"]}, headers=H).status_code == 400
    assert Project.open(job["result"]["path"]).data.model_dump() == Project.open(proj.path).data.model_dump()


def test_open_into_existing_name_is_refused_with_suggestion(client, proj, tmp_path):
    _, r = save_as(client, proj)
    up = upload(client, r.content).json()
    r2 = client.post("/api/archive/open", json={"upload": up["upload"], "path": str(proj.path)}, headers=H)
    assert r2.status_code == 400 and "never overwritten" in r2.json()["message"]
    assert r2.json()["suggestion"].endswith("src-proj 2")
    assert Project.open(proj.path).data.title == "Book one"
    # the file is kept, so the person can pick another name
    assert client.post("/api/archive/inspect", json={"upload": up["upload"]}, headers=H).status_code == 200


def test_checksum_mismatch_keeps_upload_and_can_be_accepted(client, proj, tmp_path):
    _, r = save_as(client, proj)
    src = proj.data.sources[0].stored
    buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(r.content)) as zin, zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zout:
        for i in zin.infolist():
            data = png_bytes(200, 150, color=3) if i.filename == src else zin.read(i)
            zi = zipfile.ZipInfo(i.filename, date_time=i.date_time)
            zi.compress_type, zi.external_attr = i.compress_type, i.external_attr
            zout.writestr(zi, data)
    up = upload(client, buf.getvalue()).json()
    dest = str(tmp_path / "copy")
    job = wait(client, client.post("/api/archive/open", json={"upload": up["upload"], "path": dest}, headers=H).json())
    assert job["status"] == "failed" and job["error"]["error"] == "ChecksumMismatch"
    assert job["error"]["mismatches"][0]["file"] == src
    job = wait(client, client.post("/api/archive/open", json={"upload": up["upload"], "path": dest,
                                                              "accept_damaged": True}, headers=H).json())
    assert job["status"] == "done" and job["result"]["mismatches"]


@pytest.mark.parametrize("data,status", [
    (b"", 422), (b"not a zip at all", 422), (b"%PDF-1.4 " + b"0" * 50, 422), (b"PK\x03\x04" + b"\x00" * 40, 422),
])
def test_bad_files_get_plain_errors_and_service_survives(client, data, status):
    r = upload(client, data)
    if r.status_code == 200:
        r = client.post("/api/archive/inspect", json={"upload": r.json()["upload"]}, headers=H)
    assert r.status_code in (status, 422), r.text
    assert r.json()["message"] and "Traceback" not in r.text
    assert client.get("/health", headers=H).json()["ok"]


def test_truncated_upload(client, proj):
    _, r = save_as(client, proj)
    up = upload(client, r.content[: len(r.content) // 2]).json()
    r2 = client.post("/api/archive/inspect", json={"upload": up["upload"]}, headers=H)
    assert r2.status_code == 422 and "damaged" in r2.json()["message"]
    assert client.get("/health", headers=H).json()["ok"]


def test_upload_size_limit(client, monkeypatch, proj):
    monkeypatch.setenv("LODOVICO_MAX_ARCHIVE_UPLOAD_BYTES", "1000")
    r = upload(client, b"x" * 5000)
    assert r.status_code == 422 and "larger than the limit" in r.json()["message"]
    # nothing was left behind
    from lodovico.service import transfer_dir
    d = transfer_dir("incoming")
    assert not d.exists() or list(d.iterdir()) == []


def test_zip_bomb_upload(client, tmp_path):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(zipfile.ZipInfo(MIMETYPE_NAME), MIMETYPE, compress_type=zipfile.ZIP_STORED)
        z.writestr(INFO_NAME, json.dumps({"format": "lodovico-project-file", "format_version": 1}))
        z.writestr("manifest.json", "{}")
        z.writestr("derived/big.png", b"\x00" * 60_000_000)
    up = upload(client, buf.getvalue()).json()
    r = client.post("/api/archive/inspect", json={"upload": up["upload"]}, headers=H)
    assert r.status_code == 422 and "zip bomb" in r.json()["message"]
    assert client.get("/health", headers=H).json()["ok"]


def test_newer_format_message(client, proj):
    _, r = save_as(client, proj)
    buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(r.content)) as zin, zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zout:
        for i in zin.infolist():
            data = zin.read(i)
            if i.filename == INFO_NAME:
                data = json.dumps({**json.loads(data), "format_version": 99}).encode()
            zi = zipfile.ZipInfo(i.filename, date_time=i.date_time)
            zi.compress_type = i.compress_type
            zout.writestr(zi, data)
    up = upload(client, buf.getvalue()).json()
    r2 = client.post("/api/archive/inspect", json={"upload": up["upload"]}, headers=H)
    assert r2.status_code == 422 and "newer version of Lodovico" in r2.json()["message"]


def test_hostile_ids_and_paths(client):
    for uid in ["../../etc", "x", "g" * 16, "0" * 16]:
        r = client.post("/api/archive/inspect", json={"upload": uid}, headers=H)
        assert r.status_code == 400
    assert client.get("/api/exports/..%2f..%2fetc", headers=H).status_code in (400, 404)
    assert client.delete("/api/archive/incoming/..", headers=H).status_code in (200, 404, 405)
    assert client.post("/api/archive/open", json={"upload": "0" * 16, "path": ""}, headers=H).status_code == 400


def test_cancel_open_job(client, proj, tmp_path, monkeypatch):
    import lodovico.service as svc
    import lodovico.archive as arc
    _, r = save_as(client, proj)
    up = upload(client, r.content).json()
    real = arc.open_archive

    def slow(*a, **kw):
        cb = kw["progress"]
        for _ in range(200):
            cb(1, 10, "x")
            time.sleep(0.02)
            if kw["cancel"].is_set():
                break
        return real(*a, **kw)
    monkeypatch.setattr(arc, "open_archive", slow)
    dest = tmp_path / "copy"
    job = client.post("/api/archive/open", json={"upload": up["upload"], "path": str(dest)}, headers=H).json()
    time.sleep(0.2)
    assert client.post(f"/api/jobs/{job['id']}/cancel", headers=H).json()["cancelled"]
    assert wait(client, job)["status"] == "cancelled"
    assert not dest.exists()


def test_requires_token(client):
    assert client.put("/api/archive/upload", content=b"x").status_code == 401
    assert client.post("/api/archive/inspect", json={"upload": "0" * 16}).status_code == 401
