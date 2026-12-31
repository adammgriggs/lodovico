"""Find symbols on project pages: the detector runs in a helper process, results become
suggested regions of kind "symbol" (dashed in the screens, accept or reject).

The page needs its staves first (``lodovico detect``): the detector reads the saved
analysis and looks only along the staves found there. Suggestions from the symbol model
have their own origin, so finding symbols again never removes the staff finder's
suggestions, and the staff finder never removes symbol suggestions.

The whole-staff reader is the default. The symbol-box reader can be chosen instead.
Both read weights from the project's active profile when that profile has its own
copy; the shipped ``base-mensural`` profile uses the packaged files. Checked or corrected
staves are left alone.
"""
from __future__ import annotations

import json
import time
from typing import Callable

from .. import errors as E
from ..fsio import atomic_write_bytes

ORIGIN = "symbols-1"


def _protect_zones(staves, indexes: set[int]) -> list[dict]:
    from .strips import staff_geometry
    import numpy as np
    zones = []
    for i in indexes:
        if i < 0 or i >= len(staves):
            continue
        try:
            x0, x1, space, _mx, my = staff_geometry(staves[i])
        except (KeyError, IndexError, TypeError, ValueError):
            continue
        if space > 1 and np.isfinite(space):
            zones.append({"x0": float(x0), "x1": float(x1), "ym": float(np.median(my)), "space": float(space)})
    return zones


def detect_symbols(project, page_id: str, *, replace: bool = True, threshold: float = 0.3, cancel=None,
                   on_message: Callable | None = None, deadline_s: float | None = None,
                   recogniser: str | None = None) -> dict:
    from .. import ops
    from ..detect import analysis_file, read_layout
    from ..fsio import sha256_file
    from ..worker import run_isolated
    from ..collation import require_working_page
    pg = require_working_page(project, page_id)
    if not 0.05 <= float(threshold) <= 0.95:
        raise E.UsageError("The threshold must be between 0.05 and 0.95.")
    from .profiles import canonical_recogniser
    which = canonical_recogniser(recogniser or getattr(project.data, "recogniser", None) or "staff-ctc")
    if which not in ("detector", "staff-ctc"):
        raise E.UsageError("The reader must be 'detector' (symbol boxes) or 'staff-ctc' (the whole staff).")
    rec = read_layout(project, page_id)
    if rec is None:
        raise E.UsageError(f"Page {pg.label[:60]} has no staves found yet.",
                           "Find the staves first ('lodovico detect', or Find staves in the screens).")
    staves = rec["layout"].get("staves") or []
    src = project.file(pg.image)
    try:
        same = sha256_file(src) == pg.image_sha256
    except OSError:
        same = False
    if not same:
        raise E.DamagedFile(f"The image of page {pg.label[:60]} is missing, damaged or was changed outside Lodovico.",
                            "Run 'lodovico validate --repair' (or Check and repair in the screens).")
    lim = project.limits
    budget = float(deadline_s if deadline_s is not None else min(120.0, lim.worker_page_timeout_s))
    t0 = time.monotonic()
    from ..collation import holding_of_page
    from .learn import protected_indexes
    from .profiles import detector_weights, resolve_profile_id
    holding = holding_of_page(project.data, page_id)
    profile_id = resolve_profile_id(project, holding)
    skip = sorted(protected_indexes(project, page_id, staves))
    note = ""
    if which == "staff-ctc":
        from .learn import resolved_model
        from .ctc import MODEL_DIR, BASE_NAME
        adapted, note = resolved_model(project, holding)
        payload = {"src": str(src), "staves": staves, "limits": lim.to_dict(), "threshold": float(threshold),
                   "deadline_s": budget, "skip": skip,
                   "fallback": str(MODEL_DIR / BASE_NAME)}
        if adapted is not None:
            payload["model"] = str(adapted)
        entry = "lodovico.symbols.ctc:recognise_file"
    else:
        payload = {"src": str(src), "staves": staves, "limits": lim.to_dict(), "threshold": float(threshold),
                   "deadline_s": budget}
        weights = detector_weights(profile_id)
        if weights is not None:
            payload["model"] = str(weights)
        entry = "lodovico.symbols.detector:detect_symbols_file"
    res = run_isolated(entry, payload,
                       total_timeout=budget + 30, idle_timeout=min(budget + 20, 60.0),
                       memory_bytes=lim.worker_memory_bytes, on_message=on_message, cancel=cancel).result
    if not isinstance(res, dict) or not isinstance(res.get("symbols"), list):
        raise E.WorkerCrashed("The symbol finder returned something unexpected.", detail=repr(res)[:300])
    if which == "staff-ctc" and note and not res.get("note"):
        res["note"] = note
    # keep the result with the page analysis (a cache, tied to the image checksum)
    cur = read_layout(project, page_id)
    if cur is not None:
        cur["symbols"] = {"model": res.get("model"), "model_sha256": res.get("model_sha256"),
                          "threshold": float(threshold), "created": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                          "found": res["symbols"]}
        atomic_write_bytes(analysis_file(project, pg), json.dumps(cur, ensure_ascii=False).encode(),
                           "save the page analysis")
    suggested = []
    if replace:
        now = project.data.page(page_id)
        if now is None or now.image_sha256 != pg.image_sha256:
            raise E.UsageError("The page changed while symbols were being found. Run it again.")
        if which == "staff-ctc":
            origin = "staff-ctc-adapted" if "adapted" in str(res.get("model") or "") else "staff-ctc-2"
        else:
            origin = ORIGIN
        sugg = [{"kind": "symbol", "cls": s["cls"], "box": s["box"], "confidence": s["score"]}
                for s in res["symbols"]]
        zones = _protect_zones(staves, set(skip))
        suggested = ops.replace_suggestions(project, page_id, sugg, origin=origin, protect=zones)
        from ..clefs import inherit_reader_opening_clefs
        inherit_reader_opening_clefs(project, page_id)
    out = {"page": pg.id, "label": pg.label, "found": len(res["symbols"]), "suggested": len(suggested),
           "staves": len(staves), "model": res.get("model"), "recogniser": which,
           "seconds": round(time.monotonic() - t0, 2)}
    if res.get("note"):
        out["note"] = str(res["note"])[:300]
    return out
