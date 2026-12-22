"""Small page pictures for the page browser.

Pictures are made one page at a time, cached in the project's ``thumbs`` folder,
and can be stopped. They are not part of the project file: a missing picture is
made again. Opening the browser does not decode every full-size page.
"""

from __future__ import annotations

import logging
import os
import threading
import uuid
from pathlib import Path

from . import errors as E

log = logging.getLogger("lodovico.thumbs")

THUMB = 160
_WRITE = threading.Lock()


def thumb_file(project, page_id: str) -> Path:
    # page ids are a fixed shape (p-0001); they cannot name a path outside this folder
    if not page_id or "/" in page_id or "\\" in page_id or page_id.startswith("."):
        raise E.UsageError("That page id is not valid.")
    return project.path / "thumbs" / f"{page_id}.jpg"


def discard(project, page_id: str) -> None:
    try:
        thumb_file(project, page_id).unlink(missing_ok=True)
    except (OSError, E.LodovicoError):
        pass


def _write(src: Path, dest: Path, limits) -> None:
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = limits.max_pixels
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(f".{dest.name}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        with Image.open(src) as im:
            # Header size, before any full decode. JPEG can then decode a reduced copy.
            w, h = im.size
            if w <= 0 or h <= 0 or w * h > limits.max_pixels or max(w, h) > limits.max_side:
                raise E.TooLarge("This page is too large to make a small picture of.")
            im.draft("RGB", (THUMB, THUMB))
            im.thumbnail((THUMB, THUMB), Image.Resampling.BOX)
            frame = im if im.mode == "RGB" else im.convert("RGB")
            frame.save(tmp, "JPEG", quality=70)
        os.replace(tmp, dest)
    except E.LodovicoError:
        raise
    except OSError as e:
        raise E.storage_error_from_oserror(e, "save a page picture") from None
    except Exception as e:  # noqa: BLE001 - one unreadable page must not stop the others
        raise E.DamagedFile("A small picture of this page could not be made.",
                            detail=repr(e)[:300]) from None
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass


def ensure(project, page_id: str) -> Path:
    """Return the cached picture, making it if needed. One picture is decoded at a time."""
    dest = thumb_file(project, page_id)
    if dest.is_file() and dest.stat().st_size > 0:
        return dest
    pg = project.data.page(page_id)
    if pg is None:
        raise E.UsageError("There is no such page in this project.")
    src = project.file(pg.image)
    with _WRITE:
        if dest.is_file() and dest.stat().st_size > 0:
            return dest
        _write(src, dest, project.limits)
    return dest


def pending(project) -> list:
    out = []
    for pg in project.data.pages:
        try:
            f = thumb_file(project, pg.id)
        except E.LodovicoError:
            continue
        if not f.is_file():
            out.append(pg)
    return out


def generate(project, *, cancel=None, progress=None) -> dict:
    """Make missing pictures, one page at a time. Stops when ``cancel`` is set.

    A page that cannot be pictured is skipped. The others continue.
    """
    pages = pending(project)
    total = len(pages)
    made = 0
    failed = 0
    for i, pg in enumerate(pages):
        if cancel is not None and cancel.is_set():
            break
        try:
            ensure(project, pg.id)
            made += 1
        except E.LodovicoError as e:
            failed += 1
            log.info("thumbnail %s skipped: %s", pg.id, e.message)
        if progress:
            progress(i + 1, total)
    return {"made": made, "failed": failed, "total": total,
            "cancelled": bool(cancel is not None and cancel.is_set())}
