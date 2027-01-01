"""Regions on a page: add, change, remove, accept suggestions, read a page, mark a staff checked."""

from __future__ import annotations

import logging

from fastapi import FastAPI

from .. import errors as E
from .. import ops
from ..jobs import Job
from ..service_models import RegionCreate, RegionUpdate, StaffCheckRequest, Suggestions
from .common import PAGE_RE, REGION_RE

from .context import ServiceContext

log = logging.getLogger("lodovico.service")


def register_regions(app: FastAPI, ctx: ServiceContext) -> None:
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
    @app.post("/api/p/{h}/regions")
    def create_region(h: str, req: RegionCreate) -> dict:
        proj = _project(h)
        r = ops.add_region(proj, req.page, tuple(req.box), rotate=req.rotate, label=req.label, kind=req.kind,
                           clip=req.clip, region_id=req.id, cls=req.cls, status=req.status,
                           confidence=req.confidence, origin=req.origin, pos=req.pos, heeded=req.heeded,
                           edited=req.edited, was=req.was, intent=req.intent or "", clef_change=req.clef_change,
                           key_signature=req.key_signature, stem_up=req.stem_up, ligature=req.ligature)
        if r.kind in ("music", "staff"):
            from ..detect import ensure_staves_in_region
            ensure_staves_in_region(proj, r)
        _changed(h, proj)
        return r.model_dump()

    @app.patch("/api/p/{h}/regions/{rid}")
    def patch_region(h: str, rid: str, req: RegionUpdate) -> dict:
        proj = _project(h)
        if not REGION_RE.match(rid):
            raise E.BadRegion("That region id is not valid.")
        from ..reading import measured_position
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
        if "ligature" in given:
            extra["ligature"] = req.ligature
        if "intent" in given and req.intent is not None:
            extra["intent"] = req.intent
        if "clef_change" in given:
            extra["clef_change"] = bool(req.clef_change)
        restore = None
        if req.restore is not None:
            restore = {k: v for k, v in req.restore.model_dump().items() if k in req.restore.model_fields_set}
        before = next((x for x in proj.data.regions if x.id == rid), None)
        r = ops.update_region(proj, rid, box=tuple(req.box) if req.box else None, rotate=req.rotate,
                              label=req.label, kind=req.kind, clip=req.clip, cls=req.cls, status=req.status,
                              step=req.step, measure=lambda reg: measured_position(proj, reg), restore=restore,
                              **extra)
        _changed(h, proj)
        if before is not None and before.kind in ("staff", "music") and req.box is not None:
            jobs.notify_event({"type": "layout", "handle": h, "page": r.page_id})
        if (req.restore is None and r.intent == "reading" and proj.data.learn_recogniser
                and proj.data.recogniser == "staff-ctc" and r.page_id in proj.data.working):
            from ..collation import holding_of_page
            _queue_adapt(h, holding_of_page(proj.data, r.page_id))
        return r.model_dump()

    @app.post("/api/p/{h}/regions/{rid}/link-clefs")
    def link_clefs(h: str, rid: str) -> dict:
        """Copy this clef onto the other opening clefs of the same voice."""
        from ..clefs import link_opening_clefs
        proj = _project(h)
        if not REGION_RE.match(rid):
            raise E.BadRegion("That region id is not valid.")
        changed = link_opening_clefs(proj, rid)
        if changed:
            _changed(h, proj)
        return {"regions": [r.model_dump() for r in changed]}

    @app.post("/api/p/{h}/regions/{rid}/lock-custos")
    def lock_custos(h: str, rid: str) -> dict:
        """Move the custos or the next note so they still name the same pitch."""
        from ..custos import lock_from_edit
        proj = _project(h)
        if not REGION_RE.match(rid):
            raise E.BadRegion("That region id is not valid.")
        changed = lock_from_edit(proj, rid)
        if changed:
            _changed(h, proj)
        return {"regions": [r.model_dump() for r in changed]}

    @app.get("/api/p/{h}/pages/{pid}/reading")
    def page_reading(h: str, pid: str) -> dict:
        from ..reading import page_reading as read
        proj = _project(h)
        if not PAGE_RE.match(pid) or proj.data.page(pid) is None:
            raise E.UsageError("There is no such page in this project.")
        return read(proj, pid)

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

    @app.post("/api/p/{h}/staves/check")
    def check_staff(h: str, req: StaffCheckRequest) -> dict:
        from ..symbols.learn import set_staff_checked
        proj = _project(h)
        if not PAGE_RE.match(req.page):
            raise E.UsageError("That page id is not valid.")
        st = set_staff_checked(proj, req.page, req.staff, req.checked)
        _changed(h, proj)
        if req.checked and proj.data.learn_recogniser and proj.data.recogniser == "staff-ctc":
            from ..collation import holding_of_page
            _queue_adapt(h, holding_of_page(proj.data, req.page))
        if req.checked:
            from ..exchange import maybe_auto_send, ticked_unsent_pages, SEND_AT
            current = _project(h)
            if len(ticked_unsent_pages(current)) >= SEND_AT:
                def run(job: Job):
                    from ..project import Project
                    jobs.progress(job, 0, 1, "Sending checked exchange staves")
                    out = maybe_auto_send(Project.open(current.path))
                    _changed(h, Project.open(current.path))
                    jobs.progress(job, 1, 1, "Done")
                    return out or {"sent": 0}
                jobs.submit("exchange-send", "Sending checked exchange staves", run,
                            handle=h, key=f"exchange-send:{h}")
        return st

    @app.delete("/api/p/{h}/regions/{rid}")
    def remove_region(h: str, rid: str) -> dict:
        proj = _project(h)
        if not REGION_RE.match(rid):
            raise E.BadRegion("That region id is not valid.")
        ops.remove_region(proj, rid)
        _changed(h, proj)
        return {"removed": rid}
