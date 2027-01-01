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
    from .fsio import require_page_image
    src = require_page_image(project, pg)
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


def _staff_dict(st) -> dict:
    if hasattr(st, "lines"):
        return {
            "lines": [[list(p) for p in ln] for ln in st.lines],
            "x0": float(st.x0), "x1": float(st.x1),
            "spacing": float(st.spacing), "thickness": float(getattr(st, "thickness", 1.0)),
            "confidence": float(getattr(st, "confidence", 1.0)),
            "filled_lines": int(getattr(st, "filled_lines", 0)),
        }
    return dict(st)


def _offset_staff(st: dict, dx: float, dy: float) -> dict:
    out = dict(st)
    out["x0"] = float(st["x0"]) + dx
    out["x1"] = float(st["x1"]) + dx
    out["lines"] = [[(float(x) + dx, float(y) + dy) for x, y in ln] for ln in st.get("lines") or []]
    return out


def _staff_inside(st, box) -> bool:
    x, y, w, h = box
    try:
        x0 = float(st["x0"] if isinstance(st, dict) else st.x0)
        x1 = float(st["x1"] if isinstance(st, dict) else st.x1)
        lines = st["lines"] if isinstance(st, dict) else st.lines
        ys = [p[1] for ln in lines for p in ln]
        mid = (min(ys) + max(ys)) / 2.0
    except (KeyError, TypeError, ValueError, IndexError):
        return False
    if not (y <= mid <= y + h):
        return False
    return min(x + w, x1) - max(x, x0) > 0


def _page_gray(project, page):
    from PIL import Image
    from .fsio import require_page_image
    import numpy as np
    src = require_page_image(project, page)
    with Image.open(src) as im:
        return np.asarray(im.convert("L"))


def trace_staves_in_box(project, page_id: str, box) -> list[dict]:
    """Find staff lines inside one music or staff box and return them in page pixels."""
    from . import layout
    pg = project.data.page(page_id)
    if pg is None:
        raise E.UsageError(f"There is no page '{str(page_id)[:40]}' in this project.")
    x, y, w, h = (int(v) for v in box)
    gray = _page_gray(project, pg)
    H, W = gray.shape
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(W, x + w), min(H, y + h)
    if x1 - x0 < 8 or y1 - y0 < 8:
        return []
    crop = gray[y0:y1, x0:x1]
    try:
        found = layout.analyse(crop, deadline_s=30.0)
    except Exception:  # noqa: BLE001 - a box with no staff is left without lines
        return []
    return [_offset_staff(_staff_dict(st), x0, y0) for st in found.staves]


def _empty_layout(page) -> dict:
    return {
        "version": VERSION, "width": page.width, "height": page.height,
        "staves": [], "systems": [], "warnings": [], "regions": [],
    }


def save_traced_staves(project, page_id: str, staves: list[dict]) -> None:
    """Add newly traced staves to the page analysis, keeping any already saved."""
    pg = project.data.page(page_id)
    if pg is None:
        return
    rec = read_layout(project, page_id)
    if rec is None:
        rec = {"format": "lodovico-layout", "page": pg.id, "image_sha256": pg.image_sha256,
               "created": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "layout": _empty_layout(pg)}
    layout = rec.get("layout") if isinstance(rec.get("layout"), dict) else _empty_layout(pg)
    have = list(layout.get("staves") or [])
    for st in staves:
        if any(_staff_inside(old, (st["x0"], min(p[1] for ln in st["lines"] for p in ln),
                                  max(1.0, st["x1"] - st["x0"]),
                                  max(1.0, max(p[1] for ln in st["lines"] for p in ln)
                                      - min(p[1] for ln in st["lines"] for p in ln))))
               for old in have):
            continue
        have.append(st)
    layout["staves"] = have
    rec["layout"] = layout
    write_layout(project, page_id, rec)


def ensure_staves_in_region(project, region) -> None:
    """When a music or staff box is added and the page has no lines inside it, trace them."""
    if region.kind not in ("music", "staff"):
        return
    rec = read_layout(project, region.page_id)
    staves = ((rec or {}).get("layout") or {}).get("staves") or []
    box = (region.x, region.y, region.w, region.h)
    if any(_staff_inside(st, box) for st in staves):
        return
    found = trace_staves_in_box(project, region.page_id, box)
    if found:
        save_traced_staves(project, region.page_id, found)


def ensure_staves_for_music(project, page_id: str) -> list:
    """If the page has no saved staves but has music boxes, trace lines inside those boxes."""
    rec = read_layout(project, page_id)
    staves = ((rec or {}).get("layout") or {}).get("staves") or []
    if staves:
        return list(staves)
    boxes = [r for r in project.data.regions
             if r.page_id == page_id and r.kind in ("music", "staff")]
    found = []
    for r in boxes:
        found.extend(trace_staves_in_box(project, page_id, (r.x, r.y, r.w, r.h)))
    if found:
        save_traced_staves(project, page_id, found)
        rec = read_layout(project, page_id)
        return list(((rec or {}).get("layout") or {}).get("staves") or [])
    return []
