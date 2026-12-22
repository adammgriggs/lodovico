"""Robustness of the web API: malformed and hostile requests never crash it or leak internals."""
import json
import string

import pytest
from fastapi.testclient import TestClient
from hypothesis import HealthCheck, given, settings, strategies as st

from lodovico.service import create_app
from conftest import png_bytes

TOKEN = "fuzz-token"
H = {"X-Lodovico-Token": TOKEN, "Content-Type": "application/json"}


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    import os
    base = tmp_path_factory.mktemp("fuzz")
    os.environ["LODOVICO_CONFIG_DIR"] = str(base / "cfg")
    app = create_app(TOKEN)
    with TestClient(app, base_url="http://127.0.0.1", raise_server_exceptions=False) as c:
        h = c.post("/api/session/create", json={"path": str(base / "p"), "title": "F"}, headers=H).json()["handle"]
        up = c.put(f"/api/p/{h}/upload?name=a.png", content=png_bytes(300, 200), headers={"X-Lodovico-Token": TOKEN})
        jid = c.post(f"/api/p/{h}/import/uploads", json={"uploads": [up.json()["upload"]]}, headers=H).json()["id"]
        import time
        for _ in range(400):
            if c.get(f"/api/jobs/{jid}", headers=H).json()["status"] == "done":
                break
            time.sleep(0.05)
        yield c, h


def ok_error(r):
    assert r.status_code < 500 or r.status_code == 507, (r.status_code, r.text[:300])
    if r.status_code >= 400:
        body = r.json()
        assert isinstance(body.get("message"), str) and body["message"]
        assert "Traceback" not in r.text and 'File "' not in r.text


JSON_ROUTES = [
    ("POST", "/api/session/open"), ("POST", "/api/session/create"),
    ("POST", "/api/p/{h}/regions"), ("PATCH", "/api/p/{h}/regions/r-0001"),
    ("POST", "/api/p/{h}/import/paths"), ("POST", "/api/p/{h}/import/uploads"),
    ("POST", "/api/p/{h}/import/iiif"), ("POST", "/api/p/{h}/validate"), ("PUT", "/api/settings"),
    ("POST", "/api/p/{h}/export/training"),
]

MALFORMED = [b"", b"{", b"}", b"[]", b"null", b"0", b'"x"', b"{'a':1}", b'{"box": NaN}', b"\xff\xfe\x00",
             b'{"page": "p-0001", "box": [1e309, 0, 1, 1]}', b'{"box": "1,2,3,4"}',
             b"[" * 50_000 + b"]" * 50_000, b'{"a":' * 20_000 + b"1" + b"}" * 20_000,
             b'{"page": "p-0001", "box": [0,0,10,10], "label": "\\u0000\\u202e\\ud800"}',
             b'{"path": "\\u0000/etc/passwd"}', b'{"path": "' + b"a" * 5000 + b'"}']


@pytest.mark.parametrize("method,route", JSON_ROUTES)
def test_malformed_bodies(env, method, route):
    c, h = env
    for body in MALFORMED:
        r = c.request(method, route.format(h=h), content=body, headers=H)
        ok_error(r)


def test_huge_bodies_refused_early(env):
    c, h = env
    big = b'{"label": "' + b"x" * (2 * 1024 * 1024) + b'"}'
    r = c.post(f"/api/p/{h}/regions", content=big, headers=H)
    assert r.status_code == 413 and r.json()["message"]

    def chunks():  # no Content-Length: counted while reading
        yield b'{"label": "'
        for _ in range(300):
            yield b"x" * 8192
        yield b'"}'
    r = c.post(f"/api/p/{h}/regions", content=chunks(), headers=H)
    assert r.status_code == 413
    r = c.post(f"/api/p/{h}/regions", content=b"{}", headers={**H, "Content-Length": "abc"})
    assert r.status_code in (400, 413)


def test_bad_ids_everywhere(env):
    c, h = env
    bad = ["..", "%2e%2e", "p-0001/../../x", "\u202e", "a" * 300, "-1", "0x10", "p-00a1", "%00", "CON", "*"]
    for b in bad:
        for method, route in [("GET", f"/api/p/{b}"), ("GET", f"/api/p/{h}/pages/{b}/tiles"),
                              ("GET", f"/api/p/{h}/tiles/{b}/0/0_0.jpg"), ("GET", f"/api/p/{h}/tiles/p-0001-{'0'*16}/{b}/0_0.jpg"),
                              ("GET", f"/api/p/{h}/tiles/p-0001-{'0'*16}/1/{b}"), ("DELETE", f"/api/p/{h}/regions/{b}"),
                              ("PATCH", f"/api/p/{h}/regions/{b}"), ("DELETE", f"/api/p/{h}/pages/{b}"),
                              ("GET", f"/api/jobs/{b}"), ("POST", f"/api/jobs/{b}/cancel"),
                              ("GET", f"/static/{b}")]:
            r = c.request(method, route, headers=H, content=b"{}" if method in ("PATCH",) else None)
            assert r.status_code < 500, (method, route, r.status_code, r.text[:200])
            if r.status_code >= 400 and r.headers.get("content-type", "").startswith("application/json"):
                assert r.json().get("message") or r.json().get("detail")


def test_upload_names_are_sanitised(env):
    c, h = env
    for name in ["../../x.png", "CON.png", "a\x00b.png", "\u202egnp.exe", "", "/" * 50, "x" * 1000]:
        r = c.put(f"/api/p/{h}/upload", params={"name": name}, content=b"data", headers={"X-Lodovico-Token": TOKEN})
        assert r.status_code == 200, r.text
        n = r.json()["name"]
        assert "/" not in n and "\\" not in n and "\x00" not in n and "\u202e" not in n and len(n) <= 120


json_values = st.recursive(
    st.none() | st.booleans() | st.integers(-10**12, 10**12) | st.floats(allow_nan=False) | st.text(max_size=30),
    lambda kids: st.lists(kids, max_size=5) | st.dictionaries(st.text(string.ascii_lowercase, max_size=6), kids, max_size=5),
    max_leaves=20)
region_like = st.fixed_dictionaries({}, optional={
    "page": st.sampled_from(["p-0001", "p-9999", "", "x"]) | st.text(max_size=10),
    "box": st.lists(st.floats(allow_nan=True, allow_infinity=True) | st.integers(-10**9, 10**9), max_size=6) | json_values,
    "rotate": st.floats(allow_nan=True, allow_infinity=True) | json_values,
    "label": st.text(max_size=250) | json_values,
    "kind": st.sampled_from(["music", "voice", "bogus", ""]) | json_values,
    "id": st.sampled_from(["r-0001", "r-99999", "bad", None]) | json_values,
    "clip": st.booleans() | json_values,
})


@settings(max_examples=250, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(body=region_like | json_values)
def test_hypothesis_region_bodies(env, body):
    c, h = env
    try:
        raw = json.dumps(body, allow_nan=True)
    except (ValueError, TypeError):
        return
    r = c.post(f"/api/p/{h}/regions", content=raw, headers=H)
    ok_error(r)
    if r.status_code == 200:
        rid = r.json()["id"]
        ok_error(c.patch(f"/api/p/{h}/regions/{rid}", content=raw, headers=H))
        assert c.delete(f"/api/p/{h}/regions/{rid}", headers=H).status_code == 200
    st_ = c.get(f"/api/p/{h}", headers=H)
    assert st_.status_code == 200


symbol_edit = st.fixed_dictionaries({}, optional={
    "cls": st.sampled_from(["note.minima", "note.longa", "rest.brevis", "accid.flat", "dot", "custos", "zz"]) | json_values,
    "pos": st.integers(-40, 40) | st.none() | json_values,
    "heeded": st.booleans() | st.none() | json_values,
    "step": st.integers(-12, 12) | json_values,
    "kind": st.sampled_from(["symbol", "music"]) | json_values,
    "status": st.sampled_from(["confirmed", "suggested"]) | json_values,
    "restore": st.fixed_dictionaries({}, optional={"status": st.sampled_from(["confirmed", "suggested", "x"]),
                                                   "edited": st.sampled_from(["", "2026-12-01T10:00:00Z", "x"]),
                                                   "was": st.sampled_from(["", "note.minima", "zz"]),
                                                   "origin": st.just("x")}) | json_values,
    "edited": st.sampled_from(["", "2026-12-01T10:00:00Z", "nope"]) | json_values,
    "was": st.sampled_from(["", "note.minima", "q"]) | json_values,
})


@pytest.mark.timeout(900)
@settings(max_examples=250, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(body=symbol_edit)
def test_hypothesis_symbol_corrections(env, body):
    """GAB-10: the correction API never crashes and never leaves an invalid project."""
    c, h = env
    r = c.post(f"/api/p/{h}/regions", json={"page": "p-0001", "box": [10, 10, 12, 10], "kind": "symbol",
                                             "cls": "note.minima", "origin": "user"}, headers=H)
    assert r.status_code == 200, r.text
    rid = r.json()["id"]
    raw = json.dumps(body)
    ok_error(c.patch(f"/api/p/{h}/regions/{rid}", content=raw, headers=H))
    ok_error(c.post(f"/api/p/{h}/regions", content=json.dumps({"page": "p-0001", "box": [30, 30, 9, 9],
                                                               "kind": "symbol", **body}), headers=H))
    rd = c.get(f"/api/p/{h}/pages/p-0001/reading", headers=H)
    state = c.get(f"/api/p/{h}", headers=H).json()
    syms = {x["id"] for x in state["regions"] if x["kind"] == "symbol"}
    assert rd.status_code == 200 and set(rd.json()["symbols"]) == syms
    for reg in state["regions"]:
        assert c.delete(f"/api/p/{h}/regions/{reg['id']}", headers=H).status_code == 200


def test_reading_and_export_bad_input(env, tmp_path):
    c, h = env
    for pid in ["p-9999", "x", "..", "p-0001%00"]:
        ok_error(c.get(f"/api/p/{h}/pages/{pid}/reading", headers=H))
    for out in ["relative/dir", "", "\x00", str(tmp_path / "x\x00y"), "~" * 5000]:
        ok_error(c.post(f"/api/p/{h}/export/training", json={"out": out}, headers=H))
    proj_dir = c.get(f"/api/p/{h}", headers=H).json()["summary"].get("path")
    if proj_dir:
        r = c.post(f"/api/p/{h}/export/training", json={"out": proj_dir + "/sources/ds"}, headers=H)
        assert r.status_code == 400


def test_project_still_valid_after_fuzzing(env):
    c, h = env
    jid = c.post(f"/api/p/{h}/validate", json={}, headers=H).json()["id"]
    import time
    for _ in range(200):
        j = c.get(f"/api/jobs/{jid}", headers=H).json()
        if j["status"] != "running" and j["status"] != "queued":
            break
        time.sleep(0.05)
    assert j["status"] == "done" and j["result"]["ok"], j
