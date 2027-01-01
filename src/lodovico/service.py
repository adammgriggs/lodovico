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

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.middleware.gzip import GZipMiddleware

from . import __version__, ops, tiles
from . import errors as E
from .fsio import atomic_write_bytes, sanitize_filename
from .importer import import_files, import_iiif
from .jobs import Job, JobManager
from .limits import Limits
from .project import Project
from .symbols.profiles import BASE_ID, PROFILE_ID_RE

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
PROFILE_RE = PROFILE_ID_RE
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


# Request models live in service_models.py; re-exported so older imports still work.
from .service_models import (
    NewProject, OpenProject, ImportRequest, PathImport, UploadImport, IIIFImport, RegionRequest, RegionCreate, RestoreFields, RegionUpdate, PieceUpdate, TrainingExport, Suggestions, DetectRequest, SymbolsRequest, ReaderUpdate, StaffCheckRequest, ProfileCreate, ProfileRename, ProfileSelect, TuneRequest, UnderlayRead, UnderlayEdit, UnderlayReconnect, TurnRequest, RightsUpdate, ExportLodovico, ExportMscz, BookCreate, HoldingCreate, HoldingPatch, BookRename, BookMove, BookOrder, PageMeta, PageMove, PageOrder, PieceCreate, PiecePatch, WorkingUpdate, ArchiveRef, ArchiveOpen, ValidateRequest,
)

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
    # Read-only project data, kept until the files on disk change.
    project_cache: dict[str, tuple] = {}
    cache_lock = threading.Lock()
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

    def _project_path(h: str) -> Path:
        if not HANDLE_RE.match(h or ""):
            raise E.ProjectNotFound("That project is not open.", "Open it again from the Project menu.")
        with handles_lock:
            path = handles.get(h)
        if path is None:
            raise E.ProjectNotFound("That project is not open (Lodovico may have been restarted).",
                                    "Open it again from the Project menu.")
        return path

    def _disk_stamp(path: Path):
        """A cheap mark of the project files. A CLI edit or a recovery changes it."""
        try:
            man = (path / "manifest.json").stat()
            mei = (path / "project.mei").stat()
            folder = path.stat()
        except OSError:
            return None
        return (man.st_mtime_ns, man.st_size, mei.st_mtime_ns, mei.st_size, folder.st_mtime_ns)

    def _project(h: str) -> Project:
        path = _project_path(h)
        stamp = _disk_stamp(path)
        key = str(path)
        with cache_lock:
            hit = project_cache.get(key)
            if hit is not None and stamp is not None and hit[0] == stamp:
                data, report, limits = hit[1], hit[2], hit[3]
                return Project(path, data, report, limits)
        proj = Project.open(path)
        with cache_lock:
            project_cache[key] = (_disk_stamp(path), proj.data, proj.report, proj.limits)
        return proj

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
                "profile_id": getattr(d, "profile_id", BASE_ID),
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

    adapt_again: set[str] = set()
    adapt_lock = threading.Lock()

    def _queue_adapt(h: str, source_id: str | None = None, *, auto_branch: bool = False) -> None:
        """Adapt one source. A correction on that source mid-run causes one more pass.

        Another source is a separate job, so a print and a manuscript never share a reader.
        The read-only base-mensural profile is not trained; pass auto_branch to copy it first.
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

    from .routes.context import ServiceContext
    from .routes.editions import register_editions
    from .routes.legacy import register_legacy
    from .routes.pages import register_pages
    from .routes.regions import register_regions
    from .routes.desktop import register_desktop
    from .routes.session import register_session
    from .routes.symbols import register_symbols

    ctx = ServiceContext(
        app=app, jobs=jobs, token=token, fetcher_factory=fetcher_factory,
        project=_project, changed=_changed, handle_for=_handle_for, remember=_remember,
        project_path=_project_path,
        state=_state, queue_thumbs=_queue_thumbs, pages_to_read=_pages_to_read,
        queue_pyramid=_queue_pyramid, tile_dir=_tile_dir, queue_adapt=_queue_adapt,
        host_ok=_host_ok, cookie_ok=_cookie_ok, ws_clients=ws_clients,
    )
    register_session(app, ctx)
    register_desktop(app, ctx)
    register_pages(app, ctx)
    register_regions(app, ctx)
    register_symbols(app, ctx)
    register_editions(app, ctx)
    register_legacy(app, ctx)

    # Compress large JSON answers (the project state lists every region).
    app.add_middleware(GZipMiddleware, minimum_size=500)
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
    try:
        from .dev_updater import update_available
        update_available()  # TEMPORARY: warm the check; a failure stays quiet
    except Exception:
        pass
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
