"""A pretend IIIF library for tests: serves recorded manifests and makes images on request."""
from __future__ import annotations

import io
import json
import re
from pathlib import Path

import httpx

FIX = Path(__file__).parent / "fixtures" / "iiif"


def jpeg(w=120, h=180, color=(200, 190, 160)) -> bytes:
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (w, h), color).save(buf, format="JPEG")
    return buf.getvalue()


def _color(url: str):
    import hashlib
    h = hashlib.sha256(url.encode()).digest()
    return (h[0], h[1], h[2])


class Library:
    """Routes: exact URL -> handler, plus a generic IIIF image route for known service bases."""

    def __init__(self):
        self.routes: dict[str, object] = {}
        self.calls: list[str] = []
        self.image_bases: set[str] = set()
        self.image_override: dict[str, object] = {}

    def json(self, url, obj_or_file, status=200, ctype="application/json"):
        body = obj_or_file if isinstance(obj_or_file, (bytes, str)) else json.dumps(obj_or_file)
        if isinstance(obj_or_file, str) and obj_or_file.endswith(".json") and (FIX / obj_or_file).exists():
            body = (FIX / obj_or_file).read_bytes()
        self.routes[url] = (status, {"content-type": ctype}, body if isinstance(body, bytes) else body.encode())

    def raw(self, url, status=200, headers=None, body=b""):
        self.routes[url] = (status, headers or {}, body)

    def seq(self, url, responses):
        self.routes[url] = list(responses)

    def handler(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        self.calls.append(url)
        r = self.routes.get(url)
        if isinstance(r, list):
            r = r.pop(0) if len(r) > 1 else r[0]
        if callable(r):
            return r(request)
        if isinstance(r, Exception):
            raise r
        if r is not None:
            status, headers, body = r
            return httpx.Response(status, headers=headers, content=body)
        for base in self.image_bases:
            m = re.match(re.escape(base) + r"/full/([^/]+)/0/default\.jpg$", url)
            if m:
                if url in self.image_override:
                    o = self.image_override[url]
                    if isinstance(o, Exception):
                        raise o
                    if isinstance(o, tuple):
                        return httpx.Response(o[0], headers=o[1], content=o[2])
                    return o
                size = m.group(1)
                w = int(size.rstrip(",")) if size.rstrip(",").isdigit() else 120
                w = min(w, 400)
                return httpx.Response(200, headers={"content-type": "image/jpeg"}, content=jpeg(w, int(w * 1.5),
                                                                                       color=_color(url)))
        return httpx.Response(404, headers={"content-type": "text/plain"}, content=b"not found")

    def transport(self):
        return httpx.MockTransport(self.handler)

    def fetcher(self, **kw):
        from lodovico.net import Fetcher
        kw.setdefault("sleep", lambda s: None)
        kw.setdefault("backoff", 0.001)
        return Fetcher(transport=self.transport(), **kw)


def bodleian(lib: Library) -> str:
    url = "https://iiif.bodleian.ox.ac.uk/iiif/manifest/e32a277e-91e2-4a6d-8ba6-cc4bad230410.json"
    lib.json(url, "bodleian_v2.json")
    m = json.loads((FIX / "bodleian_v2.json").read_text())
    for c in m["sequences"][0]["canvases"]:
        lib.image_bases.add(c["images"][0]["resource"]["service"]["@id"])
    return url


def cookbook_book(lib: Library) -> str:
    url = "https://iiif.io/api/cookbook/recipe/0009-book-1/manifest.json"
    lib.json(url, "cookbook_book_v3.json")
    m = json.loads((FIX / "cookbook_book_v3.json").read_text())
    for c in m["items"]:
        lib.image_bases.add(c["items"][0]["items"][0]["body"]["service"][0]["id"])
    return url


def onb_gabrieli(lib: Library) -> str:
    """The ÖNB's 1597 Gabrieli Cantus (recorded manifest, 74 canvases; images are made up)."""
    url = "https://api.onb.ac.at/iiif/presentation/v3/manifest/13219345"
    lib.json(url, "onb_gabrieli_1597_v3.json")
    m = json.loads((FIX / "onb_gabrieli_1597_v3.json").read_text())
    for c in m["items"]:
        lib.image_bases.add(c["items"][0]["items"][0]["body"]["service"][0]["id"])
    return url
