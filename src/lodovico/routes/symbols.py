"""Finding symbols, the staff reader, recognition profiles, vocabulary, and training-data export."""

from __future__ import annotations

import logging
from pathlib import Path

from fastapi import FastAPI

from .. import errors as E
from ..service_models import (
    ExportStaves, ProfileCreate, ProfileRename, ProfileSelect, ReaderUpdate,
    SymbolsRequest, TrainingExport, TuneRequest,
)
from .common import HOLDING_RE, PROFILE_RE

from .context import ServiceContext

log = logging.getLogger("lodovico.service")


def register_symbols(app: FastAPI, ctx: ServiceContext) -> None:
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
    @app.post("/api/p/{h}/export/staves")
    def export_staves(h: str, req: ExportStaves) -> dict:
        """Export verified public-domain staves of the open project as one zip to download."""
        import secrets
        import shutil
        from ..fsio import sanitize_filename
        from ..service import clean_transfers, transfer_dir
        from ..staves import default_bundle_name, write_bundle
        proj = _project(h)
        title = proj.data.title or proj.path.name
        name = sanitize_filename(req.name.strip(), 100) if req.name.strip() else ""
        name = name or default_bundle_name(title)
        if not name.lower().endswith(".zip"):
            name += ".zip"
        clean_transfers("exports")
        uid = secrets.token_hex(8)
        d = transfer_dir("exports") / uid
        try:
            d.mkdir(parents=True)
            summary = write_bundle(proj, d / name)
            return {"download": uid, "name": name, "size": (d / name).stat().st_size, **summary}
        except OSError as e:
            shutil.rmtree(d, ignore_errors=True)
            raise E.storage_error_from_oserror(e, "prepare the staff bundle") from None
        except BaseException:
            shutil.rmtree(d, ignore_errors=True)
            raise

    @app.post("/api/p/{h}/export/training")
    def export_training(h: str, req: TrainingExport) -> dict:
        from ..dataset import export
        from ..fsio import check_path_text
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

    @app.post("/api/p/{h}/symbols")
    def symbols_job(h: str, req: SymbolsRequest) -> dict:
        from ..symbols.run import detect_symbols
        proj = _project(h)
        pids = _pages_to_read(proj, req.pages)

        def run(job: Job):
            from .common import run_page_jobs
            return run_page_jobs(
                job, pids, h,
                progress=lambda pg, pid: f"Finding symbols: {pg.label if pg else pid}",
                work=lambda p, pid, job: detect_symbols(p, pid, threshold=req.threshold, cancel=job.cancel,
                                                        recogniser=req.recogniser),
                error_text=lambda e: e.user_text(),
                jobs=jobs, project=_project, changed=_changed, log=log,
                log_fmt="symbols %s failed: %s | %s",
            )
        return jobs.submit("symbols", f"Finding symbols on {len(pids)} page(s)", run, handle=h).to_dict()

    @app.get("/api/p/{h}/recogniser")
    def get_recogniser(h: str) -> dict:
        from ..symbols.learn import reader_status
        return reader_status(_project(h))

    @app.put("/api/p/{h}/recogniser")
    def put_recogniser(h: str, req: ReaderUpdate) -> dict:
        from ..symbols.learn import set_reader
        proj = _project(h)
        st = set_reader(proj, recogniser=req.recogniser, learn=req.learn)
        _changed(h, proj)
        return st

    @app.post("/api/p/{h}/recogniser/reset")
    def reset_recogniser(h: str) -> dict:
        from ..symbols.learn import reset_adapted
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

    @app.get("/api/profiles")
    def list_model_profiles() -> dict:
        from ..symbols.profiles import ensure_base, list_profiles
        ensure_base()
        return {"profiles": list_profiles()}

    @app.get("/api/profiles/{profile_id}")
    def get_model_profile(profile_id: str) -> dict:
        from ..symbols.profiles import get_profile
        if not PROFILE_RE.match(profile_id):
            raise E.UsageError("That profile id is not valid.")
        return get_profile(profile_id)

    @app.post("/api/profiles")
    def create_model_profile(req: ProfileCreate) -> dict:
        from ..symbols.profiles import create_profile
        return create_profile(name=req.name, description=req.description,
                              parent_id=req.parent_id, blank=req.blank)

    @app.patch("/api/profiles/{profile_id}")
    def rename_model_profile(profile_id: str, req: ProfileRename) -> dict:
        from ..symbols.profiles import rename_profile
        if not PROFILE_RE.match(profile_id):
            raise E.UsageError("That profile id is not valid.")
        return rename_profile(profile_id, req.name, req.description)

    @app.post("/api/profiles/{profile_id}/reset")
    def reset_model_profile(profile_id: str) -> dict:
        from ..symbols.profiles import reset_profile
        if not PROFILE_RE.match(profile_id):
            raise E.UsageError("That profile id is not valid.")
        return reset_profile(profile_id)

    @app.delete("/api/profiles/{profile_id}")
    def delete_model_profile(profile_id: str) -> dict:
        from ..symbols.profiles import delete_profile
        if not PROFILE_RE.match(profile_id):
            raise E.UsageError("That profile id is not valid.")
        return delete_profile(profile_id)

    @app.get("/api/profiles/{profile_id}/metrics")
    def get_profile_metrics(profile_id: str) -> dict:
        from ..symbols.metrics import profile_metrics
        if not PROFILE_RE.match(profile_id):
            raise E.UsageError("That profile id is not valid.")
        return profile_metrics(profile_id)

    @app.get("/api/metrics")
    def get_metrics() -> dict:
        from ..symbols.metrics import overview
        return overview()

    @app.get("/api/p/{h}/metrics")
    def get_project_metrics(h: str) -> dict:
        from ..symbols.metrics import project_metrics
        return project_metrics(_project(h))

    @app.post("/api/p/{h}/profile")
    def select_project_profile(h: str, req: ProfileSelect) -> dict:
        from ..symbols.profiles import select_profile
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
        from ..symbols.profiles import select_profile
        proj = _project(h)
        if not HOLDING_RE.match(sid) or not PROFILE_RE.match(req.profile_id):
            raise E.UsageError("Say which source and which profile.")
        out = select_profile(proj, req.profile_id, source_id=sid)
        _changed(h, proj)
        return out

    @app.get("/api/vocabulary")
    def vocabulary() -> dict:
        from ..vocab import LICENCES, REGION_KINDS, SYMBOL_CLASSES
        return {"region_kinds": list(REGION_KINDS), "symbol_classes": SYMBOL_CLASSES, "licences": LICENCES}
