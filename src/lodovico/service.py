"""The local service: the web screens, and the same operations as the command line.

Recognition profiles and metrics are served here too: list, branch, rename,
reset, choose a profile for a project or a source, and read the stored counts.

Safety:
* It only listens on this computer (127.0.0.1 / ::1 / localhost).
* Every request needs the access token: either the X-Lodovico-Token header, or
  the session cookie the browser receives when it opens the start link printed
  at start-up. Changes made with the cookie also need the X-Lodovico-CSRF header,
  which other web sites cannot send.
* Requests addressed to other host names are refused (DNS rebinding), and the
  live-update connection (WebSocket) checks the page's origin.
* Request bodies are size-limited; errors come back as plain-language JSON.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import shutil
import sys
import threading
import time
import uuid
from importlib import resources
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from pydantic import BaseModel, Field

from . import __version__, ops, tiles
from . import errors as E
from .fsio import atomic_write_bytes, sanitize_filename
from .importer import import_files, import_iiif
from .jobs import Job, JobManager
from .limits import Limits
from .project import Project

log = logging.getLogger("lodovico.service")
LOOPBACK = {"127.0.0.1", "::1", "localhost"}
COOKIE = "lodovico_session"
MAX_JSON_BODY = 1024 * 1024
_STATUS = {E.ExitCode.USAGE: 400, E.ExitCode.BAD_INPUT: 422, E.ExitCode.PROJECT_PROBLEM: 404,
           E.ExitCode.BUSY: 409, E.ExitCode.PARTIAL: 207, E.ExitCode.STORAGE: 507,
           E.ExitCode.LIMIT: 413, E.ExitCode.INTERRUPTED: 499}
HANDLE_RE = re.compile(r"^[0-9a-f]{12}$")
PAGE_RE = re.compile(r"^p-\d{4,9}$")
REGION_RE = re.compile(r"^r-\d{4,9}$")
BOOK_RE = re.compile(r"^bk-\d{4,9}$")
PIECE_RE = re.compile(r"^pc-\d{4,9}$")
HOLDING_RE = re.compile(r"^so-\d{4,9}$")
TILEKEY_RE = re.compile(r"^p-\d{4,9}-[0-9a-f]{16}$")
PROFILE_RE = re.compile(r"^(base|pr-\d{4,9})$")
SYLLABLE_RE = re.compile(r"^sy-\d{4,9}$")
UPLOAD_RE = re.compile(r"^[0-9a-f]{16}$")


def config_dir() -> Path:
    env = os.environ.get("LODOVICO_CONFIG_DIR")
    if env:
        return Path(env)
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming") / "Lodovico"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Lodovico"
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "lodovico"


def projects_dir() -> Path:
    """Where projects opened from a .lodovico file go unless the person chooses another place."""
    from .fsio import projects_dir as folder
    return folder()


def transfer_dir(kind: str) -> Path:
    """Scratch space for files being uploaded (.lodovico to open) or prepared for download."""
    return config_dir() / "transfers" / kind


TRANSFER_MAX_AGE = 2 * 3600
MAX_PENDING_UPLOADS = 5


def clean_transfers(kind: str, *, keep: int | None = None) -> None:
    """Remove old or surplus scratch files; never raises."""
    try:
        base = transfer_dir(kind)
        items = sorted((p for p in base.iterdir() if p.is_dir()), key=lambda p: p.stat().st_mtime, reverse=True)
    except OSError:
        return
    now = time.time()
    for i, p in enumerate(items):
        try:
            if now - p.stat().st_mtime > TRANSFER_MAX_AGE or (keep is not None and i >= keep):
                shutil.rmtree(p, ignore_errors=True)
        except OSError:
            pass


# --------------------------------------------------------------- request models

class NewProject(BaseModel):
    path: str = Field(min_length=1, max_length=4096)
    title: str = Field(default="", max_length=300)


class OpenProject(BaseModel):
    path: str = Field(min_length=1, max_length=4096)


class ImportRequest(BaseModel):
    project: str = Field(min_length=1, max_length=4096)
    files: list[str] = Field(min_length=1, max_length=1000)
    pages: str | None = Field(default=None, max_length=10_000)
    dpi: int | None = Field(default=None, ge=10, le=1200)
    holding: str | None = Field(default=None, max_length=20)


class PathImport(BaseModel):
    files: list[str] = Field(min_length=1, max_length=1000)
    pages: str | None = Field(default=None, max_length=10_000)
    dpi: int | None = Field(default=None, ge=10, le=1200)
    holding: str | None = Field(default=None, max_length=20)


class UploadImport(BaseModel):
    uploads: list[str] = Field(min_length=1, max_length=1000)
    pages: str | None = Field(default=None, max_length=10_000)
    dpi: int | None = Field(default=None, ge=10, le=1200)
    holding: str | None = Field(default=None, max_length=20)


class IIIFImport(BaseModel):
    url: str = Field(min_length=1, max_length=4096)
    pages: str | None = Field(default=None, max_length=10_000)
    max_width: int | None = Field(default=None, ge=100, le=100_000)
    holding: str | None = Field(default=None, max_length=20)


class RegionRequest(BaseModel):
    project: str = Field(min_length=1, max_length=4096)
    page: str = Field(min_length=1, max_length=40)
    box: list[float] = Field(min_length=4, max_length=4)
    rotate: float = 0.0
    label: str = Field(default="", max_length=200)
    kind: str = Field(default="music", max_length=20)
    clip: bool = False


class RegionCreate(BaseModel):
    page: str = Field(min_length=1, max_length=40)
    box: list[float] = Field(min_length=4, max_length=4)
    rotate: float = 0.0
    label: str = Field(default="", max_length=200)
    kind: str = Field(default="music", max_length=20)
    clip: bool = False
    id: str | None = Field(default=None, max_length=20)
    cls: str = Field(default="", max_length=60)
    status: str = Field(default="confirmed", max_length=20)
    confidence: float | None = Field(default=None, ge=0, le=1)
    origin: str = Field(default="", max_length=40)
    pos: int | None = Field(default=None, ge=-12, le=20)
    heeded: bool | None = None
    key_signature: bool | None = None                         # null = follow Lodovico's reading
    stem_up: bool | None = None                               # null = follow the printed stem
    edited: str | None = Field(default=None, max_length=40)
    was: str = Field(default="", max_length=60)
    intent: str = Field(default="", max_length=20)
    clef_change: bool = False


class RestoreFields(BaseModel):
    status: str | None = Field(default=None, max_length=20)
    edited: str | None = Field(default=None, max_length=40)
    was: str | None = Field(default=None, max_length=60)
    intent: str | None = Field(default=None, max_length=20)


class RegionUpdate(BaseModel):
    project: str | None = Field(default=None, max_length=4096)
    box: list[float] | None = Field(default=None, min_length=4, max_length=4)
    rotate: float | None = None
    label: str | None = Field(default=None, max_length=200)
    kind: str | None = Field(default=None, max_length=20)
    clip: bool = False
    cls: str | None = Field(default=None, max_length=60)
    status: str | None = Field(default=None, max_length=20)
    pos: int | None = Field(default=None, ge=-12, le=20)      # null = back to the measured position
    heeded: bool | None = None                                # null = back to the default
    key_signature: bool | None = None                         # true / false / null = follow the reading
    stem_up: bool | None = None                               # true / false / null = follow the printed stem
    step: int | None = Field(default=None, ge=-8, le=8)       # pitch step from the current position
    restore: RestoreFields | None = None                      # undo: put provenance back exactly
    intent: str | None = Field(default=None, max_length=20)   # reading (misread) or emendation (source is wrong)
    clef_change: bool | None = None                           # a clef marked as a real change of clef


class PieceUpdate(BaseModel):
    title: str | None = Field(default=None, max_length=300)
    composer: str | None = Field(default=None, max_length=300)
    parts: int | None = Field(default=None, ge=1, le=64)
    part: str | None = Field(default=None, max_length=200)
    imprint: str | None = Field(default=None, max_length=300)
    year: str | None = Field(default=None, max_length=40)
    place: str | None = Field(default=None, max_length=200)
    library: str | None = Field(default=None, max_length=300)
    shelfmark: str | None = Field(default=None, max_length=200)
    notes: str | None = Field(default=None, max_length=2000)
    language: str | None = Field(default=None, max_length=80)


class TrainingExport(BaseModel):
    out: str = Field(min_length=1, max_length=4096)
    allow_non_commercial: bool = False
    include_unknown: bool = False
    include_suggested: bool = False


class Suggestions(BaseModel):
    action: str = Field(pattern="^(accept|reject)$")
    ids: list[str] | None = Field(default=None, max_length=10_000)
    page: str | None = Field(default=None, max_length=40)
    min_confidence: float | None = Field(default=None, ge=0, le=1)
    kind: str | None = Field(default=None, max_length=20)


class DetectRequest(BaseModel):
    pages: list[str] | None = Field(default=None, max_length=10_000)
    suggest: bool = True


class SymbolsRequest(BaseModel):
    pages: list[str] | None = Field(default=None, max_length=10_000)
    threshold: float = Field(default=0.3, ge=0.05, le=0.95)
    recogniser: str | None = Field(default=None, max_length=20)


class ReaderUpdate(BaseModel):
    recogniser: str | None = Field(default=None, max_length=20)
    learn: bool | None = None


class StaffCheckRequest(BaseModel):
    page: str = Field(min_length=1, max_length=40)
    staff: int = Field(ge=1, le=400)
    checked: bool = True


class ProfileCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=500)
    parent_id: str | None = Field(default="base", max_length=20)
    blank: bool = False


class ProfileRename(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=500)


class ProfileSelect(BaseModel):
    profile_id: str = Field(min_length=1, max_length=20)
    source_id: str | None = Field(default=None, max_length=20)


class TuneRequest(BaseModel):
    auto_branch: bool = False


class UnderlayRead(BaseModel):
    language: str | None = Field(default=None, max_length=80)


class UnderlayEdit(BaseModel):
    text: str | None = Field(default=None, max_length=80)
    hyphen_after: bool | None = None
    extends_word: bool | None = None
    split_at: int | None = Field(default=None, ge=1, le=79)


class UnderlayReconnect(BaseModel):
    note_id: str = Field(min_length=1, max_length=20)


class TurnRequest(BaseModel):
    degrees: Literal[90, 180, 270]


class RightsUpdate(BaseModel):
    licence: str = Field(min_length=1, max_length=40)
    licence_url: str = Field(default="", max_length=2000)
    attribution: str = Field(default="", max_length=500)
    source_url: str = Field(default="", max_length=2000)
    commercial: bool | None = None
    note: str = Field(default="", max_length=500)
    sources: list[str] | None = Field(default=None, max_length=10_000)


class ExportLodovico(BaseModel):
    name: str = Field(default="", max_length=200)


class ExportMscz(BaseModel):
    page: str | None = Field(default=None, max_length=40)
    piece: str | None = Field(default=None, max_length=200)
    working: bool = False
    name: str = Field(default="", max_length=200)
    title: str = Field(default="", max_length=300)
    label: str = Field(default="Voice", max_length=80)


class BookCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    holding: str | None = Field(default=None, max_length=20)


class HoldingCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    kind: str = Field(default="print", max_length=20)
    siglum: str = Field(default="", max_length=200)
    profile_id: str = Field(default="", max_length=20)


class HoldingPatch(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    kind: str | None = Field(default=None, max_length=20)
    siglum: str | None = Field(default=None, max_length=200)
    profile_id: str | None = Field(default=None, max_length=20)


class BookRename(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class BookMove(BaseModel):
    holding: str = Field(min_length=1, max_length=20)


class BookOrder(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=500)


class PageMeta(BaseModel):
    label: str | None = Field(default=None, max_length=300)
    kind: str | None = Field(default=None, max_length=20)


class PageMove(BaseModel):
    pages: list[str] = Field(min_length=1, max_length=5000)
    book: str = Field(min_length=1, max_length=20)
    index: int | None = Field(default=None, ge=0, le=100_000)


class PageOrder(BaseModel):
    book: str = Field(min_length=1, max_length=20)
    pages: list[str] = Field(min_length=1, max_length=5000)


class PieceCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    pages: list[str] | None = Field(default=None, max_length=5000)


class PiecePatch(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    pages: list[str] | None = Field(default=None, max_length=5000)
    add: list[str] | None = Field(default=None, max_length=5000)
    remove: list[str] | None = Field(default=None, max_length=5000)


class WorkingUpdate(BaseModel):
    pages: list[str] | None = Field(default=None, max_length=20000)
    add: list[str] | None = Field(default=None, max_length=5000)
    remove: list[str] | None = Field(default=None, max_length=5000)
    piece: str | None = Field(default=None, max_length=200)


class ArchiveRef(BaseModel):
    upload: str = Field(min_length=1, max_length=40)


class ArchiveOpen(BaseModel):
    upload: str = Field(min_length=1, max_length=40)
    path: str = Field(min_length=1, max_length=4096)
    accept_damaged: bool = False


class ValidateRequest(BaseModel):
    repair: bool = False


# --------------------------------------------------------------- ASGI body limit

class BodyLimit:
    """Refuse request bodies larger than the limit, counting real bytes (not just headers)."""

    def __init__(self, app, limit: int, upload_limit: int):
        self.app = app
        self.limit = limit
        self.upload_limit = upload_limit

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        limit = self.upload_limit if scope.get("path", "").endswith("/upload") else self.limit
        for k, v in scope.get("headers", []):
            if k == b"content-length":
                try:
                    if int(v) > limit:
                        return await _too_large(send)
                except ValueError:
                    return await _too_large(send)
        if limit == self.upload_limit:
            return await self.app(scope, receive, send)   # the upload route streams to disk with its own check
        # Read the whole (small) body first, so an oversized one is refused cleanly.
        chunks, size = [], 0
        while True:
            msg = await receive()
            if msg["type"] == "http.disconnect":
                return
            body = msg.get("body", b"")
            size += len(body)
            if size > limit:
                return await _too_large(send)
            chunks.append(body)
            if not msg.get("more_body"):
                break
        data = b"".join(chunks)
        sent = False

        async def replay():
            nonlocal sent
            if not sent:
                sent = True
                return {"type": "http.request", "body": data, "more_body": False}
            return await receive()

        await self.app(scope, replay, send)


async def _too_large(send):
    body = json.dumps({"error": "TooLarge", "message": "The request is too large."}).encode()
    await send({"type": "http.response.start", "status": 413,
                "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
    await send({"type": "http.response.body", "body": body})


# --------------------------------------------------------------------- the app

def _static_dir() -> Path:
    return Path(str(resources.files("lodovico") / "web" / "static"))


LOCKED_PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>Lodovico</title>
<style>body{font-family:system-ui,sans-serif;max-width:40em;margin:4em auto;padding:0 1em;color:#222}</style></head>
<body><h1>Lodovico</h1><p>To open Lodovico, use the link that was printed when you started it
(it looks like <code>http://127.0.0.1:8765/?token=…</code>).</p>
<p>If you closed that window, stop Lodovico (Ctrl+C) and start it again with <code>lodovico serve</code>.</p></body></html>"""


def create_app(token: str | None = None, *, fetcher_factory=None, workers: int = 2) -> FastAPI:
    token = token or os.environ.get("LODOVICO_TOKEN") or secrets.token_urlsafe(24)
    session_secret = hmac.new(token.encode(), b"lodovico-session", hashlib.sha256).hexdigest()
    @contextlib.asynccontextmanager
    async def lifespan(_app):
        _app.state.loop = asyncio.get_running_loop()
        clean_transfers("incoming")
        clean_transfers("exports")
        yield
        _app.state.jobs.shutdown()

    app = FastAPI(title="Lodovico local service", version=__version__, docs_url=None, redoc_url=None,
                  openapi_url=None, lifespan=lifespan)
    app.state.token = token
    jobs = JobManager(workers=workers)
    app.state.jobs = jobs
    handles: dict[str, Path] = {}
    handles_lock = threading.Lock()
    ws_clients: set[asyncio.Queue] = set()
    app.state.loop = None

    def broadcast(event: dict) -> None:
        loop = app.state.loop
        if loop is None:
            return
        for q in list(ws_clients):
            try:
                loop.call_soon_threadsafe(q.put_nowait, event)
            except RuntimeError:
                pass

    jobs.listeners.append(broadcast)


    # ------------------------------------------------------------- guard
    def _host_ok(request_host: str | None) -> bool:
        host = (request_host or "").strip().lower()
        if host.startswith("["):
            host = host[1:].split("]", 1)[0]
        else:
            host = host.rsplit(":", 1)[0]
        return host in LOOPBACK

    def _cookie_ok(value: str | None) -> bool:
        return bool(value) and hmac.compare_digest(value.encode(), session_secret.encode())

    @app.middleware("http")
    async def guard(request: Request, call_next):
        if not _host_ok(request.headers.get("host")):
            return JSONResponse({"error": "Forbidden", "message": "This service only answers this computer."},
                                status_code=403)
        path = request.url.path
        if path.startswith("/static/") or path == "/favicon.ico":
            return await call_next(request)
        if path in ("/", "/index.html"):
            q = request.query_params.get("token")
            if q is not None:
                if hmac.compare_digest(q.encode(), token.encode()):
                    resp = RedirectResponse("/", status_code=303)
                    resp.set_cookie(COOKIE, session_secret, httponly=True, samesite="strict", path="/")
                    return resp
                return HTMLResponse(LOCKED_PAGE, status_code=401)
            if not _cookie_ok(request.cookies.get(COOKIE)):
                return HTMLResponse(LOCKED_PAGE, status_code=401)
            return await call_next(request)
        header = request.headers.get("x-lodovico-token", "")
        by_header = bool(header) and hmac.compare_digest(header.encode(), token.encode())
        by_cookie = _cookie_ok(request.cookies.get(COOKIE))
        if not (by_header or by_cookie):
            return JSONResponse({"error": "Unauthorized", "message": "Missing or wrong access token."},
                                status_code=401)
        if not by_header and request.method not in ("GET", "HEAD") and request.headers.get("x-lodovico-csrf") != "1":
            return JSONResponse({"error": "Forbidden", "message": "Missing safety header."}, status_code=403)
        try:
            return await call_next(request)
        except E.LodovicoError as e:
            return JSONResponse(e.to_dict(), status_code=_STATUS.get(e.exit_code, 500))
        except Exception:  # noqa: BLE001
            log.exception("unexpected error in service")
            return JSONResponse({"error": "Unexpected", "message": "Something unexpected went wrong; "
                                 "details are in the log."}, status_code=500)

    @app.exception_handler(E.LodovicoError)
    async def lodovico_error(_request: Request, e: E.LodovicoError):
        return JSONResponse(e.to_dict(), status_code=_STATUS.get(e.exit_code, 500))

    @app.exception_handler(StarletteHTTPException)
    async def http_error(_request: Request, e: StarletteHTTPException):
        plain = {400: "The request was not understood (it may be damaged or not valid JSON).",
                 404: "Not found.", 405: "That action is not possible here.", 413: "The request is too large.",
                 415: "That kind of content is not accepted here."}
        return JSONResponse({"error": "HTTPError", "message": plain.get(e.status_code, "The request failed.")},
                            status_code=e.status_code, headers=getattr(e, "headers", None))

    @app.exception_handler(RequestValidationError)
    async def bad_request(_request: Request, e: RequestValidationError):
        problems = []
        for err in e.errors()[:10]:
            loc = ".".join(str(x) for x in err.get("loc", []) if x != "body")
            problems.append(f"{loc or 'request'}: {err.get('msg')}")
        return JSONResponse({"error": "UsageError", "message": "The request was not understood.",
                             "hint": "; ".join(problems)[:1000]}, status_code=400)

    # ----------------------------------------------------------- helpers
    def _handle_for(path: Path) -> str:
        key = str(path.resolve())
        h = hashlib.sha256(key.encode("utf-8", "surrogatepass")).hexdigest()[:12]
        with handles_lock:
            handles[h] = path.resolve()
        return h

    def _project(h: str) -> Project:
        if not HANDLE_RE.match(h or ""):
            raise E.ProjectNotFound("That project is not open.", "Open it again from the Project menu.")
        with handles_lock:
            path = handles.get(h)
        if path is None:
            raise E.ProjectNotFound("That project is not open (Lodovico may have been restarted).",
                                    "Open it again from the Project menu.")
        return Project.open(path)

    def _changed(h: str, proj: Project | None = None) -> None:
        try:
            gen = (proj or _project(h)).data.generation
        except E.LodovicoError:
            gen = None
        jobs.notify_event({"type": "project", "handle": h, "generation": gen})

    def _remember(path: Path, title: str) -> None:
        try:
            f = config_dir() / "recent.json"
            items = []
            with contextlib.suppress(OSError, ValueError):
                items = json.loads(f.read_text("utf-8"))
                if not isinstance(items, list):
                    items = []
            items = [i for i in items if isinstance(i, dict) and i.get("path") != str(path)]
            items.insert(0, {"path": str(path), "title": title[:300], "opened": time.time()})
            f.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_bytes(f, json.dumps(items[:20], ensure_ascii=False).encode(), "remember recent projects")
        except (E.LodovicoError, OSError):
            log.warning("could not update recent projects")

    def _tile_dir(proj: Project, page) -> Path:
        return proj.path / "tiles" / tiles.tile_key(page.id, page.image_sha256)

    def _state(h: str, proj: Project) -> dict:
        d = proj.data
        pages = []
        for p in d.pages:
            key = tiles.tile_key(p.id, p.image_sha256)
            ready = (proj.path / "tiles" / key / "info.json").is_file()
            from .detect import analysis_file
            pages.append({**p.model_dump(), "tileKey": key, "tilesReady": ready,
                          "hasLayout": analysis_file(proj, p).is_file(),
                          "rejected": sum(1 for j in d.rejections if j.page_id == p.id)})
        from .symbols.learn import reader_status
        from .thumbs import thumb_file
        for row, p in zip(pages, d.pages):
            try:
                row["thumbReady"] = thumb_file(proj, p.id).is_file()
            except (OSError, E.LodovicoError):
                row["thumbReady"] = False
        return {"handle": h, "summary": proj.summary(), "pages": pages,
                "books": [b.model_dump() for b in d.books],
                "holdings": [s.model_dump() for s in d.holdings],
                "pieces": [pc.model_dump() for pc in d.pieces],
                "working": list(d.working),
                "sources": [{"id": s.id, "name": s.original_name,
                             "rights": s.rights.model_dump() if s.rights else None} for s in d.sources],
                "regions": [r.model_dump() for r in d.regions], "openings": [o.model_dump() for o in d.openings],
                "reader": reader_status(proj),
                "profile_id": getattr(d, "profile_id", "base"),
                "staff_checks": [c.model_dump() for c in d.staff_checks],
                "underlay": [s.model_dump() for s in getattr(d, "underlay", [])]}

    def _queue_thumbs(h: str, proj: Project) -> None:
        """Small pictures of the pages, in the background, one page at a time."""
        from .thumbs import pending
        if not pending(proj):
            return

        def run(job: Job):
            from .thumbs import generate, pending as still
            made = 0
            while not job.cancel.is_set():
                current = _project(h)
                if not still(current):
                    break

                def progress(done, total):
                    jobs.progress(job, done, total, f"Page pictures: {done} of {total}")
                    if done == total or done % 12 == 0:
                        jobs.notify_event({"type": "thumbs", "handle": h, "done": done, "total": total})

                part = generate(current, cancel=job.cancel, progress=progress)
                made += int(part.get("made") or 0)
                if part.get("cancelled") or not part.get("made"):
                    break
            jobs.notify_event({"type": "thumbs", "handle": h, "done": made, "total": made})
            return {"made": made}

        jobs.submit("thumbs", "Making small pictures of the pages", run, handle=h, key=f"thumbs:{h}")

    def _pages_to_read(proj: Project, requested: list[str] | None) -> list[str]:
        from .collation import require_working_page
        pids = list(proj.data.working) if requested is None else list(requested)
        if not pids:
            raise E.UsageError(
                "The working set is empty, so nothing was read.",
                "Choose the pages of the piece you are editing. Recognition runs only on those pages.")
        for pid in pids:
            if not isinstance(pid, str) or not PAGE_RE.match(pid):
                raise E.UsageError(f"There is no page '{str(pid)[:40]}' in this project.")
            require_working_page(proj, pid)
        return pids

    def _queue_pyramid(h: str, proj: Project, page) -> Job:
        out = _tile_dir(proj, page)
        src = proj.file(page.image)
        lim = proj.limits

        def run(job: Job):
            from .worker import run_isolated
            if tiles.read_info(out):
                return tiles.read_info(out)
            out.parent.mkdir(parents=True, exist_ok=True)

            def on_msg(kind, payload):
                if kind == "total":
                    jobs.progress(job, 0, payload, "Preparing zoom levels")
                elif kind == "progress":
                    jobs.progress(job, payload)

            res = run_isolated("lodovico.tiles:build_pyramid",
                               {"src": str(src), "out_dir": str(out), "limits": lim.to_dict()},
                               total_timeout=lim.worker_timeout_s * 2, idle_timeout=lim.worker_page_timeout_s,
                               memory_bytes=lim.worker_memory_bytes, on_message=on_msg, cancel=job.cancel).result
            jobs.notify_event({"type": "tiles", "handle": h, "page": page.id})
            return res

        return jobs.submit("tiles", f"Preparing page {page.label} for viewing", run, handle=h,
                           key=f"tiles:{out}")

    # ------------------------------------------------------------ pages (UI)
    @app.get("/", include_in_schema=False)
    @app.get("/index.html", include_in_schema=False)
    def index():
        f = _static_dir() / "index.html"
        if not f.is_file():
            return HTMLResponse("<p>The Lodovico screens are not built. Run <code>npm run build</code> in web/.</p>",
                                status_code=500)
        return HTMLResponse(f.read_text("utf-8"), headers={"Cache-Control": "no-store"})

    @app.get("/favicon.ico", include_in_schema=False)
    def favicon():
        return Response(status_code=204)

    @app.get("/static/{name:path}", include_in_schema=False)
    def static(name: str):
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,100}(/[A-Za-z0-9._-]{1,100}){0,3}", name) or ".." in name:
            return Response(status_code=404)
        f = _static_dir() / name
        if not f.is_file():
            return Response(status_code=404)
        return FileResponse(f, headers={"Cache-Control": "no-cache", "X-Content-Type-Options": "nosniff"})

    # ------------------------------------------------------- health, settings
    @app.get("/health")
    def health() -> dict:
        return {"ok": True, "version": __version__}

    @app.get("/api/settings")
    def get_settings() -> dict:
        try:
            data = json.loads((config_dir() / "ui-settings.json").read_text("utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    @app.put("/api/settings")
    async def put_settings(request: Request) -> dict:
        raw = await request.body()
        if len(raw) > 512 * 1024:
            raise E.InputRejected("The settings are too large.")
        try:
            obj = json.loads(raw)
        except (ValueError, RecursionError, MemoryError):
            raise E.UsageError("The settings were not valid JSON.") from None
        if not isinstance(obj, dict):
            raise E.UsageError("The settings must be a JSON object.")
        try:
            payload = json.dumps(obj).encode()
        except (ValueError, RecursionError, MemoryError):
            raise E.UsageError("The settings were not valid JSON.") from None
        config_dir().mkdir(parents=True, exist_ok=True)
        atomic_write_bytes(config_dir() / "ui-settings.json", payload,
                           "save the screen settings")
        return {"ok": True}

    @app.get("/api/recent")
    def recent() -> list:
        try:
            items = json.loads((config_dir() / "recent.json").read_text("utf-8"))
            return [i for i in items if isinstance(i, dict)][:20] if isinstance(items, list) else []
        except (OSError, ValueError):
            return []

    # --------------------------------------------------------------- session
    @app.post("/api/session/open")
    def session_open(req: OpenProject) -> dict:
        proj = Project.open(req.path)
        h = _handle_for(proj.path)
        _remember(proj.path.resolve(), proj.data.title)
        _queue_thumbs(h, proj)
        return _state(h, proj)

    @app.post("/api/session/create")
    def session_create(req: NewProject) -> dict:
        proj = Project.create(req.path, title=req.title)
        h = _handle_for(proj.path)
        _remember(proj.path.resolve(), proj.data.title)
        return _state(h, proj)

    @app.get("/api/p/{h}")
    def state(h: str) -> dict:
        return _state(h, _project(h))

    # ------------------------------------------------------------------ tiles
    @app.get("/api/p/{h}/pages/{pid}/tiles")
    def page_tiles(h: str, pid: str) -> dict:
        proj = _project(h)
        page = proj.data.page(pid) if PAGE_RE.match(pid) else None
        if page is None:
            raise E.UsageError("There is no such page in this project.")
        out = _tile_dir(proj, page)
        info = tiles.read_info(out)
        if info:
            return {"status": "ready", "key": out.name, **info}
        job = _queue_pyramid(h, proj, page)
        return {"status": "building", "key": out.name, "job": job.to_dict()}

    @app.get("/api/p/{h}/tiles/{key}/{level}/{tile}")
    def tile_file(h: str, key: str, level: str, tile: str):
        proj = _project(h)
        m = re.fullmatch(r"(\d{1,6})_(\d{1,6})\.jpg", tile)
        if not TILEKEY_RE.match(key) or not level.isdigit() or int(level) > 40 or not m:
            return Response(status_code=404)
        f = proj.path / "tiles" / key / str(int(level)) / f"{int(m.group(1))}_{int(m.group(2))}.jpg"
        if not f.is_file():
            return Response(status_code=404)
        return FileResponse(f, media_type="image/jpeg",
                            headers={"Cache-Control": "private, max-age=31536000, immutable"})

    @app.get("/api/p/{h}/tiles/{key}/thumb.jpg")
    def thumb(h: str, key: str):
        proj = _project(h)
        if not TILEKEY_RE.match(key):
            return Response(status_code=404)
        f = proj.path / "tiles" / key / "thumb.jpg"
        if not f.is_file():
            return Response(status_code=404)
        return FileResponse(f, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})

    @app.get("/api/p/{h}/pages/{pid}/thumb.jpg")
    def page_thumb(h: str, pid: str):
        """A small picture of one page. Made when first asked for, then cached."""
        proj = _project(h)
        if not PAGE_RE.match(pid) or proj.data.page(pid) is None:
            return Response(status_code=404)
        from .thumbs import ensure
        try:
            f = ensure(proj, pid)
        except E.LodovicoError as e:
            log.info("thumbnail %s: %s", pid, e.message)
            return Response(status_code=404)
        if not f.is_file():
            return Response(status_code=404)
        return FileResponse(f, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})

    # ---------------------------------------------------------------- regions
    @app.post("/api/p/{h}/regions")
    def create_region(h: str, req: RegionCreate) -> dict:
        proj = _project(h)
        r = ops.add_region(proj, req.page, tuple(req.box), rotate=req.rotate, label=req.label, kind=req.kind,
                           clip=req.clip, region_id=req.id, cls=req.cls, status=req.status,
                           confidence=req.confidence, origin=req.origin, pos=req.pos, heeded=req.heeded,
                           edited=req.edited, was=req.was, intent=req.intent or "", clef_change=req.clef_change,
                           key_signature=req.key_signature, stem_up=req.stem_up)
        _changed(h, proj)
        return r.model_dump()

    @app.patch("/api/p/{h}/regions/{rid}")
    def patch_region(h: str, rid: str, req: RegionUpdate) -> dict:
        proj = _project(h)
        if not REGION_RE.match(rid):
            raise E.BadRegion("That region id is not valid.")
        from .reading import measured_position
        given = req.model_fields_set
        extra = {}
        if "pos" in given:
            extra["pos"] = req.pos
        if "heeded" in given:
            extra["heeded"] = req.heeded
        if "key_signature" in given:
            extra["key_signature"] = req.key_signature
        if "stem_up" in given:
            extra["stem_up"] = req.stem_up
        if "intent" in given and req.intent is not None:
            extra["intent"] = req.intent
        if "clef_change" in given:
            extra["clef_change"] = bool(req.clef_change)
        restore = None
        if req.restore is not None:
            restore = {k: v for k, v in req.restore.model_dump().items() if k in req.restore.model_fields_set}
        r = ops.update_region(proj, rid, box=tuple(req.box) if req.box else None, rotate=req.rotate,
                              label=req.label, kind=req.kind, clip=req.clip, cls=req.cls, status=req.status,
                              step=req.step, measure=lambda reg: measured_position(proj, reg), restore=restore,
                              **extra)
        _changed(h, proj)
        if (req.restore is None and r.intent == "reading" and proj.data.learn_recogniser
                and proj.data.recogniser == "staff-ctc" and r.page_id in proj.data.working):
            from .collation import holding_of_page
            _queue_adapt(h, holding_of_page(proj.data, r.page_id))
        return r.model_dump()

    @app.post("/api/p/{h}/regions/{rid}/link-clefs")
    def link_clefs(h: str, rid: str) -> dict:
        """Copy this clef onto the other opening clefs of the same voice."""
        from .clefs import link_opening_clefs
        proj = _project(h)
        if not REGION_RE.match(rid):
            raise E.BadRegion("That region id is not valid.")
        changed = link_opening_clefs(proj, rid)
        if changed:
            _changed(h, proj)
        return {"regions": [r.model_dump() for r in changed]}

    @app.put("/api/p/{h}/piece")
    def put_piece(h: str, req: PieceUpdate) -> dict:
        proj = _project(h)
        fields = {}
        for key in req.model_fields_set:
            fields[key] = getattr(req, key)
        saved = ops.set_piece(proj, fields)
        _changed(h, proj)
        return saved

    @app.get("/api/p/{h}/pages/{pid}/reading")
    def page_reading(h: str, pid: str) -> dict:
        from .reading import page_reading as read
        proj = _project(h)
        if not PAGE_RE.match(pid) or proj.data.page(pid) is None:
            raise E.UsageError("There is no such page in this project.")
        return read(proj, pid)

    @app.post("/api/p/{h}/export/training")
    def export_training(h: str, req: TrainingExport) -> dict:
        from .dataset import export
        from .fsio import check_path_text
        proj = _project(h)
        check_path_text(req.out, "dataset folder")
        out = Path(req.out).expanduser()
        if not out.is_absolute():
            raise E.UsageError("Give the full path of the folder to write the training data to.")
        try:
            inside = out.resolve().is_relative_to(proj.path.resolve())
        except (OSError, ValueError):
            inside = False
        if inside:
            raise E.UsageError("The training data cannot be written inside the project folder.",
                               "Choose a folder outside the project.")
        rep = export([proj], out, allow_non_commercial=req.allow_non_commercial,
                     include_unknown=req.include_unknown, include_suggested=req.include_suggested)
        return rep

    @app.post("/api/p/{h}/suggestions")
    def suggestions(h: str, req: Suggestions) -> dict:
        proj = _project(h)
        want = set(req.ids) if req.ids is not None else None
        ids = [r.id for r in proj.data.regions if r.status == "suggested"
               and (want is None or r.id in want)
               and (req.page is None or r.page_id == req.page)
               and (req.min_confidence is None or r.confidence >= req.min_confidence)
               and (req.kind is None or r.kind == req.kind)]
        if req.action == "accept":
            n = ops.set_status(proj, ids, "confirmed")
        else:
            n = ops.remove_regions(proj, ids)
        _changed(h, proj)
        return {"action": req.action, "count": n, "ids": ids}

    # ------------------------------------------------------------- detection
    @app.post("/api/p/{h}/detect")
    def detect_job(h: str, req: DetectRequest) -> dict:
        from .detect import detect_page
        proj = _project(h)
        pids = _pages_to_read(proj, req.pages)

        def run(job: Job):
            rows = []
            for i, pid in enumerate(pids):
                if job.cancel.is_set():
                    break
                p = _project(h)
                pg = p.data.page(pid)
                jobs.progress(job, i, len(pids), f"Finding staves: {pg.label if pg else pid}")
                try:
                    rows.append(detect_page(p, pid, replace=req.suggest, cancel=job.cancel))
                except E.LodovicoError as e:
                    if job.cancel.is_set():
                        break
                    log.info("detect %s failed: %s | %s", pid, e.message, e.detail)
                    rows.append({"page": pid, "error": e.message})
                _changed(h)
                jobs.notify_event({"type": "layout", "handle": h, "page": pid})
            jobs.progress(job, len(rows), len(pids), "Done")
            return {"pages": rows}
        return jobs.submit("detect", f"Finding staves on {len(pids)} page(s)", run, handle=h).to_dict()

    @app.post("/api/p/{h}/symbols")
    def symbols_job(h: str, req: SymbolsRequest) -> dict:
        from .symbols.run import detect_symbols
        proj = _project(h)
        pids = _pages_to_read(proj, req.pages)

        def run(job: Job):
            rows = []
            for i, pid in enumerate(pids):
                if job.cancel.is_set():
                    break
                p = _project(h)
                pg = p.data.page(pid)
                jobs.progress(job, i, len(pids), f"Finding symbols: {pg.label if pg else pid}")
                try:
                    rows.append(detect_symbols(p, pid, threshold=req.threshold, cancel=job.cancel,
                                               recogniser=req.recogniser))
                except E.LodovicoError as e:
                    if job.cancel.is_set():
                        break
                    log.info("symbols %s failed: %s | %s", pid, e.message, e.detail)
                    rows.append({"page": pid, "error": e.user_text()})
                _changed(h)
                jobs.notify_event({"type": "layout", "handle": h, "page": pid})
            jobs.progress(job, len(rows), len(pids), "Done")
            return {"pages": rows}
        return jobs.submit("symbols", f"Finding symbols on {len(pids)} page(s)", run, handle=h).to_dict()

    adapt_again: set[str] = set()
    adapt_lock = threading.Lock()

    def _queue_adapt(h: str, source_id: str | None = None, *, auto_branch: bool = False) -> None:
        """Adapt one source. A correction on that source mid-run causes one more pass.

        Another source is a separate job, so a print and a manuscript never share a reader.
        The read-only base profile is not trained; pass auto_branch to copy it first.
        """
        key = f"{h}:{source_id or ''}"

        def run(job: Job):
            from .symbols.learn import adapt
            result = {"tuned": False, "message": "Adaptation is off."}
            while True:
                if job.cancel.is_set():
                    return result
                with adapt_lock:
                    adapt_again.discard(key)
                p = _project(h)
                if not p.data.learn_recogniser:
                    return result
                name = next((s.name for s in p.data.holdings if s.id == source_id), "this source")
                jobs.progress(job, 0, 1, f"Adapting the staff reader for {name}…")
                try:
                    result = adapt(p, source_id=source_id, steps=6, cancel=job.cancel,
                                   on_message=lambda _k, _v: jobs.progress(job, 0, 1, f"Adapting the staff reader for {name}…"),
                                   auto_branch=auto_branch)
                except E.LodovicoError as e:
                    if job.cancel.is_set():
                        return result
                    raise
                _changed(h)
                jobs.progress(job, 1, 1, result.get("message") or "Done")
                with adapt_lock:
                    more = key in adapt_again
                if not more:
                    return result

        job = jobs.submit("staff-adapt", "Adapting the staff reader", run, handle=h, key=f"adapt:{key}")
        if job.status == "running":
            with adapt_lock:
                adapt_again.add(key)

    @app.get("/api/p/{h}/recogniser")
    def get_recogniser(h: str) -> dict:
        from .symbols.learn import reader_status
        return reader_status(_project(h))

    @app.put("/api/p/{h}/recogniser")
    def put_recogniser(h: str, req: ReaderUpdate) -> dict:
        from .symbols.learn import set_reader
        proj = _project(h)
        st = set_reader(proj, recogniser=req.recogniser, learn=req.learn)
        _changed(h, proj)
        return st

    @app.post("/api/p/{h}/recogniser/reset")
    def reset_recogniser(h: str) -> dict:
        from .symbols.learn import reset_adapted
        proj = _project(h)
        st = reset_adapted(proj)
        _changed(h, proj)
        return st

    @app.post("/api/p/{h}/recogniser/tune")
    def tune_recogniser(h: str, req: TuneRequest | None = None) -> dict:
        proj = _project(h)
        if proj.data.recogniser != "staff-ctc":
            raise E.UsageError("Turn on the whole-staff reader before adapting it.",
                               "Choose 'Whole staff' in the Regions pane, or: lodovico staff-ctc use PROJECT staff-ctc")
        auto_branch = bool(req.auto_branch) if req is not None else False
        queued = None
        for s in proj.data.holdings:
            _queue_adapt(h, s.id, auto_branch=auto_branch)
            queued = jobs.find_active(f"adapt:{h}:{s.id}") or queued
        return queued.to_dict() if queued else {"status": "queued"}

    @app.post("/api/p/{h}/staves/check")
    def check_staff(h: str, req: StaffCheckRequest) -> dict:
        from .symbols.learn import set_staff_checked
        proj = _project(h)
        if not PAGE_RE.match(req.page):
            raise E.UsageError("That page id is not valid.")
        st = set_staff_checked(proj, req.page, req.staff, req.checked)
        _changed(h, proj)
        if req.checked and proj.data.learn_recogniser and proj.data.recogniser == "staff-ctc":
            from .collation import holding_of_page
            _queue_adapt(h, holding_of_page(proj.data, req.page))
        return st

    @app.get("/api/p/{h}/pages/{pid}/layout")
    def page_layout(h: str, pid: str) -> dict:
        from .detect import read_layout
        proj = _project(h)
        if not PAGE_RE.match(pid):
            raise E.UsageError("That page id is not valid.")
        rec = read_layout(proj, pid)
        if rec is None:
            return {"page": pid, "layout": None}
        lay = rec["layout"]
        return {"page": pid, "created": rec.get("created"),
                "layout": {k: lay.get(k) for k in ("version", "width", "height", "skew_deg", "staff_space",
                                                   "line_thickness", "staves", "systems", "warnings",
                                                   "orientation")}}

    # ----------------------------------------------------------------- rights
    @app.get("/api/p/{h}/sources")
    def sources(h: str) -> list:
        proj = _project(h)
        return [{"id": s.id, "name": s.original_name, "rights": s.rights.model_dump() if s.rights else None}
                for s in proj.data.sources]

    @app.put("/api/p/{h}/rights")
    def put_rights(h: str, req: RightsUpdate) -> dict:
        from .vocab import LICENCES
        proj = _project(h)
        d = req.model_dump(exclude={"sources"})
        known = LICENCES.get(req.licence)
        if known:
            if d["commercial"] is None:
                d["commercial"] = known.get("commercial")
            if not d["licence_url"]:
                d["licence_url"] = known.get("url", "")
        n = ops.set_rights(proj, req.sources, d)
        _changed(h, proj)
        return {"updated": n}

    # --------------------------------------------------------------- profiles
    @app.get("/api/profiles")
    def list_model_profiles() -> dict:
        from .symbols.profiles import ensure_base, list_profiles
        ensure_base()
        return {"profiles": list_profiles()}

    @app.get("/api/profiles/{profile_id}")
    def get_model_profile(profile_id: str) -> dict:
        from .symbols.profiles import get_profile
        if not PROFILE_RE.match(profile_id):
            raise E.UsageError("That profile id is not valid.")
        return get_profile(profile_id)

    @app.post("/api/profiles")
    def create_model_profile(req: ProfileCreate) -> dict:
        from .symbols.profiles import create_profile
        return create_profile(name=req.name, description=req.description,
                              parent_id=req.parent_id, blank=req.blank)

    @app.patch("/api/profiles/{profile_id}")
    def rename_model_profile(profile_id: str, req: ProfileRename) -> dict:
        from .symbols.profiles import rename_profile
        if not PROFILE_RE.match(profile_id):
            raise E.UsageError("That profile id is not valid.")
        return rename_profile(profile_id, req.name, req.description)

    @app.post("/api/profiles/{profile_id}/reset")
    def reset_model_profile(profile_id: str) -> dict:
        from .symbols.profiles import reset_profile
        if not PROFILE_RE.match(profile_id):
            raise E.UsageError("That profile id is not valid.")
        return reset_profile(profile_id)

    @app.delete("/api/profiles/{profile_id}")
    def delete_model_profile(profile_id: str) -> dict:
        from .symbols.profiles import delete_profile
        if not PROFILE_RE.match(profile_id):
            raise E.UsageError("That profile id is not valid.")
        return delete_profile(profile_id)

    @app.get("/api/profiles/{profile_id}/metrics")
    def get_profile_metrics(profile_id: str) -> dict:
        from .symbols.metrics import profile_metrics
        if not PROFILE_RE.match(profile_id):
            raise E.UsageError("That profile id is not valid.")
        return profile_metrics(profile_id)

    @app.get("/api/metrics")
    def get_metrics() -> dict:
        from .symbols.metrics import overview
        return overview()

    @app.get("/api/p/{h}/metrics")
    def get_project_metrics(h: str) -> dict:
        from .symbols.metrics import project_metrics
        return project_metrics(_project(h))

    @app.post("/api/p/{h}/profile")
    def select_project_profile(h: str, req: ProfileSelect) -> dict:
        from .symbols.profiles import select_profile
        proj = _project(h)
        if not PROFILE_RE.match(req.profile_id):
            raise E.UsageError("That profile id is not valid.")
        if req.source_id and not HOLDING_RE.match(req.source_id):
            raise E.UsageError("That source id is not valid.")
        out = select_profile(proj, req.profile_id, source_id=req.source_id)
        _changed(h, proj)
        return out

    @app.post("/api/p/{h}/holdings/{sid}/profile")
    def select_holding_profile(h: str, sid: str, req: ProfileSelect) -> dict:
        from .symbols.profiles import select_profile
        proj = _project(h)
        if not HOLDING_RE.match(sid) or not PROFILE_RE.match(req.profile_id):
            raise E.UsageError("Say which source and which profile.")
        out = select_profile(proj, req.profile_id, source_id=sid)
        _changed(h, proj)
        return out

    @app.get("/api/vocabulary")
    def vocabulary() -> dict:
        from .vocab import LICENCES, REGION_KINDS, SYMBOL_CLASSES
        return {"region_kinds": list(REGION_KINDS), "symbol_classes": SYMBOL_CLASSES, "licences": LICENCES}

    # --------------------------------------------------------------- underlay
    @app.get("/api/underlay/lexicons")
    def underlay_lexicons() -> dict:
        """Language dictionaries the underlay reader can load."""
        from .underlay.lexicon import available_lexicons
        from .underlay.ocr import ocr_available
        return {"lexicons": available_lexicons(), "ocr": ocr_available()}

    @app.get("/api/p/{h}/pages/{pid}/underlay")
    def page_underlay(h: str, pid: str) -> dict:
        from .underlay.run import list_page_syllables
        proj = _project(h)
        if not PAGE_RE.match(pid) or proj.data.page(pid) is None:
            raise E.UsageError("There is no such page in this project.")
        return {"page": pid, "syllables": list_page_syllables(proj, pid)}

    @app.post("/api/p/{h}/pages/{pid}/underlay")
    def run_underlay(h: str, pid: str, req: UnderlayRead | None = None) -> dict:
        """Read the printed underlay of one page and attach syllables to notes."""
        from .underlay.run import read_page
        proj = _project(h)
        if not PAGE_RE.match(pid):
            raise E.UsageError("That page id is not valid.")
        language = req.language if req is not None else None
        result = read_page(proj, pid, language=language)
        _changed(h, proj)
        return result

    @app.patch("/api/p/{h}/underlay/{sid}")
    def patch_underlay(h: str, sid: str, req: UnderlayEdit) -> dict:
        """Edit a syllable's text or its printed split."""
        from .underlay.run import edit_syllable
        proj = _project(h)
        if not SYLLABLE_RE.match(sid):
            raise E.UsageError("That syllable id is not valid.")
        result = edit_syllable(proj, sid, text=req.text, hyphen_after=req.hyphen_after,
                               extends_word=req.extends_word, split_at=req.split_at)
        _changed(h, proj)
        return result

    @app.post("/api/p/{h}/underlay/{sid}/reconnect")
    def reconnect_underlay(h: str, sid: str, req: UnderlayReconnect) -> dict:
        """Attach a syllable to a different note."""
        from .underlay.run import reconnect_syllable
        proj = _project(h)
        if not SYLLABLE_RE.match(sid) or not REGION_RE.match(req.note_id):
            raise E.UsageError("Say which syllable and which note.")
        result = reconnect_syllable(proj, sid, req.note_id)
        _changed(h, proj)
        return result

    @app.delete("/api/p/{h}/regions/{rid}")
    def remove_region(h: str, rid: str) -> dict:
        proj = _project(h)
        if not REGION_RE.match(rid):
            raise E.BadRegion("That region id is not valid.")
        ops.remove_region(proj, rid)
        _changed(h, proj)
        return {"removed": rid}

    @app.post("/api/p/{h}/pages/{pid}/turn")
    def turn(h: str, pid: str, req: TurnRequest) -> dict:
        proj = _project(h)
        if not PAGE_RE.match(pid) or proj.data.page(pid) is None:
            raise E.UsageError("There is no such page in this project.")

        def run(job: Job):
            jobs.progress(job, 0, 1, "Turning the page")
            res = ops.turn_page(_project(h), pid, req.degrees, cancel=job.cancel)
            _changed(h)
            jobs.notify_event({"type": "layout", "handle": h, "page": pid})
            return res
        return jobs.submit("turn", f"Turning page {pid} by {req.degrees}°", run, handle=h).to_dict()

    @app.delete("/api/p/{h}/pages/{pid}/rejections")
    def forget_rejections(h: str, pid: str) -> dict:
        proj = _project(h)
        if proj.data.page(pid) is None:
            raise E.UsageError("There is no such page in this project.")
        n = ops.forget_rejections(proj, pid)
        _changed(h, proj)
        return {"forgotten": n}

    @app.delete("/api/p/{h}/pages/{pid}/symbols")
    def clear_page_symbols(h: str, pid: str) -> dict:
        proj = _project(h)
        if proj.data.page(pid) is None:
            raise E.UsageError("There is no such page in this project.")
        result = ops.clear_page_symbols(proj, pid)
        _changed(h, proj)
        return result

    @app.delete("/api/p/{h}/pages/{pid}")
    def remove_page(h: str, pid: str) -> dict:
        proj = _project(h)
        if not PAGE_RE.match(pid):
            raise E.UsageError("That page id is not valid.")
        n = ops.remove_page(proj, pid)
        _changed(h, proj)
        return {"removed": pid, "regions_removed": n}

    # --------------------------------------------------------------- collation
    @app.post("/api/p/{h}/holdings")
    def create_holding(h: str, req: HoldingCreate) -> dict:
        from .collation import create_holding as add_holding
        proj = _project(h)
        src = add_holding(proj, req.name, kind=req.kind, siglum=req.siglum, profile_id=req.profile_id)
        _changed(h, proj)
        return src.model_dump()

    @app.patch("/api/p/{h}/holdings/{sid}")
    def patch_holding(h: str, sid: str, req: HoldingPatch) -> dict:
        from .collation import update_holding
        proj = _project(h)
        if not HOLDING_RE.match(sid):
            raise E.UsageError("There is no such source in this project.")
        fields = {}
        if "name" in req.model_fields_set:
            fields["name"] = req.name
        if "kind" in req.model_fields_set:
            fields["kind"] = req.kind
        if "siglum" in req.model_fields_set:
            fields["siglum"] = req.siglum
        if "profile_id" in req.model_fields_set:
            fields["profile_id"] = req.profile_id or ""
        src = update_holding(proj, sid, **fields)
        _changed(h, proj)
        return src.model_dump()

    @app.delete("/api/p/{h}/holdings/{sid}")
    def remove_holding(h: str, sid: str) -> dict:
        from .collation import delete_holding
        proj = _project(h)
        if not HOLDING_RE.match(sid):
            raise E.UsageError("There is no such source in this project.")
        delete_holding(proj, sid)
        _changed(h, proj)
        return {"removed": sid}

    @app.post("/api/p/{h}/books/{bid}/source")
    def book_source(h: str, bid: str, req: BookMove) -> dict:
        from .collation import move_book
        proj = _project(h)
        if not BOOK_RE.match(bid) or not HOLDING_RE.match(req.holding):
            raise E.UsageError("Say which book and which source.")
        b = move_book(proj, bid, req.holding)
        _changed(h, proj)
        return b.model_dump()

    @app.post("/api/p/{h}/books")
    def create_book(h: str, req: BookCreate) -> dict:
        from .collation import create_book as add_book
        proj = _project(h)
        b = add_book(proj, req.name, req.holding)
        _changed(h, proj)
        return b.model_dump()

    @app.patch("/api/p/{h}/books/{bid}")
    def rename_book(h: str, bid: str, req: BookRename) -> dict:
        from .collation import rename_book as ren
        proj = _project(h)
        if not BOOK_RE.match(bid):
            raise E.UsageError("There is no such book in this project.")
        b = ren(proj, bid, req.name)
        _changed(h, proj)
        return b.model_dump()

    @app.post("/api/p/{h}/books/order")
    def order_books(h: str, req: BookOrder) -> dict:
        from .collation import reorder_books
        proj = _project(h)
        books = reorder_books(proj, req.ids)
        _changed(h, proj)
        return {"books": [b.model_dump() for b in books]}

    @app.delete("/api/p/{h}/books/{bid}")
    def remove_book(h: str, bid: str) -> dict:
        from .collation import delete_book
        proj = _project(h)
        if not BOOK_RE.match(bid):
            raise E.UsageError("There is no such book in this project.")
        delete_book(proj, bid)
        _changed(h, proj)
        return {"removed": bid}

    @app.patch("/api/p/{h}/pages/{pid}")
    def patch_page(h: str, pid: str, req: PageMeta) -> dict:
        from .collation import set_page
        proj = _project(h)
        if not PAGE_RE.match(pid):
            raise E.UsageError("There is no such page in this project.")
        pg = set_page(proj, pid, label=req.label, kind=req.kind)
        _changed(h, proj)
        return pg.model_dump()

    @app.post("/api/p/{h}/pages/move")
    def move_pages(h: str, req: PageMove) -> dict:
        from .collation import move_pages as move
        proj = _project(h)
        if not BOOK_RE.match(req.book):
            raise E.UsageError("There is no such book in this project.")
        move(proj, req.pages, req.book, req.index)
        _changed(h, proj)
        return {"ok": True}

    @app.post("/api/p/{h}/pages/order")
    def order_pages(h: str, req: PageOrder) -> dict:
        from .collation import reorder_pages
        proj = _project(h)
        if not BOOK_RE.match(req.book):
            raise E.UsageError("There is no such book in this project.")
        reorder_pages(proj, req.book, req.pages)
        _changed(h, proj)
        return {"ok": True}

    @app.post("/api/p/{h}/pieces")
    def create_piece(h: str, req: PieceCreate) -> dict:
        from .collation import create_piece as add_piece
        proj = _project(h)
        pc = add_piece(proj, req.name, req.pages)
        _changed(h, proj)
        return pc.model_dump()

    @app.patch("/api/p/{h}/pieces/{pid}")
    def patch_piece(h: str, pid: str, req: PiecePatch) -> dict:
        from .collation import rename_piece, set_piece_pages
        proj = _project(h)
        if not PIECE_RE.match(pid):
            raise E.UsageError("There is no such piece in this project.")
        if req.name is not None:
            rename_piece(proj, pid, req.name)
        if req.pages is not None or req.add is not None or req.remove is not None:
            set_piece_pages(proj, pid, req.pages, add=req.add, remove=req.remove)
        pc = next(p for p in _project(h).data.pieces if p.id == pid)
        _changed(h, proj)
        return pc.model_dump()

    @app.delete("/api/p/{h}/pieces/{pid}")
    def remove_piece(h: str, pid: str) -> dict:
        from .collation import delete_piece
        proj = _project(h)
        if not PIECE_RE.match(pid):
            raise E.UsageError("There is no such piece in this project.")
        delete_piece(proj, pid)
        _changed(h, proj)
        return {"removed": pid}

    @app.post("/api/p/{h}/working")
    def update_working(h: str, req: WorkingUpdate) -> dict:
        from .collation import add_working, remove_working, set_working, use_piece
        proj = _project(h)
        if req.piece:
            pc = use_piece(proj, req.piece)
            _changed(h, proj)
            return {"working": list(proj.data.working), "piece": pc.model_dump()}
        if req.pages is not None:
            working = set_working(proj, req.pages)
        else:
            if req.add:
                add_working(proj, req.add)
            if req.remove:
                remove_working(proj, req.remove)
            working = list(_project(h).data.working)
        _changed(h, proj)
        return {"working": working}

    # ---------------------------------------------------------------- imports
    def _import_job(h: str, title: str, fn) -> dict:
        def run(job: Job):
            def progress(name, rec, done, total):
                jobs.progress(job, done, total, f"{name}: page {rec.get('index', 0) + 1}")
            rep = fn(job, progress)
            proj = _project(h)
            _queue_thumbs(h, proj)
            _changed(h, proj)
            return rep.to_dict()
        return jobs.submit("import", title, run, handle=h).to_dict()

    @app.put("/api/p/{h}/upload")
    async def upload(h: str, request: Request, name: str = "upload") -> dict:
        proj = _project(h)
        safe = sanitize_filename(name or "upload", 120)
        uid = secrets.token_hex(8)
        d = proj.path / ".staging" / "uploads" / uid
        try:
            d.mkdir(parents=True)
            target = d / safe
            size = 0
            with open(target, "xb") as f:
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > proj.limits.max_file_bytes:
                        raise E.TooLarge("The file is larger than the size limit.")
                    f.write(chunk)
        except OSError as e:
            shutil.rmtree(d, ignore_errors=True)
            raise E.storage_error_from_oserror(e, "receive the file") from None
        except BaseException:
            shutil.rmtree(d, ignore_errors=True)
            raise
        if size == 0:
            shutil.rmtree(d, ignore_errors=True)
            raise E.DamagedFile(f"The file '{safe}' is empty (0 bytes).")
        return {"upload": uid, "name": safe, "size": size}

    @app.post("/api/p/{h}/import/uploads")
    def import_uploads(h: str, req: UploadImport) -> dict:
        proj = _project(h)
        files = []
        for uid in req.uploads:
            if not UPLOAD_RE.match(uid):
                raise E.UsageError("An upload id is not valid.")
            d = proj.path / ".staging" / "uploads" / uid
            entries = list(d.iterdir()) if d.is_dir() else []
            if len(entries) != 1:
                raise E.UsageError("An uploaded file was not found; please add it again.")
            files.append(entries[0])

        def fn(job, progress):
            try:
                return import_files(_project(h), files, pages=req.pages, dpi=req.dpi, progress=progress,
                                    cancel=job.cancel, holding=req.holding)
            finally:
                for f in files:
                    shutil.rmtree(f.parent, ignore_errors=True)
        return _import_job(h, f"Importing {len(files)} file(s)", fn)

    @app.post("/api/p/{h}/import/paths")
    def import_paths(h: str, req: PathImport) -> dict:
        _project(h)
        return _import_job(h, f"Importing {len(req.files)} file(s)",
                           lambda job, progress: import_files(_project(h), req.files, pages=req.pages, dpi=req.dpi,
                                                              progress=progress, cancel=job.cancel, holding=req.holding))

    @app.get("/api/library")
    def demo_library() -> list:
        from . import library
        return [e.to_dict() for e in library.entries()]

    @app.post("/api/p/{h}/import/iiif")
    def import_iiif_job(h: str, req: IIIFImport) -> dict:
        _project(h)

        def fn(job, progress):
            fetcher = fetcher_factory(job.cancel) if fetcher_factory else None
            return import_iiif(_project(h), req.url, pages=req.pages, max_width=req.max_width,
                               progress=progress, cancel=job.cancel, fetcher=fetcher, holding=req.holding)
        return _import_job(h, "Importing from IIIF", fn)

    @app.post("/api/p/{h}/validate")
    def validate_job(h: str, req: ValidateRequest) -> dict:
        _project(h)

        def run(job: Job):
            jobs.progress(job, 0, 1, "Checking files and checksums")
            res = ops.validate(_project(h), repair=req.repair)
            _changed(h)
            return res
        return jobs.submit("validate", "Checking the project" + (" and repairing" if req.repair else ""), run,
                           handle=h).to_dict()

    # ------------------------------------------------------- .lodovico project files
    def _transfer_file(kind: str, uid: str) -> Path:
        if not UPLOAD_RE.match(uid or ""):
            raise E.UsageError("That file is not valid.")
        d = transfer_dir(kind) / uid
        entries = [p for p in d.iterdir() if p.is_file()] if d.is_dir() else []
        if len(entries) != 1:
            raise E.UsageError("The file was not found (it may have been cleared); please choose it again.")
        return entries[0]

    def _destination(text: str) -> Path:
        t = (text or "").strip()
        if not t or "\x00" in t:
            raise E.UsageError("Choose a folder name for the new project.")
        p = Path(t).expanduser()
        if not p.is_absolute():
            p = projects_dir() / p
        return p

    def _throttled(job: Job):
        last = [0.0]

        def cb(done: int, total: int, name: str) -> None:
            now = time.monotonic()
            if now - last[0] >= 0.2 or done >= total:
                last[0] = now
                jobs.progress(job, done, total, name)
        return cb

    @app.post("/api/p/{h}/export/mscz")
    def export_mscz(h: str, req: ExportMscz) -> dict:
        """Export the current reading of a page (or of the whole project) as a MuseScore 3 .mscz file."""
        from .editions.write_mscz import voice_from_pages, write_mscz
        from .fsio import sanitize_filename
        from .collation import pages_for_export
        proj = _project(h)
        if req.page and not PAGE_RE.match(req.page):
            raise E.UsageError("There is no such page in this project.")
        pages = pages_for_export(proj, page=req.page, piece=req.piece, working=req.working)
        voice = voice_from_pages(proj, pages)
        piece = proj.data.piece
        title = (req.title or proj.data.title or piece.imprint or "Untitled")[:300]
        label = req.label[:80] if req.label and req.label != "Voice" else (piece.part or req.label or "Voice")[:80]
        composer = piece.composer
        name = sanitize_filename(req.name.strip(), 100) if req.name.strip() else ""
        name = name or sanitize_filename(title, 80) + ".mscz"
        if not name.lower().endswith(".mscz"):
            name += ".mscz"
        clean_transfers("exports")
        uid = secrets.token_hex(8)
        d = transfer_dir("exports") / uid
        try:
            d.mkdir(parents=True)
            rep = write_mscz(voice, d / name, title=title, label=label, composer=composer)
            return {"download": uid, "name": name, "size": Path(rep.path).stat().st_size, **rep.to_dict()}
        except OSError as e:
            shutil.rmtree(d, ignore_errors=True)
            raise E.storage_error_from_oserror(e, "prepare the MuseScore file") from None
        except BaseException:
            shutil.rmtree(d, ignore_errors=True)
            raise

    @app.post("/api/p/{h}/export/lodovico")
    def export_lodovico(h: str, req: ExportLodovico) -> dict:
        """Save as .lodovico: pack the whole project (with unsaved autosave work) into one file to download."""
        from .archive import default_archive_name, pack
        proj = _project(h)
        clean_transfers("exports")
        name = sanitize_filename(req.name.strip(), 100) if req.name.strip() else ""
        name = name or default_archive_name(proj.data.title or proj.path.name)
        if not name.lower().endswith(".lodovico"):
            name += ".lodovico"
        uid = secrets.token_hex(8)

        def run(job: Job):
            d = transfer_dir("exports") / uid
            try:
                d.mkdir(parents=True)
                jobs.progress(job, 0, 1, "Preparing the file")
                out = pack(_project(h), d / name, progress=_throttled(job), cancel=job.cancel)
                return {"download": uid, "name": name, "size": out.stat().st_size}
            except OSError as e:
                shutil.rmtree(d, ignore_errors=True)
                raise E.storage_error_from_oserror(e, "prepare the file") from None
            except BaseException:
                shutil.rmtree(d, ignore_errors=True)
                raise
        return jobs.submit("save-lodovico", f"Saving '{name}'", run, handle=h).to_dict()

    @app.get("/api/exports/{uid}")
    def download_export(uid: str):
        from starlette.background import BackgroundTask
        f = _transfer_file("exports", uid)
        media = {"lodovico": "application/x-lodovico-project", "mscz": "application/vnd.musescore.score+xml",
                 "mscx": "application/x-musescore"}.get(f.suffix.lower().lstrip("."), "application/octet-stream")
        return FileResponse(f, media_type=media, filename=f.name,
                            background=BackgroundTask(shutil.rmtree, f.parent, ignore_errors=True))

    @app.get("/api/archive/info")
    def archive_settings() -> dict:
        return {"max_upload_bytes": Limits.from_env().max_archive_upload_bytes, "folder": str(projects_dir())}

    @app.put("/api/archive/upload")
    async def archive_upload(request: Request, name: str = "project.lodovico") -> dict:
        """Receive a .lodovico file (streamed to disk, size-limited) so it can be inspected and opened."""
        limits = Limits.from_env()
        clean_transfers("incoming", keep=MAX_PENDING_UPLOADS - 1)
        safe = sanitize_filename(name or "project.lodovico", 120)
        base = transfer_dir("incoming")
        try:
            declared = int(request.headers.get("content-length", "0"))
        except ValueError:
            declared = 0
        if declared > limits.max_archive_upload_bytes:
            raise E.TooLarge(f"The file is larger than the limit for opening in the browser "
                             f"({limits.max_archive_upload_bytes // 1024**2:,} MB). Use 'lodovico unpack' instead.")
        uid = secrets.token_hex(8)
        d = base / uid
        try:
            d.mkdir(parents=True)
            if declared and shutil.disk_usage(d).free < declared + 256 * 1024**2:
                raise E.StorageError("There is not enough free disk space to receive this file.",
                                     "Free some space and try again.")
            size = 0
            with open(d / safe, "xb") as f:
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > limits.max_archive_upload_bytes:
                        raise E.TooLarge(f"The file is larger than the limit for opening in the browser "
                                         f"({limits.max_archive_upload_bytes // 1024**2:,} MB). "
                                         "Use 'lodovico unpack' instead.")
                    f.write(chunk)
        except OSError as e:
            shutil.rmtree(d, ignore_errors=True)
            raise E.storage_error_from_oserror(e, "receive the file") from None
        except BaseException:                         # includes the browser cancelling or disconnecting
            shutil.rmtree(d, ignore_errors=True)
            raise
        if size == 0:
            shutil.rmtree(d, ignore_errors=True)
            raise E.DamagedFile(f"The file '{safe}' is empty (0 bytes).")
        return {"upload": uid, "name": safe, "size": size}

    @app.post("/api/archive/inspect")
    def archive_inspect(req: ArchiveRef) -> dict:
        """Say what an uploaded project file holds, and where it would be opened. Writes nothing."""
        from .archive import free_name, inspect
        f = _transfer_file("incoming", req.upload)
        try:
            info = inspect(f, Limits.from_env())
        except E.LodovicoError:
            shutil.rmtree(f.parent, ignore_errors=True)       # a file that cannot be opened is of no use
            raise
        folder = projects_dir()
        return {"upload": req.upload, "name": f.name, "info": info.to_dict(), "folder": str(folder),
                "suggestion": str(free_name(folder, info.title or Path(f.name).stem))}

    @app.post("/api/archive/open")
    def archive_open(req: ArchiveOpen) -> dict:
        """Open an uploaded project file as a NEW project (never over an existing one)."""
        from .archive import open_archive
        f = _transfer_file("incoming", req.upload)
        dest = _destination(req.path)
        if dest.exists():
            from .archive import free_name
            raise E.ProjectExists(f"'{dest}' already exists, so nothing was opened (an existing project "
                                  "is never overwritten).", "Choose a new folder name.",
                                  suggestion=str(free_name(dest.parent, dest.name)))

        def run(job: Job):
            keep = False
            try:
                jobs.progress(job, 0, 1, "Checking the file")
                res = open_archive(f, dest, Limits.from_env(), progress=_throttled(job), cancel=job.cancel,
                                   accept_damaged=req.accept_damaged)
                h = _handle_for(res.project.path)
                _remember(res.project.path.resolve(), res.project.data.title)
                return {"path": str(res.project.path), "handle": h, **res.to_dict()}
            except (E.ChecksumMismatch, E.ProjectExists):
                keep = True                                   # the person may choose another name or accept it
                raise
            finally:
                if not keep:
                    shutil.rmtree(f.parent, ignore_errors=True)
        return jobs.submit("open-lodovico", f"Opening '{f.name}'", run).to_dict()

    @app.delete("/api/archive/incoming/{uid}")
    def archive_discard(uid: str) -> dict:
        if UPLOAD_RE.match(uid or ""):
            shutil.rmtree(transfer_dir("incoming") / uid, ignore_errors=True)
        return {"ok": True}

    # ------------------------------------------------------------------- jobs
    @app.get("/api/jobs")
    def list_jobs() -> list:
        return [j.to_dict() for j in jobs.list()[:100]]

    @app.get("/api/jobs/{jid}")
    def get_job(jid: str) -> dict:
        j = jobs.get(jid) if re.fullmatch(r"[0-9a-f]{12}", jid or "") else None
        if j is None:
            raise E.UsageError("There is no such job.")
        return j.to_dict()

    @app.post("/api/jobs/{jid}/cancel")
    def cancel_job(jid: str) -> dict:
        return {"cancelled": jobs.cancel(jid) if re.fullmatch(r"[0-9a-f]{12}", jid or "") else False}

    @app.websocket("/api/ws")
    async def ws(websocket: WebSocket):
        host_ok = _host_ok(websocket.headers.get("host"))
        origin = websocket.headers.get("origin", "")
        origin_ok = not origin or re.fullmatch(r"https?://(127\.0\.0\.1|localhost|\[::1\])(:\d+)?", origin)
        authed = _cookie_ok(websocket.cookies.get(COOKIE)) or (
            bool(websocket.query_params.get("token")) and
            hmac.compare_digest(websocket.query_params.get("token", "").encode(), token.encode()))
        if not (host_ok and origin_ok and authed):
            await websocket.close(code=1008)
            return
        await websocket.accept()
        app.state.loop = asyncio.get_running_loop()
        q: asyncio.Queue = asyncio.Queue(maxsize=1000)
        ws_clients.add(q)
        try:
            await websocket.send_json({"type": "hello", "version": __version__,
                                       "jobs": [j.to_dict() for j in jobs.list()[:50]]})
            while True:
                try:
                    event = await asyncio.wait_for(q.get(), timeout=25)
                except asyncio.TimeoutError:
                    event = {"type": "ping"}
                await websocket.send_json(event)
        except (WebSocketDisconnect, RuntimeError):
            pass
        except Exception:  # noqa: BLE001
            log.exception("websocket error")
        finally:
            ws_clients.discard(q)

    # --------------------------------------------------- original v0 endpoints
    @app.post("/projects")
    def new_project(req: NewProject) -> dict:
        return Project.create(req.path, title=req.title).summary()

    @app.get("/projects/info")
    def info(path: str) -> dict:
        return Project.open(path).summary()

    @app.get("/projects/pages")
    def pages(path: str) -> list[dict[str, Any]]:
        return [p.model_dump() for p in Project.open(path).data.pages]

    @app.post("/projects/import")
    def do_import(req: ImportRequest):
        rep = import_files(Project.open(req.project), req.files, pages=req.pages, dpi=req.dpi,
                           holding=req.holding)
        code = rep.exit_code
        return JSONResponse(rep.to_dict(), status_code=200 if code == 0 else _STATUS.get(code, 422))

    @app.get("/projects/regions")
    def regions(path: str, page: str | None = None) -> list[dict[str, Any]]:
        return [r.model_dump() for r in Project.open(path).data.regions if not page or r.page_id == page]

    @app.post("/projects/regions")
    def add_region(req: RegionRequest) -> dict:
        r = ops.add_region(Project.open(req.project), req.page, tuple(req.box), rotate=req.rotate,
                           label=req.label, kind=req.kind, clip=req.clip)
        return r.model_dump()

    @app.patch("/projects/regions/{region_id}")
    def update_region(region_id: str, req: RegionUpdate) -> dict:
        if not req.project:
            raise E.UsageError("Say which project.")
        r = ops.update_region(Project.open(req.project), region_id,
                              box=tuple(req.box) if req.box else None, rotate=req.rotate,
                              label=req.label, kind=req.kind, clip=req.clip)
        return r.model_dump()

    @app.delete("/projects/regions/{region_id}")
    def delete_region(region_id: str, path: str) -> dict:
        ops.remove_region(Project.open(path), region_id)
        return {"removed": region_id}

    @app.post("/projects/validate")
    def validate(path: str, repair: bool = False) -> dict:
        return ops.validate(Project.open(path), repair=repair)

    app.add_middleware(BodyLimit, limit=MAX_JSON_BODY, upload_limit=max(2 * 1024**3, Limits.from_env().max_archive_upload_bytes) + 1024)
    return app


def serve(host: str = "127.0.0.1", port: int = 8765, open_browser: bool = False) -> None:
    if host not in LOOPBACK:
        raise E.UsageError("For safety the service only listens on this computer (127.0.0.1).",
                           "Leave out --host, or use 127.0.0.1.")
    if not 1024 <= int(port) <= 65535:
        raise E.UsageError("The port must be between 1024 and 65535.")
    import socket

    import uvicorn
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    sock = socket.socket(family, socket.SOCK_STREAM)
    try:
        if sys.platform == "win32":
            sock.setsockopt(socket.SOL_SOCKET, getattr(socket, "SO_EXCLUSIVEADDRUSE", socket.SO_REUSEADDR), 1)
        else:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("127.0.0.1" if host == "localhost" else host, int(port)))
        sock.listen(128)
    except OSError as e:
        sock.close()
        raise E.UsageError(f"Lodovico could not start on port {port} (it may already be in use).",
                           "Close the other Lodovico window, or choose another port, e.g. lodovico serve --port 8766.",
                           detail=repr(e)) from None
    app = create_app()
    url = f"http://{'[::1]' if host == '::1' else '127.0.0.1'}:{port}/?token={app.state.token}"
    print("Lodovico is running. Open this link in your web browser:")
    print(f"  {url}")
    print("Keep this window open while you work; press Ctrl+C to stop.", flush=True)
    if open_browser:
        import webbrowser
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    config = uvicorn.Config(app, log_level="warning", access_log=False, timeout_graceful_shutdown=3)
    try:
        uvicorn.Server(config).run(sockets=[sock])
    finally:
        sock.close()
