"""Opening a project, the built screens, imports, saved project files, and background jobs."""

from __future__ import annotations

import asyncio
import hmac
import json
import logging
import re
import secrets
import shutil
import time
from importlib import resources
from pathlib import Path

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response

from .. import __version__
from .. import errors as E
from .. import ops
from ..fsio import atomic_write_bytes, sanitize_filename
from ..importer import import_files, import_iiif
from ..jobs import Job
from ..limits import Limits
from ..project import Project
from ..service_models import (
    ArchiveOpen, ArchiveRef, BookCreate, BookMove, BookOrder, BookRename,
    ExportLodovico, HoldingCreate, HoldingPatch, IIIFImport, NewProject,
    OpenProject, PathImport, UploadImport, ValidateRequest,
)
from .common import BOOK_RE, COOKIE, HOLDING_RE, PAGE_RE, UPLOAD_RE

from .context import ServiceContext

log = logging.getLogger("lodovico.service")


def _static_dir() -> Path:
    return Path(str(resources.files("lodovico") / "web" / "static"))


def register_session(app: FastAPI, ctx: ServiceContext) -> None:
    """Attach the screens, session, import, archive and job routes."""
    from ..service import (
        MAX_PENDING_UPLOADS, clean_transfers, config_dir, projects_dir, transfer_dir,
    )
    _project = ctx.project
    _changed = ctx.changed
    jobs = ctx.jobs
    _handle_for = ctx.handle_for
    _remember = ctx.remember
    _state = ctx.state
    _queue_thumbs = ctx.queue_thumbs
    _pages_to_read = ctx.pages_to_read
    _queue_pyramid = ctx.queue_pyramid
    _tile_dir = ctx.tile_dir
    _queue_adapt = ctx.queue_adapt
    _host_ok = ctx.host_ok
    _cookie_ok = ctx.cookie_ok
    ws_clients = ctx.ws_clients
    token = ctx.token
    fetcher_factory = ctx.fetcher_factory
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

    @app.post("/api/p/{h}/holdings")
    def create_holding(h: str, req: HoldingCreate) -> dict:
        from ..collation import create_holding as add_holding
        proj = _project(h)
        src = add_holding(proj, req.name, kind=req.kind, siglum=req.siglum, profile_id=req.profile_id)
        _changed(h, proj)
        return src.model_dump()

    @app.patch("/api/p/{h}/holdings/{sid}")
    def patch_holding(h: str, sid: str, req: HoldingPatch) -> dict:
        from ..collation import update_holding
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
        from ..collation import delete_holding
        proj = _project(h)
        if not HOLDING_RE.match(sid):
            raise E.UsageError("There is no such source in this project.")
        delete_holding(proj, sid)
        _changed(h, proj)
        return {"removed": sid}

    @app.post("/api/p/{h}/books/{bid}/source")
    def book_source(h: str, bid: str, req: BookMove) -> dict:
        from ..collation import move_book
        proj = _project(h)
        if not BOOK_RE.match(bid) or not HOLDING_RE.match(req.holding):
            raise E.UsageError("Say which book and which source.")
        b = move_book(proj, bid, req.holding)
        _changed(h, proj)
        return b.model_dump()

    @app.post("/api/p/{h}/books")
    def create_book(h: str, req: BookCreate) -> dict:
        from ..collation import create_book as add_book
        proj = _project(h)
        b = add_book(proj, req.name, req.holding)
        _changed(h, proj)
        return b.model_dump()

    @app.patch("/api/p/{h}/books/{bid}")
    def rename_book(h: str, bid: str, req: BookRename) -> dict:
        from ..collation import rename_book as ren
        proj = _project(h)
        if not BOOK_RE.match(bid):
            raise E.UsageError("There is no such book in this project.")
        b = ren(proj, bid, req.name)
        _changed(h, proj)
        return b.model_dump()

    @app.post("/api/p/{h}/books/order")
    def order_books(h: str, req: BookOrder) -> dict:
        from ..collation import reorder_books
        proj = _project(h)
        books = reorder_books(proj, req.ids)
        _changed(h, proj)
        return {"books": [b.model_dump() for b in books]}

    @app.delete("/api/p/{h}/books/{bid}")
    def remove_book(h: str, bid: str) -> dict:
        from ..collation import delete_book
        proj = _project(h)
        if not BOOK_RE.match(bid):
            raise E.UsageError("There is no such book in this project.")
        delete_book(proj, bid)
        _changed(h, proj)
        return {"removed": bid}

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
        from .. import library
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

    @app.post("/api/p/{h}/export/lodovico")
    def export_lodovico(h: str, req: ExportLodovico) -> dict:
        """Save as .lodovico: pack the whole project (with unsaved autosave work) into one file to download."""
        from ..archive import default_archive_name, pack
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
                 "mscx": "application/x-musescore", "ly": "text/plain; charset=utf-8"}.get(
                     f.suffix.lower().lstrip("."), "application/octet-stream")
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
        from ..archive import free_name, inspect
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
        from ..archive import open_archive
        f = _transfer_file("incoming", req.upload)
        dest = _destination(req.path)
        if dest.exists():
            from ..archive import free_name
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
