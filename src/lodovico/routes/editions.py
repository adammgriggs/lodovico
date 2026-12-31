"""Piece details, sources and licences, lyric underlay, and MuseScore export."""

from __future__ import annotations

import logging
import secrets
import shutil
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse

from .. import errors as E
from .. import ops
from ..fsio import sanitize_filename
from ..service import clean_transfers, transfer_dir
from ..service_models import (
    ExportLy, ExportMscz, PieceCreate, PiecePatch, PieceUpdate, RightsUpdate,
    UnderlayEdit, UnderlayRead, UnderlayReconnect, WorkingUpdate,
)
from .common import PAGE_RE, PIECE_RE, REGION_RE, SYLLABLE_RE, UPLOAD_RE

from .context import ServiceContext

log = logging.getLogger("lodovico.service")


def register_editions(app: FastAPI, ctx: ServiceContext) -> None:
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
    @app.put("/api/p/{h}/piece")
    def put_piece(h: str, req: PieceUpdate) -> dict:
        proj = _project(h)
        fields = {}
        for key in req.model_fields_set:
            fields[key] = getattr(req, key)
        saved = ops.set_piece(proj, fields)
        _changed(h, proj)
        return saved

    @app.get("/api/p/{h}/sources")
    def sources(h: str) -> list:
        proj = _project(h)
        return [{"id": s.id, "name": s.original_name, "rights": s.rights.model_dump() if s.rights else None}
                for s in proj.data.sources]

    @app.put("/api/p/{h}/rights")
    def put_rights(h: str, req: RightsUpdate) -> dict:
        from ..vocab import LICENCES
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

    @app.get("/api/underlay/lexicons")
    def underlay_lexicons() -> dict:
        """Language dictionaries the underlay reader can load."""
        from ..underlay.lexicon import available_lexicons
        from ..underlay.ocr import ocr_available
        return {"lexicons": available_lexicons(), "ocr": ocr_available()}

    @app.get("/api/p/{h}/pages/{pid}/underlay")
    def page_underlay(h: str, pid: str) -> dict:
        from ..underlay.run import list_page_syllables
        proj = _project(h)
        if not PAGE_RE.match(pid) or proj.data.page(pid) is None:
            raise E.UsageError("There is no such page in this project.")
        return {"page": pid, "syllables": list_page_syllables(proj, pid)}

    @app.post("/api/p/{h}/pages/{pid}/underlay")
    def run_underlay(h: str, pid: str, req: UnderlayRead | None = None) -> dict:
        """Read the printed underlay of one page and attach syllables to notes."""
        from ..underlay.run import read_page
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
        from ..underlay.run import edit_syllable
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
        from ..underlay.run import reconnect_syllable
        proj = _project(h)
        if not SYLLABLE_RE.match(sid) or not REGION_RE.match(req.note_id):
            raise E.UsageError("Say which syllable and which note.")
        result = reconnect_syllable(proj, sid, req.note_id)
        _changed(h, proj)
        return result

    @app.post("/api/p/{h}/pieces")
    def create_piece(h: str, req: PieceCreate) -> dict:
        from ..collation import create_piece as add_piece
        proj = _project(h)
        pc = add_piece(proj, req.name, req.pages)
        _changed(h, proj)
        return pc.model_dump()

    @app.patch("/api/p/{h}/pieces/{pid}")
    def patch_piece(h: str, pid: str, req: PiecePatch) -> dict:
        from ..collation import rename_piece, set_piece_pages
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
        from ..collation import delete_piece
        proj = _project(h)
        if not PIECE_RE.match(pid):
            raise E.UsageError("There is no such piece in this project.")
        delete_piece(proj, pid)
        _changed(h, proj)
        return {"removed": pid}

    @app.post("/api/p/{h}/working")
    def update_working(h: str, req: WorkingUpdate) -> dict:
        from ..collation import add_working, remove_working, set_working, use_piece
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

    @app.post("/api/p/{h}/export/mscz")
    def export_mscz(h: str, req: ExportMscz) -> dict:
        """Export the current reading of a page (or of the whole project) as a MuseScore 3 .mscz file."""
        from ..editions.write_mscz import voice_from_pages, write_mscz
        from ..fsio import sanitize_filename
        from ..collation import pages_for_export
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

    @app.post("/api/p/{h}/export/ly")
    def export_ly(h: str, req: ExportLy) -> dict:
        """Export the current reading as a LilyPond file, using the built-in default template."""
        from ..editions.write_ly import write_ly
        from ..editions.write_mscz import voice_from_pages
        from ..editions.ly_template import default_template
        from ..meaning import metadata_from_project
        from ..fsio import sanitize_filename
        from ..collation import pages_for_export
        proj = _project(h)
        if req.page and not PAGE_RE.match(req.page):
            raise E.UsageError("There is no such page in this project.")
        if req.symbol and not REGION_RE.match(req.symbol):
            raise E.UsageError("That symbol id is not valid.")
        pages = pages_for_export(proj, page=req.page, piece=req.piece, working=req.working)
        voice = voice_from_pages(proj, pages, diplomatic=True, staff=req.staff, symbol=req.symbol)
        meta = metadata_from_project(proj)
        piece = proj.data.piece
        title = (req.title or proj.data.title or piece.imprint or "Untitled")[:300]
        label = (req.label or meta.part_name or piece.part or "Voice")[:80]
        name = sanitize_filename(req.name.strip(), 100) if req.name.strip() else ""
        name = name or sanitize_filename(title, 80) + ".ly"
        if not name.lower().endswith(".ly"):
            name += ".ly"
        tmpl = default_template()
        tmpl.breaks = bool(req.breaks)
        clean_transfers("exports")
        uid = secrets.token_hex(8)
        d = transfer_dir("exports") / uid
        try:
            d.mkdir(parents=True)
            rep = write_ly(voice, d / name, title=title, label=label, metadata=meta, template=tmpl)
            return {"download": uid, "name": name, "size": Path(rep.path).stat().st_size, **rep.to_dict()}
        except OSError as e:
            shutil.rmtree(d, ignore_errors=True)
            raise E.storage_error_from_oserror(e, "prepare the LilyPond file") from None
        except BaseException:
            shutil.rmtree(d, ignore_errors=True)
            raise
