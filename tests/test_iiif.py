"""IIIF import against recorded manifests and a pretend library (no network)."""
import json
import socket

import httpx
import pytest
from hypothesis import HealthCheck, given, settings, strategies as st

from lodovico import errors as E, mei
from lodovico.iiif import IIIFError, image_request_url, load_manifest, parse_manifest
from lodovico.importer import import_iiif
from lodovico.limits import Limits
from lodovico.net import AuthRequired, NetworkError, check_url
from lodovico.project import MEI_FILE, Project

from iiif_mock import FIX, Library, bodleian, cookbook_book, jpeg


def test_parse_v2_bodleian():
    m = parse_manifest(json.loads((FIX / "bodleian_v2.json").read_text()), "https://x/m.json")
    assert m.version == 2 and len(m.canvases) == 5
    c = m.canvases[0]
    assert c.service_version == 2 and c.width == 5392 and c.label.startswith("[f. 1")
    assert image_request_url(c, Limits())[0].endswith("/full/full/0/default.jpg")


def test_parse_v3_cookbook():
    m = parse_manifest(json.loads((FIX / "cookbook_book_v3.json").read_text()), "https://x/m.json")
    assert m.version == 3 and len(m.canvases) == 5 and m.canvases[0].label == "Blank page"
    assert image_request_url(m.canvases[0], Limits())[0].endswith("/full/max/0/default.jpg")


def test_parse_v3_without_service_and_harvard_v2():
    m = parse_manifest(json.loads((FIX / "cookbook_simple_v3.json").read_text()), "https://x/m.json")
    assert m.canvases[0].service_id is None and m.canvases[0].image_url.endswith(".png")
    h = parse_manifest(json.loads((FIX / "harvard_v2.json").read_text()), "https://x/h.json")
    assert h.version == 2 and h.canvases


def test_collection_explained():
    with pytest.raises(IIIFError, match="collection"):
        parse_manifest(json.loads((FIX / "cookbook_collection_v3.json").read_text()), "https://x/c.json")


def test_big_canvas_is_scaled_down():
    m = parse_manifest(json.loads((FIX / "bodleian_v2.json").read_text()), "https://x/m.json")
    c = m.canvases[0]
    c.width, c.height = 40000, 40000
    u = image_request_url(c, Limits())[0]
    w = int(u.split("/full/")[1].split(",")[0])
    assert w * w <= Limits().max_pixels and w < 40000


@pytest.mark.parametrize("url,word", [("ftp://a/b", "Only web links"), ("javascript:alert(1)", "Only web links"),
                                      ("file:///etc/passwd", "Only web links"), ("https://u:p@h/x", "user name"),
                                      ("https://h/a b", "spaces"), ("", "empty"), ("https://", "host"),
                                      ("https://h/" + "a" * 5000, "too long")])
def test_check_url(url, word):
    with pytest.raises(NetworkError, match=word):
        check_url(url)


def test_import_v2(project):
    lib = Library()
    url = bodleian(lib)
    rep = import_iiif(project, url, pages="1-2", fetcher=lib.fetcher())
    assert rep.exit_code == 0 and rep.pages_added == 2, rep.to_dict()
    p = Project.open(project.path)
    pg = p.data.pages[0]
    assert pg.iiif.manifest == url and pg.iiif.canvas.endswith(".json") and "/full/full/0/default.jpg" in pg.iiif.image
    raw = (p.path / MEI_FILE).read_bytes()
    assert b'type="iiif-canvas"' in raw and b'type="iiif-manifest"' in raw
    assert mei.schema_errors(raw) == []


def test_import_v3_and_cache(project):
    lib = Library()
    url = cookbook_book(lib)
    rep = import_iiif(project, url, fetcher=lib.fetcher())
    assert rep.pages_added == 5
    n_calls = len(lib.calls)
    # Second project: everything comes from the cache.
    p2 = Project.create(project.path.parent / "second")
    rep = import_iiif(p2, url, pages="2", fetcher=lib.fetcher())
    assert rep.pages_added == 1 and len(lib.calls) == n_calls


def test_info_json_single_image(project):
    lib = Library()
    base = "https://images.example.org/iiif/3/abc"
    lib.json(base + "/info.json", {"@context": "http://iiif.io/api/image/3/context.json", "id": base,
                                   "type": "ImageService3", "profile": "level1", "width": 3000, "height": 4000})
    lib.image_bases.add(base)
    rep = import_iiif(project, base + "/info.json", fetcher=lib.fetcher())
    assert rep.pages_added == 1


def test_html_instead_of_manifest(project):
    lib = Library()
    lib.raw("https://lib.example/viewer/1", headers={"content-type": "text/html"}, body=b"<html>viewer</html>")
    with pytest.raises(NetworkError, match="web page"):
        import_iiif(project, "https://lib.example/viewer/1", fetcher=lib.fetcher())


def test_html_body_with_json_type(project):
    lib = Library()
    lib.raw("https://lib.example/m", headers={"content-type": "text/plain"}, body=b"<!doctype html><p>login</p>")
    with pytest.raises(IIIFError, match="web page"):
        import_iiif(project, "https://lib.example/m", fetcher=lib.fetcher())


def test_auth_required(project):
    lib = Library()
    lib.raw("https://diamm.example/m.json", status=401, headers={"content-type": "application/json"})
    with pytest.raises(AuthRequired, match="sign in"):
        import_iiif(project, "https://diamm.example/m.json", fetcher=lib.fetcher())


def test_image_auth_per_page(project):
    lib = Library()
    url = bodleian(lib)
    m = json.loads((FIX / "bodleian_v2.json").read_text())
    svc = m["sequences"][0]["canvases"][1]["images"][0]["resource"]["service"]["@id"]
    lib.image_override[svc + "/full/full/0/default.jpg"] = (403, {"content-type": "text/html"}, b"no")
    lib.image_override[svc + "/full/max/0/default.jpg"] = (403, {"content-type": "text/html"}, b"no")
    m["sequences"][0]["canvases"][1]["images"][0]["resource"]["@id"] = svc + "/full/full/0/default.jpg"
    lib.json(url, m)
    rep = import_iiif(project, url, pages="1-3", fetcher=lib.fetcher())
    assert rep.pages_added == 2 and rep.exit_code == E.ExitCode.PARTIAL
    assert "sign in" in rep.files[1].message


def test_retries_then_success(project):
    lib = Library()
    url = "https://lib.example/m.json"
    good = (200, {"content-type": "application/json"}, (FIX / "cookbook_book_v3.json").read_bytes())
    lib.seq(url, [(503, {}, b""), (429, {"retry-after": "1"}, b""), good])
    m = json.loads((FIX / "cookbook_book_v3.json").read_text())
    for c in m["items"]:
        lib.image_bases.add(c["items"][0]["items"][0]["body"]["service"][0]["id"])
    slept = []
    rep = import_iiif(project, url, pages="1", fetcher=lib.fetcher(sleep=slept.append))
    assert rep.pages_added == 1 and lib.calls.count(url) == 3 and sum(slept) >= 1


def test_retries_exhausted_timeout(project):
    lib = Library()
    lib.routes["https://slow.example/m.json"] = httpx.ReadTimeout("slow")
    with pytest.raises(NetworkError, match="did not answer in time"):
        import_iiif(project, "https://slow.example/m.json", fetcher=lib.fetcher(retries=2))
    assert lib.calls.count("https://slow.example/m.json") == 3


def test_connection_refused(project):
    lib = Library()
    lib.routes["https://down.example/m.json"] = httpx.ConnectError("refused")
    with pytest.raises(NetworkError, match="could not reach"):
        import_iiif(project, "https://down.example/m.json", fetcher=lib.fetcher(retries=1))


@pytest.mark.parametrize("location,word", [("file:///etc/passwd", "non-web|unsafe"), ("javascript:x", "non-web|unsafe"),
                                           ("ftp://x/y", "non-web|unsafe")])
def test_bad_redirects_refused(project, location, word):
    lib = Library()
    lib.raw("https://lib.example/m.json", status=302, headers={"location": location})
    with pytest.raises(NetworkError, match=word):
        import_iiif(project, "https://lib.example/m.json", fetcher=lib.fetcher())


def test_redirect_loop_and_relative(project):
    lib = Library()
    lib.raw("https://lib.example/a", status=301, headers={"location": "/b"})
    lib.raw("https://lib.example/b", status=302, headers={"location": "https://lib.example/a"})
    with pytest.raises(NetworkError, match="too many"):
        import_iiif(project, "https://lib.example/a", fetcher=lib.fetcher())
    lib2 = Library()
    url = cookbook_book(lib2)
    lib2.raw("https://short.example/x", status=301, headers={"location": url})
    assert import_iiif(project, "https://short.example/x", pages="1", fetcher=lib2.fetcher()).pages_added == 1


def test_size_limits(project, monkeypatch):
    import lodovico.iiif as I
    monkeypatch.setattr(I, "MAX_MANIFEST_BYTES", 1000)
    lib = Library()
    lib.raw("https://lib.example/big", headers={"content-type": "application/json", "content-length": "999999"},
            body=b"{}")
    with pytest.raises(E.TooLarge):
        import_iiif(project, "https://lib.example/big", fetcher=lib.fetcher())
    lib.raw("https://lib.example/big2", headers={"content-type": "application/json"}, body=b" " * 5000 + b"{}")
    with pytest.raises(E.TooLarge):
        import_iiif(project, "https://lib.example/big2", fetcher=lib.fetcher())


def test_image_wrong_type_and_damaged(project):
    lib = Library()
    url = cookbook_book(lib)
    m = json.loads((FIX / "cookbook_book_v3.json").read_text())
    s1 = m["items"][0]["items"][0]["items"][0]["body"]["service"][0]["id"]
    s2 = m["items"][1]["items"][0]["items"][0]["body"]["service"][0]["id"]
    lib.image_override[s1 + "/full/max/0/default.jpg"] = (200, {"content-type": "text/html"}, b"<html/>")
    lib.image_override[s2 + "/full/max/0/default.jpg"] = (200, {"content-type": "image/jpeg"}, jpeg()[:200])
    # Direct image ids from the manifest are the fallbacks; make them fail too.
    for i in (0, 1):
        lib.raw(m["items"][i]["items"][0]["items"][0]["body"]["id"], status=500)
    rep = import_iiif(project, url, pages="1-3", fetcher=lib.fetcher(retries=0))
    st = [f.status for f in rep.files]
    assert st == ["failed", "failed", "ok"], rep.to_dict()
    assert all("Traceback" not in f.message for f in rep.files)


def test_bad_page_selection(project):
    lib = Library()
    url = cookbook_book(lib)
    with pytest.raises(E.BadPageSelection):
        import_iiif(project, url, pages="9", fetcher=lib.fetcher())


@pytest.mark.parametrize("body", [b"not json", b"[1,2,3]", b"[" * 100000, b'{"@type":"sc:Manifest"}',
                                  b'{"type":"Manifest","items":[1,"x",null]}', b"\xff\xfe\x00"])
def test_bad_manifests(project, body):
    lib = Library()
    lib.raw("https://lib.example/m", headers={"content-type": "application/json"}, body=body)
    with pytest.raises(E.LodovicoError):
        import_iiif(project, "https://lib.example/m", fetcher=lib.fetcher())


def test_cancel(project):
    import threading
    from lodovico.worker import Cancelled
    ev = threading.Event()
    ev.set()
    lib = Library()
    url = cookbook_book(lib)
    with pytest.raises(Cancelled):
        import_iiif(project, url, fetcher=lib.fetcher(cancel=ev))


json_leaf = st.one_of(st.none(), st.booleans(), st.integers(), st.floats(), st.text(max_size=20))
json_val = st.recursive(json_leaf, lambda ch: st.one_of(st.lists(ch, max_size=4),
                                                        st.dictionaries(st.sampled_from(
                                                            ["@context", "type", "@type", "items", "id", "@id",
                                                             "sequences", "canvases", "images", "resource",
                                                             "service", "body", "label", "width", "height",
                                                             "profile", "motivation"]), ch, max_size=6)),
                        max_leaves=40)


@settings(max_examples=400, deadline=None, suppress_health_check=list(HealthCheck), database=None)
@given(json_val)
def test_parse_manifest_fuzz(obj):
    try:
        m = parse_manifest(obj, "https://x/m")
        for c in m.canvases:
            image_request_url(c, Limits())
    except E.LodovicoError:
        pass


def _online() -> bool:
    try:
        socket.create_connection(("iiif.io", 443), timeout=3).close()
        return True
    except OSError:
        return False


@pytest.mark.live
def test_live_cookbook_manifest(project):
    if not _online():
        pytest.skip("offline")
    rep = import_iiif(project, "https://iiif.io/api/cookbook/recipe/0001-mvm-image/manifest.json")
    assert rep.pages_added == 1, rep.to_dict()


def test_huge_manifest_page_counts():
    import time
    base = {"@context": "http://iiif.io/api/presentation/3/context.json", "type": "Manifest", "label": "big"}
    canvas = lambda i: {"id": f"https://x/c{i}", "type": "Canvas", "width": 100, "height": 100, "items": [
        {"type": "AnnotationPage", "items": [{"type": "Annotation", "motivation": "painting",
                                               "body": {"id": f"https://x/i{i}.jpg", "type": "Image"}}]}]}
    t = time.monotonic()
    m = parse_manifest({**base, "items": [canvas(i) for i in range(10_000)]}, "https://x/m")
    assert len(m.canvases) == 10_000 and time.monotonic() - t < 5
    with pytest.raises(IIIFError, match="more than"):
        parse_manifest({**base, "items": [canvas(0)] * 20_001}, "https://x/m")
    with pytest.raises(E.BadPageSelection, match="limit"):
        from lodovico.iiif import select
        select(m, None, Limits(max_import_pages=100))
