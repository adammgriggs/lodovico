"""Run layout detection for project pages and keep the results.

The analysis of each page (staff lines, systems, suggested regions) is kept in
``analysis/<page>-<image sha16>.json``. It is a cache: it can always be made again,
and it is ignored once the page's image changes. Suggested regions are written into
the project as regions with status "suggested" (see ops.replace_suggestions); the
person accepts, edits or rejects them. Regions they drew or accepted are never changed.
"""
from __future__ import annotations

import contextlib
import json
import logging
import shutil
import time
from pathlib import Path
from typing import Callable

from . import errors as E
from .fsio import atomic_write_bytes
from .layout import VERSION

log = logging.getLogger("lodovico.detect")

ANALYSIS_DIR = "analysis"
MAX_ANALYSIS_BYTES = 8 * 1024 * 1024


def analysis_file(project, page) -> Path:
    return project.path / ANALYSIS_DIR / f"{page.id}-{page.image_sha256[:16]}.json"


def read_layout(project, page_id: str) -> dict | None:
    """The saved analysis of a page, or None if there is none (or it is out of date or unreadable)."""
    pg = project.data.page(page_id)
    if pg is None:
        raise E.UsageError(f"There is no page '{str(page_id)[:40]}' in this project.")
    f = analysis_file(project, pg)
    try:
        if f.stat().st_size > MAX_ANALYSIS_BYTES:
            return None
        obj = json.loads(f.read_text("utf-8"))
    except (OSError, ValueError, RecursionError):
        return None
    if not isinstance(obj, dict) or obj.get("image_sha256") != pg.image_sha256:
        return None
    return obj


def write_layout(project, page_id: str, record: dict) -> None:
    """Save a page analysis that was already read, after the person changed a staff."""
    pg = project.data.page(page_id)
    if pg is None:
        raise E.UsageError(f"There is no page '{str(page_id)[:40]}' in this project.")
    if not isinstance(record, dict):
        raise E.UsageError("The page analysis is not readable.")
    record = dict(record)
    record["page"] = pg.id
    record["image_sha256"] = pg.image_sha256
    f = analysis_file(project, pg)
    f.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_bytes(f, json.dumps(record, ensure_ascii=False).encode(), "save the page analysis")


def remove_analysis(project_path: Path, page_id: str) -> None:
    with contextlib.suppress(OSError):
        for f in (project_path / ANALYSIS_DIR).glob(f"{page_id}-*.json"):
            f.unlink()


def stale_analysis(project_path: Path, pages) -> list[Path]:
    keep = {f"{pg.id}-{pg.image_sha256[:16]}.json" for pg in pages}
    out = []
    with contextlib.suppress(OSError):
        for f in (project_path / ANALYSIS_DIR).iterdir():
            if f.name not in keep:
                out.append(f)
    return out


def detect_page(project, page_id: str, *, replace: bool = True, cancel=None,
                on_message: Callable | None = None, deadline_s: float | None = None) -> dict:
    """Analyse one page in a helper process; save the analysis; replace earlier suggestions.

    Returns {"page", "staves", "systems", "suggested", "warnings", "seconds", "staff_space", "skew_deg"}.
    """
    from . import ops
    from .worker import run_isolated
    from .collation import require_working_page
    pg = require_working_page(project, page_id)
    lim = project.limits
    src = project.file(pg.image)
    from .fsio import sha256_file
    try:
        same = sha256_file(src) == pg.image_sha256
    except OSError:
        same = False
    if not same:
        raise E.DamagedFile(f"The image of page {pg.label[:60]} is missing, damaged or was changed outside Lodovico.",
                            "Run 'lodovico validate --repair' (or Check and repair in the screens).")
    budget = float(deadline_s if deadline_s is not None else min(120.0, lim.worker_page_timeout_s))
    t0 = time.monotonic()
    res = run_isolated("lodovico.layout:analyse_file",
                       {"src": str(src), "limits": lim.to_dict(), "deadline_s": budget},
                       total_timeout=budget + 30, idle_timeout=budget + 20,
                       memory_bytes=lim.worker_memory_bytes, on_message=on_message, cancel=cancel).result
    if not isinstance(res, dict) or res.get("version") != VERSION:
        raise E.WorkerCrashed("The staff finder returned something unexpected.", detail=repr(res)[:300])
    record = {"format": "lodovico-layout", "page": pg.id, "image_sha256": pg.image_sha256,
              "created": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "layout": res}
    f = analysis_file(project, pg)
    f.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_bytes(f, json.dumps(record, ensure_ascii=False).encode(), "save the page analysis")
    suggested = []
    if replace:
        # the page may have been changed or removed while the helper ran
        cur = project.data.page(page_id)
        if cur is None or cur.image_sha256 != pg.image_sha256:
            raise E.UsageError("The page changed while it was being analysed. Run the detection again.")
        suggested = ops.replace_suggestions(project, page_id, res.get("regions", []), origin=VERSION)
    return {"page": pg.id, "label": pg.label, "staves": len(res.get("staves", [])),
            "systems": len(res.get("systems", [])), "suggested": len(suggested),
            "staff_space": res.get("staff_space"), "skew_deg": res.get("skew_deg"),
            "warnings": res.get("warnings", []), "orientation": res.get("orientation", {}),
            "seconds": round(time.monotonic() - t0, 2)}


def clear_analysis(project_path: Path) -> None:
    shutil.rmtree(project_path / ANALYSIS_DIR, ignore_errors=True)
