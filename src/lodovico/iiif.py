"""IIIF import: Presentation API 2 and 3 manifests, and single Image API services.

Paste a manifest link (or an image service's info.json link), choose pages,
and Lodovico downloads each page image at full resolution (or as large as the
pixel limit allows), caches it, and imports it like any other image. The
manifest link, each page's canvas id and the image URL are kept, and written
into the MEI for provenance.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable

from . import errors as E
from .limits import Limits
from .model import clean_text
from .net import AuthRequired, Fetcher, NetworkError, check_url
from .pagesel import parse_pages

log = logging.getLogger("lodovico.iiif")

JSON_TYPES = ("application/json", "application/ld+json", "text/json", "text/plain",
              "application/octet-stream", "")
IMAGE_TYPES = ("image/jpeg", "image/png", "image/tiff", "image/jpg", "application/octet-stream", "")
MAX_MANIFEST_BYTES = 50 * 1024**2
MAX_CANVASES = 20_000
AUTH_HINTS = ("auth/1/", "auth/0/", "AuthCookieService1", "AuthProbeService2", "AuthAccessService2",
              "AuthLogoutService", "AuthTokenService")


class IIIFError(NetworkError):
    pass


@dataclass
class Canvas:
    index: int
    id: str
    label: str
    width: int | None
    height: int | None
    image_url: str | None          # a direct image URL from the manifest (may be a derivative)
    service_id: str | None         # IIIF Image API base URI
    service_version: int | None    # 2 or 3
    service_profile: str = ""
    max_width: int | None = None
    needs_auth: bool = False


@dataclass
class ManifestInfo:
    url: str
    version: int                    # 2 or 3, or 0 for a bare image service
    label: str
    canvases: list[Canvas] = field(default_factory=list)
    needs_auth: bool = False
    rights: str = ""
    licence_url: str | None = None
    attribution: str = ""

    def rights_record(self) -> dict:
        """Licence details for the project (see model.Rights)."""
        from .vocab import licence_from_url
        lid = licence_from_url(self.licence_url) or licence_from_url(self.rights)
        url = self.licence_url if self.licence_url and re.match(r"^https?://\S+$", self.licence_url) else None
        return {"licence": lid or ("custom" if (url or self.rights) else "unknown"), "licence_url": url,
                "attribution": self.attribution[:500], "source_url": self.url if self.version else None,
                "note": "" if lid else self.rights[:500]}

    def to_dict(self) -> dict:
        return {"url": self.url, "version": self.version, "label": self.label, "needs_auth": self.needs_auth,
                "rights": self.rights, "pages": len(self.canvases),
                "canvases": [asdict(c) for c in self.canvases]}


# ------------------------------------------------------------------ parsing

def _label(v: Any) -> str:
    """IIIF labels: strings (v2), lists, {"@value"} objects, or language maps (v3)."""
    if v is None:
        return ""
    if isinstance(v, str):
        return clean_text(v, 300)
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return clean_text(str(v), 300)
    if isinstance(v, list):
        for item in v:
            s = _label(item)
            if s:
                return s
        return ""
    if isinstance(v, dict):
        if "@value" in v:
            return _label(v["@value"])
        for key in ("en", "none", *sorted(k for k in v if isinstance(k, str))):
            if key in v:
                s = _label(v[key])
                if s:
                    return s
    return ""


def _id(obj: Any) -> str | None:
    if isinstance(obj, str):
        return obj
    if isinstance(obj, dict):
        v = obj.get("id") or obj.get("@id")
        return v if isinstance(v, str) else None
    return None


def _int(v: Any) -> int | None:
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)) and math.isfinite(v) and 0 < v < 10_000_000:
        return int(v)
    if isinstance(v, str) and v.isdigit() and 0 < int(v) < 10_000_000:
        return int(v)
    return None


def _as_list(v: Any) -> list:
    if v is None:
        return []
    return v if isinstance(v, list) else [v]


def _contexts(obj: dict) -> list[str]:
    c = obj.get("@context")
    return [x for x in _as_list(c) if isinstance(x, str)]


def _has_auth(obj: Any, depth: int = 0) -> bool:
    if depth > 6:
        return False
    if isinstance(obj, dict):
        for k in ("profile", "type", "@type", "@context"):
            v = obj.get(k)
            for s in _as_list(v):
                if isinstance(s, str) and any(h in s for h in AUTH_HINTS):
                    return True
        return any(_has_auth(obj.get(k), depth + 1) for k in ("service", "services"))
    if isinstance(obj, list):
        return any(_has_auth(x, depth + 1) for x in obj[:20])
    return False


def _service_info(services: Any) -> tuple[str | None, int | None, str, int | None, bool]:
    """Pick the best IIIF Image API service from a resource's service list."""
    best = (None, None, "", None, False)
    for s in _as_list(services):
        if not isinstance(s, dict):
            continue
        sid = _id(s)
        typ = str(s.get("type") or s.get("@type") or "")
        ctx = " ".join(_contexts(s))
        prof = s.get("profile")
        prof_s = " ".join(p for p in _as_list(prof) if isinstance(p, str))
        ver = None
        if typ == "ImageService3" or "image/3" in ctx or "image/3" in prof_s:
            ver = 3
        elif typ == "ImageService2" or "image/2" in ctx or "image/2" in prof_s or "image/1" in ctx:
            ver = 2
        if sid and ver:
            sid = re.sub(r"/info\.json$", "", sid).rstrip("/")
            maxw = _int(s.get("maxWidth"))
            cand = (sid, ver, prof_s, maxw, _has_auth(s))
            if best[0] is None or ver > (best[1] or 0):
                best = cand
    return best


def _canvas_v2(i: int, c: dict) -> Canvas | None:
    cid = _id(c)
    if not cid:
        return None
    imgs = _as_list(c.get("images"))
    image_url = sid = None
    ver = None
    prof = ""
    maxw = None
    auth = False
    for anno in imgs:
        if not isinstance(anno, dict):
            continue
        res = anno.get("resource")
        if isinstance(res, dict) and (res.get("@type") == "oa:Choice" or "default" in res):
            res = res.get("default") or res
        if not isinstance(res, dict):
            continue
        image_url = _id(res)
        sid, ver, prof, maxw, auth = _service_info(res.get("service"))
        auth = auth or _has_auth(res)
        break
    return Canvas(index=i, id=cid, label=_label(c.get("label")) or f"Page {i + 1}", width=_int(c.get("width")),
                  height=_int(c.get("height")), image_url=image_url, service_id=sid, service_version=ver,
                  service_profile=prof, max_width=maxw, needs_auth=auth)


def _canvas_v3(i: int, c: dict) -> Canvas | None:
    cid = _id(c)
    if not cid:
        return None
    image_url = sid = None
    ver = None
    prof = ""
    maxw = None
    auth = False
    found = False
    for page in _as_list(c.get("items")):
        if not isinstance(page, dict):
            continue
        for anno in _as_list(page.get("items")):
            if not isinstance(anno, dict) or anno.get("motivation") not in ("painting", None):
                continue
            body = anno.get("body")
            if isinstance(body, list):
                body = body[0] if body else None
            if isinstance(body, dict) and body.get("type") == "Choice":
                items = _as_list(body.get("items"))
                body = items[0] if items else None
            if not isinstance(body, dict):
                continue
            image_url = _id(body)
            sid, ver, prof, maxw, auth = _service_info(body.get("service"))
            auth = auth or _has_auth(body)
            found = True
            break
        if found:
            break
    return Canvas(index=i, id=cid, label=_label(c.get("label")) or f"Page {i + 1}", width=_int(c.get("width")),
                  height=_int(c.get("height")), image_url=image_url, service_id=sid, service_version=ver,
                  service_profile=prof, max_width=maxw, needs_auth=auth)


def parse_manifest(obj: Any, url: str) -> ManifestInfo:
    if not isinstance(obj, dict):
        raise IIIFError("The link does not point to a IIIF manifest (the data is not a JSON object).")
    ctx = " ".join(_contexts(obj))
    typ = str(obj.get("type") or obj.get("@type") or "")
    if typ in ("Collection", "sc:Collection"):
        names = [_label(m.get("label")) for m in _as_list(obj.get("items") or obj.get("manifests"))
                 if isinstance(m, dict)][:5]
        raise IIIFError("This link is a collection of several manuscripts, not a single one.",
                        "Open the collection in the library's viewer and copy the manifest link of one item"
                        + (f" (for example: {', '.join(n for n in names if n)})." if any(names) else "."))
    # A bare Image API service (info.json).
    if typ in ("ImageService3", "ImageService2", "iiif:Image") or "api/image/" in ctx:
        ver = 3 if (typ == "ImageService3" or "image/3" in ctx) else 2
        sid = re.sub(r"/info\.json$", "", _id(obj) or url).rstrip("/")
        prof = " ".join(p for p in _as_list(obj.get("profile")) if isinstance(p, str))
        auth = _has_auth(obj.get("service"))
        c = Canvas(index=0, id=sid, label="Image", width=_int(obj.get("width")), height=_int(obj.get("height")),
                   image_url=None, service_id=sid, service_version=ver, service_profile=prof,
                   max_width=_int(obj.get("maxWidth")), needs_auth=auth or _has_auth(obj))
        return ManifestInfo(url=url, version=0, label="IIIF image", canvases=[c], needs_auth=c.needs_auth)
    if typ == "Manifest" or "presentation/3" in ctx:
        raw = _as_list(obj.get("items"))
        version = 3
        maker = _canvas_v3
    elif typ == "sc:Manifest" or "presentation/2" in ctx:
        seqs = [s for s in _as_list(obj.get("sequences")) if isinstance(s, dict)]
        raw = _as_list(seqs[0].get("canvases")) if seqs else []
        version = 2
        maker = _canvas_v2
    else:
        raise IIIFError("The link does not point to a IIIF manifest Lodovico understands.",
                        "Lodovico reads IIIF Presentation API 2 and 3 manifests and Image API info.json links.")
    if len(raw) > MAX_CANVASES:
        raise IIIFError(f"The manifest lists {len(raw):,} pages, more than Lodovico accepts ({MAX_CANVASES:,}).")
    canvases = []
    for i, c in enumerate(raw):
        if isinstance(c, dict):
            cv = maker(len(canvases), c)
            if cv is not None:
                canvases.append(cv)
    if not canvases:
        raise IIIFError("The manifest does not list any pages with images.")
    req = obj.get("requiredStatement")
    rights = _label(obj.get("rights") or obj.get("license") or obj.get("attribution")
                    or (req.get("value") if isinstance(req, dict) else None))
    lic = obj.get("rights") or obj.get("license")
    lic = next((x for x in _as_list(lic) if isinstance(x, str)), None) if not isinstance(lic, str) else lic
    attribution = _label(obj.get("attribution") or (req.get("value") if isinstance(req, dict) else None))
    return ManifestInfo(url=url, version=version, label=_label(obj.get("label")) or "IIIF manifest",
                        canvases=canvases, needs_auth=_has_auth(obj) or any(c.needs_auth for c in canvases),
                        rights=rights, licence_url=lic if isinstance(lic, str) else None, attribution=attribution)


def image_request_url(c: Canvas, limits: Limits, max_width: int | None = None) -> list[str]:
    """URLs to try for a canvas image, best first."""
    urls: list[str] = []
    w, h = c.width, c.height
    want_w = None
    if w and h:
        scale = min(1.0, limits.max_side / max(w, h), math.sqrt(limits.max_pixels / (w * h)))
        if scale < 1.0:
            want_w = max(1, int(w * scale * 0.999))
    if max_width and (want_w is None or max_width < want_w) and (w is None or max_width < w):
        want_w = max_width
    if c.max_width and (want_w is None or c.max_width < want_w):
        want_w = c.max_width
    if c.service_id:
        if want_w:
            urls.append(f"{c.service_id}/full/{want_w},/0/default.jpg")
        else:
            urls.append(f"{c.service_id}/full/{'max' if c.service_version == 3 else 'full'}/0/default.jpg")
            if c.service_version == 2:
                urls.append(f"{c.service_id}/full/max/0/default.jpg")
    if c.image_url and c.image_url not in urls:
        urls.append(c.image_url)
    return urls


# -------------------------------------------------------------------- cache

def cache_dir() -> Path:
    env = os.environ.get("LODOVICO_CACHE_DIR")
    if env:
        return Path(env)
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "Lodovico" / "cache"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / "Lodovico"
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "lodovico"


def _cache_paths(url: str) -> tuple[Path, Path]:
    h = hashlib.sha256(url.encode("utf-8")).hexdigest()
    d = cache_dir() / "iiif" / h[:2]
    return d / f"{h}.bin", d / f"{h}.json"


def _cache_get(url: str) -> tuple[Path, dict] | None:
    data, meta = _cache_paths(url)
    try:
        m = json.loads(meta.read_text("utf-8"))
        if m.get("url") == url and data.is_file() and data.stat().st_size == m.get("size") and \
                hashlib.sha256(data.read_bytes()).hexdigest() == m.get("sha256"):
            return data, m
    except (OSError, ValueError):
        pass
    return None


def _cache_put(url: str, fetched, kind: str) -> Path:
    from .fsio import atomic_write_bytes
    data, meta = _cache_paths(url)
    try:
        data.parent.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise E.storage_error_from_oserror(e, "store the download") from None
    atomic_write_bytes(data, fetched.content, "store the download")
    atomic_write_bytes(meta, json.dumps({
        "url": url, "final_url": fetched.final_url, "content_type": fetched.content_type, "kind": kind,
        "size": len(fetched.content), "sha256": hashlib.sha256(fetched.content).hexdigest(),
        "fetched": time.time()}).encode(), "store the download")
    return data


def prune_cache(max_bytes: int | None = None) -> int:
    """Delete the oldest cached downloads beyond ``max_bytes``. Returns bytes freed."""
    if max_bytes is None:
        try:
            max_bytes = int(os.environ.get("LODOVICO_CACHE_MAX_BYTES", str(10 * 1024**3)))
        except ValueError:
            max_bytes = 10 * 1024**3
    root = cache_dir() / "iiif"
    files = []
    try:
        for f in root.rglob("*.bin"):
            try:
                st = f.stat()
                files.append((st.st_mtime, st.st_size, f))
            except OSError:
                pass
    except OSError:
        return 0
    total = sum(s for _, s, _ in files)
    freed = 0
    for _, size, f in sorted(files):
        if total - freed <= max_bytes:
            break
        try:
            f.unlink()
            f.with_suffix(".json").unlink(missing_ok=True)
            freed += size
        except OSError:
            pass
    return freed


# ------------------------------------------------------------------- fetching

def load_manifest(url: str, fetcher: Fetcher, refresh: bool = False) -> ManifestInfo:
    url = check_url(url)
    hit = None if refresh else _cache_get(url)
    if hit:
        raw = hit[0].read_bytes()
    else:
        f = fetcher.get(url, max_bytes=MAX_MANIFEST_BYTES, what="the IIIF manifest",
                        accept="application/ld+json, application/json;q=0.9, */*;q=0.1",
                        allowed_types=JSON_TYPES)
        raw = f.content
    try:
        obj = json.loads(raw.decode("utf-8-sig"), parse_constant=lambda c: None)
    except (UnicodeDecodeError, ValueError, RecursionError):
        if raw.lstrip()[:1] == b"<":
            raise IIIFError("The link leads to a web page, not a IIIF manifest.",
                            "Look for the IIIF logo or a 'manifest' link in the library's viewer.") from None
        raise IIIFError("The manifest is damaged (it is not valid JSON).") from None
    info = parse_manifest(obj, url)
    if not hit:
        _cache_put(url, f, "manifest")
    return info


@dataclass
class DownloadedPage:
    canvas: Canvas
    path: Path | None
    image_url: str | None
    error: str | None = None
    hint: str | None = None
    from_cache: bool = False


def _download_one(info: ManifestInfo, index: int, fetcher: Fetcher, limits: Limits, *,
                  max_width: int | None, refresh: bool) -> DownloadedPage:
    """Fetch one page image, trying each URL the manifest offers."""
    c = info.canvases[index]
    page = DownloadedPage(canvas=c, path=None, image_url=None)
    last: E.LodovicoError | None = None
    for u in image_request_url(c, limits, max_width):
        try:
            u = check_url(u)
        except NetworkError as e:
            last = e
            continue
        hit = None if refresh else _cache_get(u)
        if hit:
            page.path, page.image_url, page.from_cache = hit[0], u, True
            break
        try:
            f = fetcher.get(u, max_bytes=limits.max_file_bytes, what=f"the image for '{c.label}'",
                            accept="image/jpeg, image/png;q=0.9, image/tiff;q=0.5", allowed_types=IMAGE_TYPES)
        except AuthRequired as e:
            last = e
            break
        except (NetworkError, E.TooLarge, E.LimitExceeded) as e:
            last = e
            continue
        page.path = _cache_put(u, f, "image")
        page.image_url = u
        break
    if page.path is None:
        page.error = last.message if last else f"No image is given for '{c.label}'."
        page.hint = last.hint if last else None
    return page


def download_pages(info: ManifestInfo, indices: list[int], fetcher: Fetcher, limits: Limits, *,
                   max_width: int | None = None, refresh: bool = False,
                   progress: Callable[[int, int, Canvas, str], None] | None = None) -> list[DownloadedPage]:
    """Download the chosen pages, three at a time, and return them in page order.

    Three at once is enough to be quicker than one-by-one, and slow enough
    not to hammer a library. A cancel still stops the Fetcher. Page caps are
    applied earlier, in ``select`` and in the library's own limit.
    """
    from .worker import Cancelled

    n = len(indices)
    out: list[DownloadedPage | None] = [None] * n
    workers = 1 if n <= 1 else min(3, n)
    done = 0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futs = {pool.submit(_download_one, info, i, fetcher, limits,
                            max_width=max_width, refresh=refresh): pos
                for pos, i in enumerate(indices)}
        try:
            for fut in as_completed(futs):
                pos = futs[fut]
                page = fut.result()
                out[pos] = page
                done += 1
                if progress:
                    progress(done, n, page.canvas, "ok" if page.path else "failed")
        except Cancelled:
            for fut in futs:
                fut.cancel()
            raise
    prune_cache()
    return [p for p in out if p is not None]


def select(info: ManifestInfo, pages: str | None, limits: Limits) -> list[int]:
    idx = parse_pages(pages, len(info.canvases))
    if len(idx) > limits.max_import_pages:
        raise E.BadPageSelection(f"That is {len(idx):,} pages at once; the limit for one import is "
                                 f"{limits.max_import_pages:,}.", "Import the manuscript in parts.")
    return idx
