"""Importing images and PDFs into a project.

For each file:

1. Check it: by content, size and readability (nothing is decoded yet).
2. Copy it into the project's staging area, computing its SHA-256 checksum.
   Everything after this works on the copy, so a file changing underneath us
   cannot cause trouble.
3. Decode the chosen pages in a helper process with time and memory limits.
   If the helper crashes or hangs on one page, that page is marked as failed
   and a fresh helper carries on with the rest.
4. Lock the project and add the original file and the pages in one save.
"""

from __future__ import annotations

import contextlib
import logging
import os
import shutil
import threading
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable

from . import errors as E
from .fsio import copy_with_hash, sanitize_filename, sha256_file
from .collation import book_title_for_file, fresh_book
from .model import Page, SourceFile, clean_text, now_iso
from .pagesel import format_pages
from .project import Project
from .sniff import JPEG, PDF, PNG, TIFF, check_file
from .worker import Cancelled, run_isolated

log = logging.getLogger("lodovico.import")

_EXT = {PNG: "png", JPEG: "jpg", TIFF: "tif", PDF: "pdf"}
MAX_RESTARTS = 50


@dataclass
class FileReport:
    file: str
    status: str = "pending"          # ok, partial, failed, duplicate
    message: str = ""
    hint: str | None = None
    source_id: str | None = None
    pages_added: list[str] = field(default_factory=list)
    pages_failed: list[dict] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    exit_code: int = 0


@dataclass
class ImportReport:
    files: list[FileReport] = field(default_factory=list)

    @property
    def pages_added(self) -> int:
        return sum(len(f.pages_added) for f in self.files)

    @property
    def exit_code(self) -> int:
        if not self.files:
            return E.ExitCode.USAGE
        failed = [f for f in self.files if f.status == "failed"]
        partial = [f for f in self.files if f.status == "partial"]
        if not failed and not partial:
            return E.ExitCode.OK
        if self.pages_added or any(f.status in ("ok", "duplicate") for f in self.files):
            return E.ExitCode.PARTIAL
        if len(failed) == 1:
            return failed[0].exit_code or E.ExitCode.BAD_INPUT
        return E.ExitCode.BAD_INPUT if all(f.exit_code == E.ExitCode.BAD_INPUT for f in failed) \
            else max(f.exit_code for f in failed)

    def to_dict(self) -> dict:
        return {"pages_added": self.pages_added, "exit_code": self.exit_code,
                "files": [asdict(f) for f in self.files]}


def _decode(staged: Path, fmt: str, out_dir: Path, project: Project, selection: str | None,
            dpi: int, name: str, progress: Callable | None, cancel: threading.Event | None):
    """Decode with crash/hang recovery. Returns (total, ok_records, failed_records)."""
    lim = project.limits
    func = "lodovico.imaging:render_pdf" if fmt == PDF else "lodovico.imaging:decode_image_file"
    ok: dict[int, dict] = {}
    failed: dict[int, dict] = {}
    total: int | None = None
    wanted: list[int] | None = None
    explicit: list[int] | None = None
    for _attempt in range(MAX_RESTARTS + 1):
        state = {"current": None}

        def on_msg(kind, payload):
            nonlocal total, wanted
            if kind == "total":
                total = payload
            elif kind == "wanted" and wanted is None:
                wanted = list(payload)
            elif kind == "start":
                state["current"] = payload
            elif kind == "page":
                state["current"] = None
                (ok if payload.get("status") == "ok" else failed)[payload["index"]] = payload
                if progress:
                    progress(name, payload, len(ok) + len(failed), len(wanted or []))

        kwargs = {"path": str(staged), "out_dir": str(out_dir), "limits": lim.to_dict(), "name": name}
        if fmt == PDF:
            kwargs.update(pages=explicit, selection=selection if explicit is None else None, dpi=dpi)
        else:
            kwargs.update(fmt=fmt, frames=explicit, selection=selection if explicit is None else None)
        n_expected = len(explicit) if explicit is not None else lim.max_import_pages
        try:
            run_isolated(func, kwargs,
                         total_timeout=lim.worker_timeout_s + lim.worker_page_timeout_s * n_expected,
                         idle_timeout=lim.worker_page_timeout_s,
                         memory_bytes=lim.worker_memory_bytes, on_message=on_msg, cancel=cancel)
            return total, ok, failed
        except Cancelled:
            raise
        except (E.WorkerCrashed, E.LimitExceeded) as e:
            cur = state["current"]
            if wanted is None or cur is None:
                raise  # failed before any page started: the whole file is unreadable
            failed[cur] = {"index": cur, "status": "failed", "error": type(e).__name__,
                           "message": e.message if name in e.message and (total or 1) == 1 else
                           (f"Page {cur + 1} of '{name}': " if (total or 1) > 1 else f"'{name}': ") + e.message,
                           "hint": e.hint}
            log.warning("page %s of %s failed in worker: %s (%s)", cur, name, e.message, e.detail)
            remaining = [i for i in wanted if i not in ok and i not in failed]
            if not remaining:
                return total, ok, failed
            explicit = remaining
    # Too many restarts: give up on the rest.
    for i in (wanted or []):
        if i not in ok and i not in failed:
            failed[i] = {"index": i, "status": "failed", "error": "WorkerCrashed",
                         "message": f"Page {i + 1} of '{name}' was skipped after repeated failures."}
    return total, ok, failed


def _rights_or_none(rights: dict | None):
    if not rights:
        return None
    from pydantic import ValidationError

    from .model import Rights
    try:
        return Rights.model_validate(rights)
    except ValidationError:
        log.warning("ignoring invalid licence details from the source: %r", rights)
        return None


def import_files(project: Project, files: list[str | os.PathLike], *, pages: str | None = None,
                 dpi: int | None = None, progress: Callable | None = None,
                 cancel: threading.Event | None = None, holding: str | None = None) -> ImportReport:
    report = ImportReport()
    lim = project.limits
    dpi = int(dpi or lim.pdf_dpi_default)
    if not 10 <= dpi <= lim.pdf_dpi_max:
        raise E.UsageError(f"The resolution must be between 10 and {lim.pdf_dpi_max} dpi.")
    if not files:
        raise E.UsageError("No files were given to import.")
    for f in files:
        fr = FileReport(file=str(f))
        report.files.append(fr)
        try:
            _import_one(project, Path(f), fr, pages, dpi, progress, cancel, holding=holding)
        except Cancelled:
            fr.status, fr.message = "failed", "Cancelled."
            fr.exit_code = E.ExitCode.INTERRUPTED
            raise
        except E.LodovicoError as e:
            fr.status, fr.message, fr.hint, fr.exit_code = "failed", e.message, e.hint, e.exit_code
            log.info("import of %s failed: %s | %s", f, e.message, e.detail)
        except Exception as e:  # noqa: BLE001 - one bad file never stops the others
            log.exception("unexpected error importing %s", f)
            fr.status = "failed"
            fr.message = f"Something unexpected went wrong importing '{Path(f).name}'."
            fr.hint = "The details were written to the log."
            fr.exit_code = E.ExitCode.UNEXPECTED
    return report


def _import_one(project: Project, src: Path, fr: FileReport, pages: str | None, dpi: int,
                progress, cancel, origin: dict | None = None, display_name: str | None = None,
                rights: dict | None = None, share_book: str | None = None,
                holding: str | None = None) -> None:
    lim = project.limits
    display_name = clean_text(display_name or src.name, 300) or "file"
    fmt, _size = check_file(src, lim)
    staging_root = project.path / ".staging"
    job = staging_root / uuid.uuid4().hex
    try:
        try:
            job.mkdir(parents=True)
            (job / "out").mkdir()
        except OSError as e:
            raise E.storage_error_from_oserror(e, "prepare the import") from None
        staged = job / f"original.{_EXT[fmt]}"
        sha, size = copy_with_hash(src, staged, lim.max_file_bytes, "copy the file into the project")
        if size == 0:
            raise E.DamagedFile(f"The file '{display_name}' is empty (0 bytes).")
        existing = next((s for s in project.data.sources if s.sha256 == sha), None)
        total, ok, failed = _decode(staged, fmt, job / "out", project, pages, dpi, display_name,
                                    progress, cancel)
        if not ok:
            first = next(iter(failed.values()), None)
            if first and len(failed) == 1 and total == 1:
                raise E.DamagedFile(first.get("message", f"'{display_name}' could not be read."),
                                    first.get("hint"))
            raise E.DamagedFile(f"None of the chosen pages of '{display_name}' could be read.",
                                "The file is probably damaged. Try getting a fresh copy.")
        # Commit under the project lock. One new file becomes one book, named
        # after the file. Further pages of a file already imported join its book.
        added: list[str] = []
        notes_out: list[str] = []
        book_name = ""
        with project.transaction() as d:
            source = next((s for s in d.sources if s.sha256 == sha), None)
            if source is None:
                sid = d.next_id("source")
                stem = sanitize_filename(display_name if origin else (src.stem or "file"), 60)
                stored = f"sources/{sid}__{stem}.{_EXT[fmt]}"
                target = project.path / stored
                os.replace(staged, target)
                source = SourceFile(id=sid, stored=stored, original_name=display_name, format=fmt, size=size,
                                    sha256=sha, total_pages=int(total or 1), imported_at=now_iso(),
                                    rights=_rights_or_none(rights))
                d.sources.append(source)
            else:
                notes_out.append(f"This file is already in the project as {source.id}; "
                                "only pages not already imported were added.")
            sid_final = source.id
            have = {pg.index_in_source for pg in d.pages if pg.source_id == source.id}
            if origin and have:
                notes_out.append(f"The same image is already in the project (from {source.original_name}); "
                                 "it was not added twice.")
            prior = next((p for p in d.pages if p.source_id == source.id and p.book_id), None)
            parent_id = holding
            if share_book:
                shared = clean_text(share_book, 200) or "Book"
                bk = next((b for b in d.books if b.name == shared and (not parent_id or b.holding_id == parent_id)), None)
                if bk is None and prior is not None:
                    bk = next((b for b in d.books if b.id == prior.book_id), None)
                if bk is None:
                    bk = fresh_book(d, shared, holding_id=parent_id)
            elif prior is not None:
                bk = next(b for b in d.books if b.id == prior.book_id)
            else:
                bk = fresh_book(d, book_title_for_file(display_name), unique=True, holding_id=parent_id)
            book_name = bk.name
            numbered = 1 + sum(1 for p in d.pages if p.book_id == bk.id)
            for i in sorted(ok):
                rec = ok[i]
                if i in have:
                    continue
                pid = d.next_id("page")
                if rec.get("derived"):
                    image = f"derived/{pid}.png"
                    os.replace(job / "out" / rec["derived"], project.path / image)
                    img_sha = sha256_file(project.path / image)
                else:
                    image, img_sha = source.stored, source.sha256
                notes = [clean_text(n, 200) for n in rec.get("notes", [])][:10]
                folio = ""
                if origin and origin.get("canvas_label"):
                    folio = clean_text(str(origin.get("canvas_label") or ""), 300)
                label = folio or str(numbered)
                numbered += 1
                d.pages.append(Page(
                    id=pid, source_id=source.id, index_in_source=i,
                    label=label, book_id=bk.id, kind="music",
                    width=rec["width"], height=rec["height"], image=image, image_sha256=img_sha,
                    derived=bool(rec.get("derived")), original_mode=str(rec.get("original_mode", ""))[:20],
                    orientation=int(rec.get("orientation") or 1), dpi=rec.get("dpi"), notes=notes,
                    iiif=origin))
                if pid not in d.working:
                    d.working.append(pid)
                added.append(pid)
                notes_out.extend(f"{pid}: {n}" for n in notes)
        fr.source_id, fr.pages_added = sid_final, added
        fr.notes.extend(notes_out)
        fr.pages_failed = [{"page": i + 1, "message": r.get("message", ""), "hint": r.get("hint")}
                           for i, r in sorted(failed.items())]
        if existing and not fr.pages_added and not failed:
            fr.status = "duplicate"
            fr.message = f"'{display_name}' and the chosen pages are already in the project; nothing was added."
        elif failed:
            fr.status = "partial"
            fr.exit_code = E.ExitCode.PARTIAL
            bad = format_pages([i for i in failed])
            fr.message = (f"Imported {len(fr.pages_added)} page(s) from '{display_name}' into '{book_name}'. "
                          f"Page(s) {bad} could not be read.")
            fr.hint = "The other pages are fine. Try re-downloading the file for the damaged pages."
        else:
            fr.status = "ok"
            fr.message = (f"Imported {len(fr.pages_added)} page(s) from '{display_name}' into '{book_name}'. "
                          "They are in the working set. Choose a piece when you only want to read a few pages.")
    finally:
        shutil.rmtree(job, ignore_errors=True)
        with contextlib.suppress(OSError):
            staging_root.rmdir()  # only succeeds when empty


def import_iiif(project: Project, url: str, *, pages: str | None = None, max_width: int | None = None,
                refresh: bool = False, progress: Callable | None = None,
                cancel: threading.Event | None = None, fetcher=None, holding: str | None = None) -> ImportReport:
    """Import pages from a IIIF manifest (or a single IIIF image service).

    A manifest from the demo library (see library.py) gets the library's licence record,
    its default pages when none are given, and its cap on pages per import."""
    from . import iiif, library
    from .net import Fetcher
    entry = library.find_by_manifest(url)
    if entry is not None and not (pages or "").strip():
        pages = entry.default_pages
    if max_width is not None and not (100 <= int(max_width) <= 100_000):
        raise E.UsageError("The maximum width must be between 100 and 100,000 pixels.")
    own = fetcher is None
    fetcher = fetcher or Fetcher(cancel=cancel)
    report = ImportReport()
    try:
        info = iiif.load_manifest(url, fetcher, refresh=refresh)
        indices = iiif.select(info, pages, project.limits)
        if entry is not None and len(indices) > entry.max_pages:
            raise E.BadPageSelection(
                f"That is {len(indices)} pages; {entry.holder} asks that this item is not bulk-downloaded, "
                f"so one import takes at most {entry.max_pages}.", "Choose a few pages, e.g. --pages 32,36.")
        rights = dict(entry.rights) if entry is not None else info.rights_record()

        def dl_progress(done, total, canvas, state):
            if progress:
                progress(info.label, {"index": canvas.index, "status": state, "stage": "download"}, done, total)

        pages_dl = iiif.download_pages(info, indices, fetcher, project.limits, max_width=max_width,
                                       refresh=refresh, progress=dl_progress)
    finally:
        if own:
            fetcher.close()
    for dp in pages_dl:
        c = dp.canvas
        name = f"{info.label} - {c.label}"[:200]
        fr = FileReport(file=c.id)
        report.files.append(fr)
        if dp.path is None:
            fr.status, fr.message, fr.hint = "failed", f"'{c.label}': {dp.error}", dp.hint
            fr.exit_code = E.ExitCode.BAD_INPUT
            continue
        origin = {"manifest": info.url if info.version else None, "canvas": c.id if info.version else None,
                  "image": dp.image_url, "canvas_label": c.label}
        try:
            _import_one(project, dp.path, fr, None, project.limits.pdf_dpi_default, None, cancel,
                        origin=origin, display_name=name, rights=rights, share_book=info.label or "IIIF",
                        holding=holding)
        except Cancelled:
            fr.status, fr.message, fr.exit_code = "failed", "Cancelled.", E.ExitCode.INTERRUPTED
            raise
        except E.LodovicoError as e:
            fr.status, fr.message, fr.hint, fr.exit_code = "failed", e.message, e.hint, e.exit_code
        except Exception:  # noqa: BLE001
            log.exception("unexpected error importing IIIF canvas %s", c.id)
            fr.status, fr.message, fr.exit_code = "failed", f"Something unexpected went wrong with '{c.label}'.", 1
        if info.needs_auth and fr.status == "failed":
            fr.hint = (fr.hint or "") + " This manifest says some images need a sign-in."
    return report
