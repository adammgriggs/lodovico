"""Page pictures, layout, turning a page, and clearing a page's symbols."""

from __future__ import annotations

import logging
import re

from fastapi import FastAPI
from fastapi.responses import FileResponse, Response

from .. import errors as E
from .. import ops, tiles
from ..jobs import Job
from ..service_models import DetectRequest, PageMeta, PageMove, PageOrder, PagesRemove, TurnRequest
from .common import PAGE_RE, TILEKEY_RE

from .context import ServiceContext

log = logging.getLogger("lodovico.service")


def register_pages(app: FastAPI, ctx: ServiceContext) -> None:
    """Attach this group of routes to the local service."""
    _project = ctx.project
    _project_path = ctx.project_path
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
        # A tile is a file in the project folder. Opening the whole project
        # for every tile used to re-read the manifest and the MEI.
        root = _project_path(h)
        m = re.fullmatch(r"(\d{1,6})_(\d{1,6})\.jpg", tile)
        if not TILEKEY_RE.match(key) or not level.isdigit() or int(level) > 40 or not m:
            return Response(status_code=404)
        f = root / "tiles" / key / str(int(level)) / f"{int(m.group(1))}_{int(m.group(2))}.jpg"
        if not f.is_file():
            return Response(status_code=404)
        return FileResponse(f, media_type="image/jpeg",
                            headers={"Cache-Control": "private, max-age=31536000, immutable"})

    @app.get("/api/p/{h}/tiles/{key}/thumb.jpg")
    def thumb(h: str, key: str):
        root = _project_path(h)
        if not TILEKEY_RE.match(key):
            return Response(status_code=404)
        f = root / "tiles" / key / "thumb.jpg"
        if not f.is_file():
            return Response(status_code=404)
        return FileResponse(f, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})

    @app.get("/api/p/{h}/pages/{pid}/thumb.jpg")
    def page_thumb(h: str, pid: str):
        """A small picture of one page. Made when first asked for, then cached."""
        proj = _project(h)
        if not PAGE_RE.match(pid) or proj.data.page(pid) is None:
            return Response(status_code=404)
        from ..thumbs import ensure
        try:
            f = ensure(proj, pid)
        except E.LodovicoError as e:
            log.info("thumbnail %s: %s", pid, e.message)
            return Response(status_code=404)
        if not f.is_file():
            return Response(status_code=404)
        return FileResponse(f, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})

    @app.post("/api/p/{h}/detect")
    def detect_job(h: str, req: DetectRequest) -> dict:
        from ..detect import detect_page
        proj = _project(h)
        pids = _pages_to_read(proj, req.pages)

        def run(job: Job):
            from .common import run_page_jobs
            return run_page_jobs(
                job, pids, h,
                progress=lambda pg, pid: f"Finding staves: {pg.label if pg else pid}",
                work=lambda p, pid, job: detect_page(p, pid, replace=req.suggest, cancel=job.cancel),
                error_text=lambda e: e.message,
                jobs=jobs, project=_project, changed=_changed, log=log,
                log_fmt="detect %s failed: %s | %s",
            )
        return jobs.submit("detect", f"Finding staves on {len(pids)} page(s)", run, handle=h).to_dict()

    @app.get("/api/p/{h}/pages/{pid}/layout")
    def page_layout(h: str, pid: str) -> dict:
        from ..detect import read_layout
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
    def clear_page_symbols(h: str, pid: str, scope: str = "symbols") -> dict:
        proj = _project(h)
        if proj.data.page(pid) is None:
            raise E.UsageError("There is no such page in this project.")
        if scope == "all":
            result = ops.clear_page(proj, pid)
            _changed(h, proj)
            jobs.notify_event({"type": "layout", "handle": h, "page": pid})
            return result
        if scope not in ("symbols", "", None):
            raise E.UsageError("Say whether to clear the symbols only, or the whole page (scope=all).")
        result = ops.clear_page_symbols(proj, pid)
        _changed(h, proj)
        return result

    @app.post("/api/p/{h}/pages/{pid}/restore")
    def restore_page(h: str, pid: str, body: dict) -> dict:
        """Put back a page that Clear page wiped. The screens send the snapshot from that wipe."""
        proj = _project(h)
        if proj.data.page(pid) is None:
            raise E.UsageError("There is no such page in this project.")
        result = ops.restore_page(proj, pid, body.get("snapshot") if isinstance(body, dict) else None)
        _changed(h, proj)
        jobs.notify_event({"type": "layout", "handle": h, "page": pid})
        return result

    @app.delete("/api/p/{h}/pages/{pid}")
    def remove_page(h: str, pid: str) -> dict:
        proj = _project(h)
        if not PAGE_RE.match(pid):
            raise E.UsageError("That page id is not valid.")
        n = ops.remove_page(proj, pid)
        _changed(h, proj)
        return {"removed": pid, "regions_removed": n}

    @app.post("/api/p/{h}/pages/remove")
    def remove_pages(h: str, req: PagesRemove) -> dict:
        proj = _project(h)
        ids = []
        for pid in req.ids:
            if not PAGE_RE.match(pid):
                raise E.UsageError("That page id is not valid.")
            if pid not in ids:
                ids.append(pid)
        total = 0
        for pid in ids:
            total += ops.remove_page(proj, pid)
        _changed(h, proj)
        return {"removed": ids, "regions_removed": total}

    @app.patch("/api/p/{h}/pages/{pid}")
    def patch_page(h: str, pid: str, req: PageMeta) -> dict:
        from ..collation import set_page
        proj = _project(h)
        if not PAGE_RE.match(pid):
            raise E.UsageError("There is no such page in this project.")
        pg = set_page(proj, pid, label=req.label, kind=req.kind)
        _changed(h, proj)
        return pg.model_dump()

    @app.post("/api/p/{h}/pages/move")
    def move_pages(h: str, req: PageMove) -> dict:
        from ..collation import move_pages as move
        proj = _project(h)
        if not BOOK_RE.match(req.book):
            raise E.UsageError("There is no such book in this project.")
        move(proj, req.pages, req.book, req.index)
        _changed(h, proj)
        return {"ok": True}

    @app.post("/api/p/{h}/pages/order")
    def order_pages(h: str, req: PageOrder) -> dict:
        from ..collation import reorder_pages
        proj = _project(h)
        if not BOOK_RE.match(req.book):
            raise E.UsageError("There is no such book in this project.")
        reorder_pages(proj, req.book, req.pages)
        _changed(h, proj)
        return {"ok": True}
