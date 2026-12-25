"""The first /projects routes. Kept as they were so older callers and tests still work."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from .. import errors as E
from .. import ops
from ..importer import import_files
from ..project import Project
from ..service_models import ImportRequest, NewProject, RegionRequest, RegionUpdate
from .common import STATUS as _STATUS

from .context import ServiceContext

log = logging.getLogger("lodovico.service")


def register_legacy(app: FastAPI, ctx: ServiceContext) -> None:
    """Attach this group of routes to the local service."""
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
