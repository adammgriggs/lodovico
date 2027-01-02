"""Operations on a project, shared by the command line and the local service."""

from __future__ import annotations

import contextlib
import json
import math
import os
import re
import shutil
import time
import uuid
from pathlib import Path

from . import errors as E
from . import mei
from .fsio import atomic_write_bytes, read_limited, safe_join, sha256_file
from .model import (
    BOOL_SYMBOL_ATTR, BOOL_SYMBOL_ATTRS, POS_MAX, POS_MIN, REGION_KINDS, SYMBOL_CLASSES,
    ProjectData, Region, clean_text, edit_time, found_by_reader, has_position,
    has_stem, now_iso, stores_place,
)
from .project import MANIFEST, MEI_FILE, Project

# ----------------------------------------------------------------- regions

def _int(name: str, v) -> int:
    if isinstance(v, bool):
        raise E.BadRegion(f"The {name} must be a whole number of pixels.")
    if isinstance(v, str):
        v = v.strip()
        try:
            v = float(v)
        except ValueError:
            raise E.BadRegion(f"The {name} '{v[:20]}' is not a number.") from None
    if not isinstance(v, (int, float)) or not math.isfinite(v):
        raise E.BadRegion(f"The {name} must be a number.")
    if abs(v) > 10_000_000:
        raise E.BadRegion(f"The {name} is far too large.")
    return int(round(v))


def parse_box(text: str) -> tuple[int, int, int, int]:
    """Parse "x,y,w,h" (pixels)."""
    if not isinstance(text, str) or len(text) > 200:
        raise E.BadRegion("A box must be written as x,y,width,height, e.g. 100,200,1500,400.")
    parts = [p for p in text.replace(";", ",").replace(" ", ",").split(",") if p != ""]
    if len(parts) != 4:
        raise E.BadRegion("A box needs four numbers: x,y,width,height (e.g. 100,200,1500,400).")
    x, y, w, h = (_int(n, v) for n, v in zip(("x position", "y position", "width", "height"), parts))
    return x, y, w, h


def parse_rotation(v) -> float:
    if isinstance(v, str):
        try:
            v = float(v.strip().rstrip("°"))
        except ValueError:
            raise E.BadRegion(f"The rotation '{v[:20]}' is not a number of degrees.") from None
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise E.BadRegion("The rotation must be a number of degrees, such as 0, 90, 180 or 270.")
    if abs(v) > 3600:
        raise E.BadRegion("The rotation must be between -360 and 360 degrees.")
    r = round(float(v) % 360.0, 4)
    return 0.0 if r == 360.0 else r


def _check_kind(kind: str) -> str:
    k = (kind or "music").strip().lower()
    if k not in REGION_KINDS:
        raise E.BadRegion(f"'{kind[:20]}' is not a region kind.", "Use one of: " + ", ".join(REGION_KINDS) + ".")
    return k


def _fit(data: ProjectData, page_id: str, x: int, y: int, w: int, h: int, clip: bool):
    pg = data.page(page_id)
    if pg is None:
        raise E.BadRegion(f"There is no page '{page_id[:40]}' in this project.",
                          "List the pages with 'lodovico pages'.")
    if clip:
        x0, y0 = max(0, x), max(0, y)
        x1, y1 = min(pg.width, x + w), min(pg.height, y + h)
        if x1 - x0 < 1 or y1 - y0 < 1:
            raise E.BadRegion(f"The box lies completely outside page {pg.id} "
                              f"({pg.width} x {pg.height} pixels).")
        return pg, x0, y0, x1 - x0, y1 - y0
    if w < 1 or h < 1:
        raise E.BadRegion("A region must be at least 1 pixel wide and high.")
    if x < 0 or y < 0 or x + w > pg.width or y + h > pg.height:
        raise E.BadRegion(f"The box {x},{y},{w},{h} goes beyond page {pg.id}, which is "
                          f"{pg.width} x {pg.height} pixels.",
                          "Make it smaller, or use --clip to trim it to the page.")
    return pg, x, y, w, h


def _check_cls(kind: str, cls) -> str:
    c = clean_text(cls or "", 40)
    if kind != "symbol":
        return ""
    if c and c not in SYMBOL_CLASSES:
        raise E.BadRegion(f"'{c[:40]}' is not a known symbol class.",
                          "See 'lodovico vocabulary' for the list of classes.")
    return c or "other"


def _check_status(status) -> str:
    st = (status or "confirmed")
    if st not in ("confirmed", "suggested"):
        raise E.BadRegion("A region is either 'confirmed' or 'suggested'.")
    return st


def _check_conf(conf):
    if conf is None:
        return None
    try:
        c = float(conf)
    except (TypeError, ValueError):
        raise E.BadRegion("The confidence must be a number from 0 to 1.") from None
    if not math.isfinite(c) or not 0 <= c <= 1:
        raise E.BadRegion("The confidence must be a number from 0 to 1.")
    return c


def add_region(project: Project, page_id: str, box: tuple[int, int, int, int], rotate=0.0,
               label: str = "", kind: str = "music", clip: bool = False, region_id: str | None = None,
               *, cls: str = "", status: str = "confirmed", confidence=None, origin: str = "",
               pos=None, heeded=None, edited: str | None = None, was: str = "", intent: str = "",
               clef_change: bool = False, key_signature=None, stem_up=None, ligature=None) -> Region:
    """Add a region. A symbol the person adds (confirmed) is stamped with the time ``edited``
    unless one is given (putting a deleted symbol back exactly, for undo)."""
    x, y, w, h = (_int(n, v) for n, v in zip(("x position", "y position", "width", "height"), box))
    rot = parse_rotation(rotate)
    k = _check_kind(kind)
    c = _check_cls(k, cls)
    st = _check_status(status)
    conf = _check_conf(confidence)
    org = origin if isinstance(origin, str) and re.fullmatch(r"[a-z0-9._-]{0,40}", origin or "") else ""
    lab = clean_text(label, project.limits.max_label_chars)
    p_ = _check_pos(k, c, pos)
    hd = _check_heeded(k, c, heeded)
    ks = _check_key_signature(k, c, key_signature)
    su = _check_stem_up(k, c, stem_up)
    lg = _check_ligature(k, c, ligature)
    wa = _check_was(k, was)
    it = _check_intent(k, intent)
    if edited is None:
        ed = edit_time() if k == "symbol" and st == "confirmed" else ""
    else:
        ed = _check_edited(edited)
    with project.transaction() as d:
        pg, x, y, w, h = _fit(d, page_id, x, y, w, h, clip)
        if sum(1 for r in d.regions if r.page_id == pg.id) >= project.limits.max_regions_per_page:
            raise E.BadRegion(f"Page {pg.id} already has the maximum number of regions.")
        if region_id is not None:
            import re as _re
            if not isinstance(region_id, str) or not _re.fullmatch(r"r-\d{4,9}", region_id):
                raise E.BadRegion("That region id is not valid.")
            if any(x.id == region_id for x in (*d.sources, *d.pages, *d.regions, *d.openings)):
                raise E.BadRegion(f"The region id {region_id} is already in use.")
            d.counters.region = max(d.counters.region, int(region_id.split("-")[1]))
        reg = Region(id=region_id or d.next_id("region"), page_id=pg.id, x=x, y=y, w=w, h=h, rotate=rot, label=lab,
                     kind=k, cls=c, status=st, confidence=conf, origin=org, pos=p_, heeded=hd, edited=ed, was=wa,
                     intent=it, clef_change=bool(clef_change) and c.startswith("clef."),
                     key_signature=ks, stem_up=su, ligature=lg)
        if st == "suggested" or (region_id is not None and found_by_reader(org)):
            # putting a suggestion or a found symbol back (undo of a rejection or a deletion):
            # it is no longer rejected
            back = {id(j) for j in _rejected(d, pg.id, k, (x, y, w, h))}
            d.rejections = [j for j in d.rejections if id(j) not in back]
        d.regions.append(reg)
    return reg


UNSET = object()


def update_region(project: Project, region_id: str, *, box=None, rotate=None, label=None, kind=None,
                  clip: bool = False, cls=None, status=None, pos=UNSET, heeded=UNSET, step=None,
                  measure=None, restore: dict | None = None, intent=UNSET, clef_change=UNSET,
                  key_signature=UNSET, stem_up=UNSET, ligature=UNSET) -> Region:
    """Change a region. For a symbol, a change by the person is a correction: it is stamped
    with the time (``edited``), a suggestion becomes the person's own (confirmed, so finding
    symbols again never replaces it), and the reader's first class is kept in ``was``.

    pos: a staff position, or None to go back to the measured one. step: +n / -n staff
    positions from the current one (``measure(region)`` gives the measured position when the
    person has not set one). restore: {"status", "edited", "was", "intent"} put back exactly (undo).

    intent: "reading" (Lodovico misread the page; the staff reader may learn it) or
    "emendation" (the source is wrong; it is never used to train). A change to what
    the symbol is, with no intent given, is a reading correction.
    """
    if step is not None:
        if isinstance(step, bool) or not isinstance(step, int) or not -8 <= step <= 8 or step == 0:
            raise E.BadRegion("A pitch step must be a whole number from -8 to 8 (not 0).")
        if pos is not UNSET:
            raise E.BadRegion("Give either a staff position or a step, not both.")
    if restore is not None:
        if not isinstance(restore, dict) or set(restore) - {"status", "edited", "was", "intent"}:
            raise E.BadRegion("Only the status, edit time, original class and intent can be restored.")
    if step is not None:
        cur = next((r for r in project.data.regions if r.id == region_id), None)
        if cur is None:
            raise E.BadRegion(f"There is no region '{str(region_id)[:40]}' in this project.")
        the_cls = cls if cls is not None else cur.cls
        if cur.kind != "symbol" or not has_position(the_cls or ""):
            raise E.BadRegion("Only notes, custodes and accidentals can be moved up or down a step.")
        base = cur.pos
        if base is None:
            base = measure(cur) if measure is not None else None
            if base is None:
                raise E.BadRegion("This symbol is not on a staff that was found, so its pitch cannot be stepped.",
                                  "Find the staves on this page first, or move the symbol onto a staff.")
        pos = int(base) + step
        if not POS_MIN <= pos <= POS_MAX:
            raise E.BadRegion("That is too far above or below the staff.")
    with project.transaction() as d:
        idx = next((i for i, r in enumerate(d.regions) if r.id == region_id), None)
        if idx is None:
            raise E.BadRegion(f"There is no region '{str(region_id)[:40]}' in this project.")
        r = d.regions[idx]
        x, y, w, h = r.x, r.y, r.w, r.h
        if box is not None:
            x, y, w, h = (_int(n, v) for n, v in zip(("x position", "y position", "width", "height"), box))
        _, x, y, w, h = _fit(d, r.page_id, x, y, w, h, clip)
        new = r.model_copy(update={
            "x": x, "y": y, "w": w, "h": h,
            "rotate": parse_rotation(rotate) if rotate is not None else r.rotate,
            "label": clean_text(label, project.limits.max_label_chars) if label is not None else r.label,
            "kind": _check_kind(kind) if kind is not None else r.kind})
        if cls is None:
            # a kind change carries the class along sensibly: no class outside 'symbol',
            # and 'other' (to be chosen) when a region becomes a symbol
            cls = r.cls if new.kind == "symbol" else ""
            if new.kind == "symbol" and not cls:
                cls = "other"
        new_cls = _check_cls(new.kind, cls)
        upd = {"cls": new_cls, "status": _check_status(status) if status is not None else r.status}
        explicit_intent = intent is not UNSET
        if explicit_intent and new.kind != "symbol":
            _check_intent(new.kind, intent)
        if new.kind != "symbol":
            upd.update(pos=None, heeded=None, key_signature=None, stem_up=None, ligature=None, was="", edited="", intent="",
                       clef_change=False)
        else:
            new_pos = r.pos if pos is UNSET else pos
            given_flags = {"heeded": heeded, "key_signature": key_signature, "stem_up": stem_up}
            # a class change drops a position the new class cannot store (a ligature has none)
            if not stores_place(new_cls) and pos is UNSET:
                new_pos = None
            upd["pos"] = _check_pos(new.kind, new_cls, new_pos)
            for spec in BOOL_SYMBOL_ATTRS:
                field = spec["field"]
                given = given_flags[field]
                new_val = getattr(r, field) if given is UNSET else given
                # A class that cannot keep this mark drops it, unless the caller set it now.
                if not spec["allowed"](new_cls) and given is UNSET:
                    new_val = None
                upd[field] = _check_bool_attr(new.kind, new_cls, new_val, spec)
            if clef_change is UNSET:
                upd["clef_change"] = bool(r.clef_change) and new_cls.startswith("clef.")
            else:
                upd["clef_change"] = bool(clef_change) and new_cls.startswith("clef.")
            new_lig = r.ligature if ligature is UNSET else ligature
            if not str(new_cls or "").startswith("note.") and ligature is UNSET:
                new_lig = None
            upd["ligature"] = _check_ligature(new.kind, new_cls, new_lig)
            if explicit_intent:
                upd["intent"] = _check_intent(new.kind, intent)
        cand = new.model_copy(update=upd)
        if restore is not None:
            back = {
                "status": _check_status(restore.get("status", cand.status)),
                "edited": _check_edited(restore.get("edited", cand.edited)),
                "was": _check_was(cand.kind, restore.get("was", cand.was))}
            # A restore that does not name an intent puts the symbol back to having
            # none (the state from before this field existed, and the reader's own state).
            back["intent"] = _check_intent(cand.kind, restore.get("intent") or "" if "intent" in restore else "")
            cand = cand.model_copy(update=back)
        elif cand.kind == "symbol" and (_corrected(r, cand) or (explicit_intent and cand.intent != r.intent)):
            extra = {"edited": edit_time() if _corrected(r, cand) or not r.edited else r.edited}
            if r.status == "suggested" and status is None:
                extra["status"] = "confirmed"
            if cand.cls != r.cls and not r.was and found_by_reader(r.origin) and r.kind == "symbol":
                extra["was"] = r.cls
            if cand.was == cand.cls:
                extra["was"] = ""
            if not explicit_intent and not r.intent and _corrected(r, cand):
                extra["intent"] = "reading"
            cand = cand.model_copy(update=extra)
        # accepted suggestions keep their confidence and origin as a record of where they came from
        try:
            d.regions[idx] = Region.model_validate(cand.model_dump())
        except ValueError as e:
            raise E.BadRegion("That change does not fit this region.", str(e)[:300]) from None
        out = d.regions[idx]
        staff_box_changed = (
            out.kind in ("staff", "music") and box is not None
            and (out.x, out.y, out.w, out.h) != (r.x, r.y, r.w, r.h)
        )
        old_staff_box = (r.x, r.y, r.w, r.h)
    if staff_box_changed:
        _sync_staff_layout(project, out, old_staff_box, measure)
        out = next((x for x in project.data.regions if x.id == region_id), out)
    return out


def _corrected(old: Region, new: Region) -> bool:
    """Did the person change what the symbol *is* (not only accept it or rename it)?"""
    return any(getattr(old, k) != getattr(new, k)
               for k in ("cls", "pos", *(spec["field"] for spec in BOOL_SYMBOL_ATTRS), "x", "y", "w", "h", "kind"))


def _check_pos(kind: str, cls: str, pos):
    if pos is None:
        return None
    if isinstance(pos, bool) or not isinstance(pos, int):
        raise E.BadRegion("A staff position must be a whole number (0 = bottom line, 8 = top line).")
    if kind != "symbol" or not stores_place(cls):
        raise E.BadRegion("This symbol cannot record a staff position.")
    if not POS_MIN <= pos <= POS_MAX:
        raise E.BadRegion(f"A staff position must be from {POS_MIN} to {POS_MAX}.")
    return pos


def _check_intent(kind: str, intent) -> str:
    if intent in (None, ""):
        return ""
    if not isinstance(intent, str) or intent not in ("reading", "emendation"):
        raise E.BadRegion("Say whether Lodovico misread this ('reading') or the source is wrong ('emendation').")
    if kind != "symbol":
        raise E.BadRegion("Only a symbol can be marked as a misreading or a source error.")
    return intent


def _check_bool_attr(kind: str, cls: str, value, spec):
    """Accept true, false, or unset for one optional symbol mark."""
    if value is None:
        return None
    if not isinstance(value, bool):
        raise E.BadRegion(spec["type_error"])
    if kind != "symbol" or not spec["allowed"](cls):
        raise E.BadRegion(spec["class_error"])
    return value


def _check_heeded(kind: str, cls: str, heeded):
    return _check_bool_attr(kind, cls, heeded, BOOL_SYMBOL_ATTR["heeded"])


def _check_key_signature(kind: str, cls: str, key_signature):
    """The user's choice: True = key signature, False = not, None = follow the reading."""
    return _check_bool_attr(kind, cls, key_signature, BOOL_SYMBOL_ATTR["key_signature"])


def _check_stem_up(kind: str, cls: str, stem_up):
    """The user's stem direction: True = up, False = down, None = follow the print."""
    return _check_bool_attr(kind, cls, stem_up, BOOL_SYMBOL_ATTR["stem_up"])


def _check_ligature(kind: str, cls: str, ligature):
    """A ligature group name, or None when the note stands alone."""
    if ligature in (None, ""):
        return None
    if not isinstance(ligature, str) or not re.fullmatch(r"[A-Za-z0-9._-]{1,40}", ligature):
        raise E.BadRegion("A ligature group name may use letters, digits, dots, dashes and underscores.")
    if kind != "symbol" or not str(cls or "").startswith("note."):
        raise E.BadRegion("Only a note can belong to a ligature group.")
    return ligature


def _check_was(kind: str, was) -> str:
    if not was:
        return ""
    if kind != "symbol" or not isinstance(was, str) or was not in SYMBOL_CLASSES:
        raise E.BadRegion("The original class is not a known symbol class.")
    return was


def _check_edited(edited) -> str:
    if not edited:
        return ""
    if not isinstance(edited, str) or not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", edited):
        raise E.BadRegion("The edit time is not valid.")
    return edited


def set_status(project: Project, region_ids: list[str], status: str) -> int:
    """Accept (status 'confirmed') several suggested regions at once."""
    st = _check_status(status)
    wanted = set(region_ids)
    n = 0
    with project.transaction() as d:
        for i, r in enumerate(d.regions):
            if r.id in wanted and r.status != st:
                d.regions[i] = Region.model_validate({**r.model_dump(), "status": st})
                n += 1
    return n


MAX_REJECTIONS_PER_PAGE = 2000


def _record_rejections(d, removed) -> None:
    """Removing a *suggested* region means 'not this': remember it, so a later detection on the
    same page does not suggest it again. Regions the person drew or accepted are not recorded."""
    from .model import Rejection
    for r in removed:
        # a symbol the reader found and the person deleted (even after accepting or
        # correcting it) is a false detection: finding symbols again must not bring it back
        found = r.kind == "symbol" and found_by_reader(r.origin)
        if r.status != "suggested" and not found:
            continue
        d.rejections.append(Rejection(page_id=r.page_id, kind=r.kind, x=r.x, y=r.y, w=r.w, h=r.h,
                                      origin=r.origin or "", rejected=now_iso()))
    pages = {r.page_id for r in removed}
    for pid in pages:
        mine = [j for j in d.rejections if j.page_id == pid]
        if len(mine) > MAX_REJECTIONS_PER_PAGE:              # keep the newest
            drop = {id(j) for j in mine[:len(mine) - MAX_REJECTIONS_PER_PAGE]}
            d.rejections = [j for j in d.rejections if id(j) not in drop]


REJECT_IOU = 0.5


def _rejected(d, page_id: str, kind: str, box) -> list:
    return [j for j in d.rejections if j.page_id == page_id and j.kind == kind
            and _iou(box, (j.x, j.y, j.w, j.h)) > REJECT_IOU]


def remove_regions(project: Project, region_ids: list[str]) -> int:
    wanted = set(region_ids)
    with project.transaction() as d:
        before = len(d.regions)
        _record_rejections(d, [r for r in d.regions if r.id in wanted])
        d.regions = [r for r in d.regions if r.id not in wanted]
        _drop_targets(d, wanted)
        return before - len(d.regions)


def forget_rejections(project: Project, page_id: str | None = None) -> int:
    """Let detection suggest everything again (on one page, or on all pages)."""
    with project.transaction() as d:
        before = len(d.rejections)
        d.rejections = [j for j in d.rejections if page_id is not None and j.page_id != page_id]
        return before - len(d.rejections)


def _line_points(ln) -> list[tuple[float, float]]:
    pts = []
    if not isinstance(ln, list):
        return pts
    for p in ln:
        if not isinstance(p, (list, tuple)) or len(p) < 2:
            continue
        try:
            x, y = float(p[0]), float(p[1])
        except (TypeError, ValueError):
            continue
        if math.isfinite(x) and math.isfinite(y):
            pts.append((x, y))
    pts.sort(key=lambda t: t[0])
    return pts


def _y_on_line(pts: list[tuple[float, float]], x: float) -> float:
    """Height of a staff line at x. Past either end, follow the nearest slope."""
    if not pts:
        return 0.0
    if len(pts) == 1:
        return pts[0][1]
    if x <= pts[0][0]:
        x0, y0 = pts[0]
        x1, y1 = pts[1]
        slope = 0.0 if x1 == x0 else (y1 - y0) / (x1 - x0)
        return y0 + slope * (x - x0)
    if x >= pts[-1][0]:
        x0, y0 = pts[-2]
        x1, y1 = pts[-1]
        slope = 0.0 if x1 == x0 else (y1 - y0) / (x1 - x0)
        return y1 + slope * (x - x1)
    for i in range(1, len(pts)):
        if x <= pts[i][0]:
            x0, y0 = pts[i - 1]
            x1, y1 = pts[i]
            if x1 == x0:
                return y1
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return pts[-1][1]


def _reshape_line(ln, x0: float, x1: float, dy: float) -> list[list[float]]:
    """Move a staff line with its box: shift it by dy, then trim or extend to x0..x1."""
    pts = [(x, y + dy) for x, y in _line_points(ln)]
    if not pts:
        return [[x0, dy], [x1, dy]]
    kept = [(x, y) for x, y in pts if x0 < x < x1]
    left_y = _y_on_line(pts, x0)
    right_y = _y_on_line(pts, x1)
    out = [[x0, left_y], *[[x, y] for x, y in kept], [x1, right_y]]
    # Drop a duplicate if an old point already sat on the new end.
    cleaned: list[list[float]] = []
    for p in out:
        if cleaned and abs(cleaned[-1][0] - p[0]) < 1e-6:
            cleaned[-1] = p
        else:
            cleaned.append(p)
    return cleaned


def _staff_index_for_box(staves, box) -> int | None:
    """The saved staff whose lines sit inside this staff box, or the nearest one."""
    x, y, w, h = box
    cx, cy = x + w / 2.0, y + h / 2.0
    best, best_d = None, None
    for i, st in enumerate(staves or []):
        lines = st.get("lines") if isinstance(st, dict) else None
        if not isinstance(lines, list) or len(lines) < 5:
            continue
        mid = _line_points(lines[2])
        if not mid:
            continue
        my = _y_on_line(mid, cx)
        d = abs(cy - my)
        try:
            sx0 = float(st.get("x0"))
            sx1 = float(st.get("x1"))
        except (TypeError, ValueError):
            sx0, sx1 = mid[0][0], mid[-1][0]
        overlap = min(x + w, sx1) - max(x, sx0)
        if overlap < -20 and d > h:
            continue
        if best_d is None or d < best_d:
            best, best_d = i, d
    return best


def _staff_space(st) -> float:
    try:
        space = float(st.get("spacing"))
        if space > 1:
            return space
    except (TypeError, ValueError, AttributeError):
        pass
    lines = st.get("lines") if isinstance(st, dict) else None
    if isinstance(lines, list) and len(lines) >= 5:
        top = _line_points(lines[0])
        bot = _line_points(lines[4])
        if top and bot:
            space = (bot[0][1] - top[0][1]) / 4.0
            if space > 1:
                return space
    return 12.0


def _staff_mid_y(st) -> float | None:
    lines = st.get("lines") if isinstance(st, dict) else None
    if not isinstance(lines, list) or len(lines) < 5:
        return None
    mid = _line_points(lines[2])
    if not mid:
        return None
    try:
        sx0 = float(st.get("x0"))
        sx1 = float(st.get("x1"))
    except (TypeError, ValueError):
        sx0, sx1 = mid[0][0], mid[-1][0]
    return _y_on_line(mid, (sx0 + sx1) / 2.0)


def _staff_x_range(st) -> tuple[float, float] | None:
    lines = st.get("lines") if isinstance(st, dict) else None
    if not isinstance(lines, list) or len(lines) < 5:
        return None
    mid = _line_points(lines[2])
    if not mid:
        return None
    try:
        return float(st.get("x0")), float(st.get("x1"))
    except (TypeError, ValueError):
        return mid[0][0], mid[-1][0]


def _staves_for_music_box(staves, box) -> list[int]:
    """Layout staves whose midline sits in the old music box and whose x-range overlaps it."""
    x, y, w, h = box
    hits = []
    for i, st in enumerate(staves or []):
        if not isinstance(st, dict):
            continue
        mid_y = _staff_mid_y(st)
        ends = _staff_x_range(st)
        if mid_y is None or ends is None:
            continue
        if not (y <= mid_y <= y + h):
            continue
        sx0, sx1 = ends
        if min(x + w, sx1) - max(x, sx0) <= 0:
            continue
        hits.append(i)
    return hits


def _sync_staff_layout(project: Project, staff: Region, old_box, measure) -> None:
    """When a staff or music box is resized or moved, keep the saved staff lines with it.

    Find staves stores the staff area as a music region, padded by half a
    staff space. Notes placed in a newly uncovered stretch need those lines,
    otherwise the reader cannot give them a staff position or a pitch.
    """
    from .detect import read_layout, write_layout
    rec = read_layout(project, staff.page_id)
    if rec is None:
        return
    layout = rec.get("layout")
    if not isinstance(layout, dict):
        return
    staves = layout.get("staves")
    if not isinstance(staves, list) or not staves:
        return
    if staff.kind == "music":
        indexes = _staves_for_music_box(staves, old_box)
    else:
        idx = _staff_index_for_box(staves, old_box)
        indexes = [idx] if idx is not None else []
    if not indexes:
        return
    old_x, old_y, old_w, old_h = old_box
    # Shift the lines only when the whole box moved. A sideways resize keeps
    # the printed staff height.
    whole_move = staff.w == old_w and staff.h == old_h and (staff.x != old_x or staff.y != old_y)
    dy = float(staff.y - old_y) if whole_move else 0.0
    synced = []
    for idx in indexes:
        st = dict(staves[idx])
        space = _staff_space(st)
        pad = 0.5 * space if staff.kind == "music" else 0.0
        x0 = float(staff.x) + pad
        x1 = float(staff.x + staff.w) - pad
        if x1 < x0 + 1:
            x0, x1 = float(staff.x), float(staff.x + staff.w)
        lines = st.get("lines") or []
        st["lines"] = [_reshape_line(ln, x0, x1, dy) for ln in lines]
        st["x0"] = x0
        st["x1"] = x1
        staves[idx] = st
        synced.append((x0, x1, space))
    layout["staves"] = staves
    rec["layout"] = layout
    write_layout(project, staff.page_id, rec)
    if measure is None or not synced:
        return
    # Re-measure every symbol that now sits on a synced staff, so a note in
    # the extended stretch gets a staff position.
    updates = []
    for r in project.data.regions:
        if r.page_id != staff.page_id or r.kind != "symbol" or not stores_place(r.cls or ""):
            continue
        cx, cy = r.x + r.w / 2.0, r.y + r.h / 2.0
        on_staff = False
        for x0, x1, space in synced:
            if x0 - 3 * space <= cx <= x1 + 3 * space:
                on_staff = True
                break
        if not on_staff:
            continue
        try:
            pos = measure(r)
        except Exception:
            pos = None
        # Keep a position the person set by hand. Fill in a missing one, which
        # is the usual case for a note that sat outside the old staff ends.
        if isinstance(pos, int) and r.pos is None:
            updates.append((r.id, pos))
    if not updates:
        return
    with project.transaction() as d:
        by_id = {rid: pos for rid, pos in updates}
        for i, r in enumerate(d.regions):
            if r.id in by_id:
                d.regions[i] = r.model_copy(update={"pos": by_id[r.id]})


def clear_page_symbols(project: Project, page_id: str) -> dict:
    """Remove every notation symbol on one page so Find symbols can read it again.

    Staves and other regions stay. Rejections and checked-staff marks for the
    page are cleared too: a checked staff would otherwise keep the reader from
    writing a fresh reading. Lyric syllables stay, but they are unlinked from
    notes that are gone.
    """
    with project.transaction() as d:
        if d.page(page_id) is None:
            raise E.UsageError(f"There is no page '{str(page_id)[:40]}' in this project.")
        gone = {r.id for r in d.regions if r.page_id == page_id and r.kind == "symbol"}
        n_symbols = len(gone)
        d.regions = [r for r in d.regions if r.id not in gone]
        _drop_targets(d, gone)
        for i, syl in enumerate(d.underlay):
            if syl.note_id and syl.note_id in gone:
                d.underlay[i] = syl.model_copy(update={"note_id": ""})
        n_rejections = sum(1 for j in d.rejections if j.page_id == page_id)
        d.rejections = [j for j in d.rejections if j.page_id != page_id]
        d.staff_checks = [c for c in d.staff_checks if c.page_id != page_id]
        return {"symbols": n_symbols, "rejections": n_rejections}


def clear_page(project: Project, page_id: str) -> dict:
    """Wipe everything the reading keeps on one page.

    Symbols, staff boxes, text and underlay regions, lyric syllables,
    rejections, checked-staff marks, and the saved staff lines all go.
    The page picture itself stays. The returned snapshot is enough to
    put the page back exactly as it was.
    """
    from .detect import read_layout, remove_analysis
    from .model import Rejection, StaffCheck, UnderlaySyllable
    pg = project.data.page(page_id)
    if pg is None:
        raise E.UsageError(f"There is no page '{str(page_id)[:40]}' in this project.")
    layout = read_layout(project, page_id)
    snapshot = {
        "regions": [r.model_dump() for r in project.data.regions if r.page_id == page_id],
        "underlay": [s.model_dump() for s in project.data.underlay if s.page_id == page_id],
        "rejections": [j.model_dump() for j in project.data.rejections if j.page_id == page_id],
        "staff_checks": [c.model_dump() for c in project.data.staff_checks if c.page_id == page_id],
        "layout": layout,
    }
    with project.transaction() as d:
        gone = {r.id for r in d.regions if r.page_id == page_id}
        d.regions = [r for r in d.regions if r.page_id != page_id]
        _drop_targets(d, gone)
        d.underlay = [s for s in d.underlay if s.page_id != page_id]
        d.rejections = [j for j in d.rejections if j.page_id != page_id]
        d.staff_checks = [c for c in d.staff_checks if c.page_id != page_id]
    remove_analysis(project.path, page_id)
    return {
        "scope": "all",
        "symbols": sum(1 for r in snapshot["regions"] if r.get("kind") == "symbol"),
        "regions": len(snapshot["regions"]),
        "underlay": len(snapshot["underlay"]),
        "rejections": len(snapshot["rejections"]),
        "staff_checks": len(snapshot["staff_checks"]),
        "snapshot": snapshot,
    }


def restore_page(project: Project, page_id: str, snapshot: dict) -> dict:
    """Put back a page that Clear page wiped, from the snapshot that wipe returned."""
    from .detect import write_layout
    from .model import Rejection, StaffCheck, UnderlaySyllable
    if project.data.page(page_id) is None:
        raise E.UsageError(f"There is no page '{str(page_id)[:40]}' in this project.")
    if not isinstance(snapshot, dict):
        raise E.UsageError("The saved page snapshot is not readable.")
    with project.transaction() as d:
        if any(r.page_id == page_id for r in d.regions):
            raise E.UsageError("This page already has regions, so the earlier clear cannot be put back.")
        for raw in snapshot.get("regions") or []:
            d.regions.append(Region.model_validate(raw))
        for raw in snapshot.get("underlay") or []:
            d.underlay.append(UnderlaySyllable.model_validate(raw))
        for raw in snapshot.get("rejections") or []:
            d.rejections.append(Rejection.model_validate(raw))
        for raw in snapshot.get("staff_checks") or []:
            d.staff_checks.append(StaffCheck.model_validate(raw))
    layout = snapshot.get("layout")
    if isinstance(layout, dict):
        write_layout(project, page_id, layout)
    return {"restored": page_id}


def _iou(a, b) -> float:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    iw = max(0, min(ax + aw, bx + bw) - max(ax, bx))
    ih = max(0, min(ay + ah, by + bh) - max(ay, by))
    inter = iw * ih
    union = aw * ah + bw * bh - inter
    return inter / union if union > 0 else 0.0


def _in_zones(box, zones) -> bool:
    """True when a box's centre lies on one of the protected staff zones."""
    if not zones:
        return False
    try:
        x, y, w, h = (float(v) for v in box)
    except (TypeError, ValueError):
        return False
    cx, cy = x + w / 2.0, y + h / 2.0
    for z in zones:
        s = float(z.get("space") or 0)
        if s <= 1:
            continue
        if z["x0"] - 3 * s <= cx <= z["x1"] + 3 * s and abs(cy - float(z["ym"])) <= 8 * s:
            return True
    return False


def _suggestion_stem_up(project: Project, page_id: str, cls: str, box: tuple[int, int, int, int],
                        pos: int | None) -> bool | None:
    """Read a stemmed note's stem from the page ink when the reader did not store one.

    The same rule as the screens: more ink above the head than below means the
    stem goes up. A box that cannot be read leaves the stem unset.
    """
    if not has_stem(cls):
        return None
    from .voice import printed_stem_up
    x, y, w, h = box
    head_y = y + h / 2.0
    guessed = printed_stem_up([x, y, w, h], head_y)
    try:
        from PIL import Image
        import numpy as np
        from .fsio import require_page_image
        pg = project.data.page(page_id)
        if pg is None:
            return guessed
        src = require_page_image(project, pg)
        with Image.open(src) as im:
            gray = np.asarray(im.convert("L"))
    except Exception:  # noqa: BLE001 - a missing picture leaves the box rule
        return guessed
    if gray.ndim != 2:
        return guessed
    space = max(8.0, float(min(w, h) or 20))
    cx, cy = x + w / 2.0, head_y
    reach = int(round(3.2 * space))
    half_w = max(1, int(round(0.25 * space)))
    above = below = 0.0
    H, W = gray.shape
    for dy in range(1, reach + 1):
        for dx in range(-half_w, half_w + 1):
            xa, ya = int(round(cx + dx)), int(round(cy - dy))
            xb, yb = int(round(cx + dx)), int(round(cy + dy))
            if 0 <= xa < W and 0 <= ya < H and gray[ya, xa] < 128:
                above += 1
            if 0 <= xb < W and 0 <= yb < H and gray[yb, xb] < 128:
                below += 1
    if above > below * 1.4 and above > space:
        return True
    if below > above * 1.4 and below > space:
        return False
    return guessed


def replace_suggestions(project: Project, page_id: str, suggestions: list[dict], origin: str,
                        protect: list[dict] | None = None) -> list[Region]:
    """Swap a page's earlier suggestions from ``origin`` for new ones, in one save.

    Confirmed regions (drawn or accepted by the user) are never touched. ``protect``
    is a list of staff zones (x0, x1, ym, space): suggestions on those staves are
    left as they are, and new ones are not added there.
    """
    out: list[Region] = []
    zones = list(protect or [])
    with project.transaction() as d:
        pg = d.page(page_id)
        if pg is None:
            raise E.UsageError(f"There is no page '{str(page_id)[:40]}' in this project.")
        gone = {r.id for r in d.regions
                if r.page_id == page_id and r.status == "suggested" and r.origin == origin
                and not _in_zones((r.x, r.y, r.w, r.h), zones)}
        d.regions = [r for r in d.regions if r.id not in gone]
        _drop_targets(d, gone)
        room = project.limits.max_regions_per_page - sum(1 for r in d.regions if r.page_id == page_id)
        kept = [r for r in d.regions if r.page_id == page_id]
        for sgg in suggestions:
            if len(out) >= room:
                break
            try:
                x, y, w, h = (int(round(v)) for v in sgg["box"])
                _, x, y, w, h = _fit(d, page_id, x, y, w, h, True)
                if _in_zones((x, y, w, h), zones):
                    continue
                # already there (the person accepted or drew it earlier): don't suggest it again
                if any(r.kind == sgg.get("kind") and _iou((x, y, w, h), (r.x, r.y, r.w, r.h)) > 0.6 for r in kept):
                    continue
                # rejected earlier: stays rejected
                if _rejected(d, page_id, sgg.get("kind", "music"), (x, y, w, h)):
                    continue
                kind = _check_kind(sgg.get("kind", "music"))
                cls = _check_cls(kind, sgg.get("cls")) if kind == "symbol" else ""
                pos = None
                if kind == "symbol" and sgg.get("pos") is not None:
                    try:
                        pos = _check_pos(kind, cls, int(sgg.get("pos")))
                    except (E.LodovicoError, TypeError, ValueError):
                        pos = None
                stem_up = sgg.get("stem_up") if isinstance(sgg.get("stem_up"), bool) else None
                if stem_up is None and kind == "symbol":
                    stem_up = _suggestion_stem_up(project, page_id, cls, (x, y, w, h), pos)
                reg = Region(id=d.next_id("region"), page_id=page_id, x=x, y=y, w=w, h=h,
                             rotate=parse_rotation(sgg.get("rotate", 0)), label=clean_text(sgg.get("label", ""), 200),
                             kind=kind, cls=cls,
                             status="suggested", confidence=_check_conf(sgg.get("confidence")), origin=origin,
                             pos=pos, stem_up=stem_up)
            except (E.LodovicoError, KeyError, TypeError, ValueError):
                continue
            d.regions.append(reg)
            out.append(reg)
    return out


def set_piece(project: Project, fields: dict) -> dict:
    """Save the piece's title and the other details. Unknown keys are refused."""
    from .model import PieceInfo
    allowed = {"title", "composer", "parts", "part", "imprint", "year", "place", "library", "shelfmark", "notes", "language"}
    bad = set(fields) - allowed
    if bad:
        raise E.UsageError(f"Unknown piece field(s): {', '.join(sorted(map(str, bad)))[:200]}.")
    with project.transaction() as d:
        if "title" in fields:
            d.title = clean_text(str(fields.get("title") or ""), 300)
        current = d.piece.model_dump()
        for key in allowed - {"title"}:
            if key not in fields:
                continue
            current[key] = fields[key]
        try:
            d.piece = PieceInfo.model_validate(current)
        except Exception as e:  # noqa: BLE001 - pydantic's message is turned into a plain one
            raise E.UsageError("Those piece details are not valid.", str(e)[:300]) from None
        return {"title": d.title, **d.piece.model_dump(mode="json")}


def set_rights(project: Project, source_ids: list[str] | None, rights: dict) -> int:
    from pydantic import ValidationError

    from .model import Rights
    try:
        r = Rights.model_validate(rights)
    except ValidationError as e:
        problems = "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()[:5])
        raise E.UsageError("Those licence details are not valid.", problems) from None
    n = 0
    with project.transaction() as d:
        for i, s in enumerate(d.sources):
            if source_ids is None or s.id in source_ids:
                d.sources[i] = s.model_copy(update={"rights": r})
                n += 1
        if source_ids is not None and n < len(set(source_ids)):
            raise E.UsageError("Some of those sources are not in this project.")
    return n


def remove_region(project: Project, region_id: str) -> None:
    with project.transaction() as d:
        before = len(d.regions)
        _record_rejections(d, [r for r in d.regions if r.id == region_id])
        d.regions = [r for r in d.regions if r.id != region_id]
        if len(d.regions) == before:
            raise E.BadRegion(f"There is no region '{str(region_id)[:40]}' in this project.")
        _drop_targets(d, {region_id})


def _drop_targets(d, gone: set[str]) -> None:
    """Regions were removed: take them out of corrections that pointed at them (the correction stays)."""
    for i, c in enumerate(d.corrections):
        if gone & set(c.targets):
            d.corrections[i] = c.model_copy(update={"targets": [t for t in c.targets if t not in gone]})


# ------------------------------------------------------------- corrections

def add_correction(project: Project, page_id: str, *, type: str = "other", targets: list[str] | None = None,
                   sic: str = "", corr: str = "", interval: int | None = None, resp: str = "", note: str = "",
                   status: str = "proposed", origin: str = "manual"):
    """Record an editorial correction. The recognised (diplomatic) content is not changed."""
    from pydantic import ValidationError

    from .model import Correction
    with project.transaction() as d:
        if d.page(page_id) is None:
            raise E.UsageError(f"There is no page '{str(page_id)[:40]}' in this project.")
        on_page = {r.id for r in d.regions if r.page_id == page_id}
        for t in targets or []:
            if t not in on_page:
                raise E.BadRegion(f"Region '{str(t)[:40]}' is not on page {page_id}.")
        try:
            c = Correction(id=d.next_id("correction"), page_id=page_id, targets=list(targets or []), type=type,
                           sic=sic, corr=corr, interval=interval, resp=resp, note=note, status=status,
                           origin=origin, created=time.strftime("%Y-%m-%dT%H:%M:%S%z"))
        except ValidationError as e:
            problems = "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()[:5])
            raise E.UsageError("That correction is not valid.", problems) from None
        d.corrections.append(c)
    return c


def update_correction(project: Project, correction_id: str, **changes):
    from pydantic import ValidationError

    from .model import Correction
    allowed = {"type", "targets", "sic", "corr", "interval", "resp", "note", "status"}
    bad = set(changes) - allowed
    if bad:
        raise E.UsageError(f"A correction has no field '{sorted(bad)[0]}'.")
    with project.transaction() as d:
        idx = next((i for i, c in enumerate(d.corrections) if c.id == correction_id), None)
        if idx is None:
            raise E.UsageError(f"There is no correction '{str(correction_id)[:40]}' in this project.")
        cur = d.corrections[idx]
        upd = {k: v for k, v in changes.items() if v is not None}
        if "targets" in upd:
            on_page = {r.id for r in d.regions if r.page_id == cur.page_id}
            for t in upd["targets"]:
                if t not in on_page:
                    raise E.BadRegion(f"Region '{str(t)[:40]}' is not on page {cur.page_id}.")
        try:
            d.corrections[idx] = Correction.model_validate({**cur.model_dump(), **upd})
        except ValidationError as e:
            problems = "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()[:5])
            raise E.UsageError("That correction is not valid.", problems) from None
        out = d.corrections[idx]
    return out


def remove_correction(project: Project, correction_id: str) -> None:
    with project.transaction() as d:
        before = len(d.corrections)
        d.corrections = [c for c in d.corrections if c.id != correction_id]
        if len(d.corrections) == before:
            raise E.UsageError(f"There is no correction '{str(correction_id)[:40]}' in this project.")


# ------------------------------------------------------------------- pages

def remove_page(project: Project, page_id: str) -> int:
    removed_image = None
    with project.transaction() as d:
        pg = d.page(page_id)
        if pg is None:
            raise E.UsageError(f"There is no page '{str(page_id)[:40]}' in this project.")
        n_regions = sum(1 for r in d.regions if r.page_id == page_id)
        d.pages = [p for p in d.pages if p.id != page_id]
        d.regions = [r for r in d.regions if r.page_id != page_id]
        d.corrections = [c for c in d.corrections if c.page_id != page_id]
        d.rejections = [j for j in d.rejections if j.page_id != page_id]
        d.openings = [o for o in d.openings if page_id not in (o.verso, o.recto)]
        from .collation import detach_page
        detach_page(d, page_id)
        if pg.derived:
            removed_image = pg.image
    # Only after the save is committed: delete the working image (it can be re-made from the original).
    if removed_image:
        with contextlib.suppress(OSError, E.LodovicoError):
            safe_join(project.path, removed_image).unlink()
    # Zoom tiles and the small page picture are only a cache; remove them too.
    with contextlib.suppress(OSError):
        for t in (project.path / "tiles").glob(f"{page_id}-*"):
            shutil.rmtree(t, ignore_errors=True)
    from .thumbs import discard
    discard(project, page_id)
    from .detect import remove_analysis
    remove_analysis(project.path, page_id)
    return n_regions


def add_opening(project: Project, verso: str, recto: str):
    from .model import Opening
    with project.transaction() as d:
        for pid in (verso, recto):
            if d.page(pid) is None:
                raise E.UsageError(f"There is no page '{str(pid)[:40]}' in this project.")
        if verso == recto:
            raise E.UsageError("An opening needs two different pages (verso and recto).")
        op = Opening(id=d.next_id("opening"), verso=verso, recto=recto)
        d.openings.append(op)
    return op


def remove_opening(project: Project, opening_id: str) -> None:
    with project.transaction() as d:
        before = len(d.openings)
        d.openings = [o for o in d.openings if o.id != opening_id]
        if len(d.openings) == before:
            raise E.UsageError(f"There is no opening '{str(opening_id)[:40]}' in this project.")


# --------------------------------------------------------------- validate

def validate(project: Project, *, deep: bool = True, repair: bool = False) -> dict:
    """Check the whole project. With ``repair``, fix what can be fixed safely.

    Returns {"errors": [...], "warnings": [...], "repaired": [...], "ok": bool}.
    Nothing is ever deleted: anything removed is moved into recovered/.
    """
    p = project.path
    errors: list[str] = []
    warnings: list[str] = []
    repaired: list[str] = []
    rep = project.report
    if rep.recovered_from:
        errors.append(f"The project file was damaged; recovered from {rep.recovered_from}.")
    for prob in rep.problems:
        (warnings if "rewritten" in prob else errors).append(prob)
    d = project.data
    bad_pages: list[str] = []
    for s in d.sources:
        try:
            f = safe_join(p, s.stored)
            if not f.is_file():
                continue  # already reported
            if f.stat().st_size != s.size:
                errors.append(f"The original file {s.original_name} has changed size; it may be damaged.")
            elif deep and sha256_file(f) != s.sha256:
                errors.append(f"The original file {s.original_name} no longer matches its checksum; "
                              "it has been changed or damaged.")
        except (OSError, E.LodovicoError) as e:
            errors.append(getattr(e, "message", f"Could not check {s.original_name}."))
    for pg in d.pages:
        try:
            f = safe_join(p, pg.image)
            if not f.is_file():
                bad_pages.append(pg.id)
                continue
            if deep and sha256_file(f) != pg.image_sha256:
                errors.append(f"The image for page {pg.id} ({pg.label}) no longer matches its checksum.")
        except (OSError, E.LodovicoError) as e:
            bad_pages.append(pg.id)
            errors.append(getattr(e, "message", f"Could not check page {pg.id}."))
    # MEI against the official schema
    mei_path = p / MEI_FILE
    if mei_path.is_file():
        try:
            errs = mei.schema_errors(read_limited(mei_path, project.limits.max_mei_bytes))
            if errs:
                warnings.append("project.mei does not pass the MEI schema: " + "; ".join(errs[:3]))
                rep.mei_stale = True
        except (OSError, E.LodovicoError) as e:
            warnings.append(getattr(e, "message", "project.mei could not be read."))
            rep.mei_stale = True
    # Leftovers
    referenced = {s.stored for s in d.sources} | {pg.image for pg in d.pages}
    orphans = []
    for sub in ("sources", "derived"):
        with contextlib.suppress(OSError):
            for f in (p / sub).iterdir():
                rel = f"{sub}/{f.name}"
                if rel not in referenced and not f.name.startswith("."):
                    orphans.append(rel)
    if orphans:
        warnings.append(f"{len(orphans)} file(s) in the project folder are not used by any page "
                        "(probably left by an interrupted import).")
    stale = []
    now = time.time()
    with contextlib.suppress(OSError):
        for f in p.rglob(".*.tmp"):
            if now - f.stat().st_mtime > 3600:
                stale.append(f)
    keep_tiles = {f"{pg.id}-{pg.image_sha256[:16]}" for pg in d.pages}
    with contextlib.suppress(OSError):
        for t in (p / "tiles").iterdir():
            if t.name.startswith(".tmp-"):
                if now - t.stat().st_mtime > 3600:
                    stale.append(t)
            elif t.name not in keep_tiles:
                stale.append(t)
    from .detect import stale_analysis
    stale.extend(stale_analysis(p, d.pages))
    staging = p / ".staging"
    with contextlib.suppress(OSError):
        for f in staging.iterdir():
            if now - f.stat().st_mtime > 24 * 3600:
                stale.append(f)

    if repair:
        set_aside = p / "recovered" / f"repair-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"
        need_save = bool(rep.recovered_from or rep.damaged_files or rep.mei_stale)
        if bad_pages:
            gone_regions = [r.model_dump() for r in d.regions if r.page_id in bad_pages]
            gone_pages = [pg.model_dump() for pg in d.pages if pg.id in bad_pages]
            set_aside.mkdir(parents=True, exist_ok=True)
            atomic_write_bytes(set_aside / "removed-pages.json",
                               json.dumps({"pages": gone_pages, "regions": gone_regions},
                                          indent=2, ensure_ascii=False).encode(), "save the repair record")
            d.pages = [pg for pg in d.pages if pg.id not in bad_pages]
            d.regions = [r for r in d.regions if r.page_id not in bad_pages]
            d.corrections = [c for c in d.corrections if c.page_id not in bad_pages]
            d.rejections = [j for j in d.rejections if j.page_id not in bad_pages]
            d.openings = [o for o in d.openings if o.verso not in bad_pages and o.recto not in bad_pages]
            from .collation import detach_page
            for pid in bad_pages:
                detach_page(d, pid)
            repaired.append(f"Removed {len(bad_pages)} page(s) whose images were missing "
                            f"(details kept in {set_aside.relative_to(p)}).")
            need_save = True
        if need_save:
            project.save()
            repaired.append("Saved a repaired manifest.json and rewrote project.mei.")
        if orphans:
            dest = set_aside / "unused-files"
            dest.mkdir(parents=True, exist_ok=True)
            for rel in orphans:
                with contextlib.suppress(OSError):
                    shutil.move(str(p / rel), str(dest / rel.replace("/", "__")))
            repaired.append(f"Moved {len(orphans)} unused file(s) to {dest.relative_to(p)}.")
        for f in stale:
            with contextlib.suppress(OSError):
                shutil.rmtree(f) if f.is_dir() else f.unlink()
        if stale:
            repaired.append(f"Cleared {len(stale)} leftover temporary file(s).")
        # Re-check after repair.
        fresh = Project.open(p, project.limits)
        project.data, project.report = fresh.data, fresh.report
        again = validate(project, deep=False, repair=False)
        again["repaired"] = repaired
        again["warnings"] = [w for w in again["warnings"]]
        return again
    return {"ok": not errors, "errors": errors, "warnings": warnings, "repaired": repaired,
            "orphans": orphans}


# ------------------------------------------------------------ turning pages

def _turn_box(x: int, y: int, w: int, h: int, W: int, H: int, deg: int) -> tuple[int, int, int, int]:
    """A box on a W x H page, after turning the page clockwise by deg."""
    if deg == 180:
        return W - x - w, H - y - h, w, h
    if deg == 90:
        return H - y - h, x, h, w
    if deg == 270:
        return y, W - x - w, h, w
    return x, y, w, h


def turn_page(project: Project, page_id: str, degrees: int, *, cancel=None) -> dict:
    """Turn a page's working image clockwise (90, 180 or 270 degrees), only when the person asks.

    The original file is never changed: a turned working image is written to derived/. Regions,
    rejected suggestions and their reading directions are turned with the page, so nothing drawn is
    lost; the page's staff analysis is made again on the next detection."""
    from .worker import run_isolated
    try:
        deg = int(degrees)
    except (TypeError, ValueError):
        deg = -1
    if deg not in (90, 180, 270):
        raise E.UsageError("A page can be turned by 90, 180 or 270 degrees (clockwise).")
    pg = project.data.page(page_id)
    if pg is None:
        raise E.UsageError(f"There is no page '{str(page_id)[:40]}' in this project.")
    from .fsio import require_page_image
    src = require_page_image(project, pg)
    (project.path / "derived").mkdir(exist_ok=True)
    new_rel = f"derived/{pg.id}-turned-{uuid.uuid4().hex[:8]}.png"
    tmp = project.path / (new_rel + ".tmp")
    lim = project.limits
    try:
        res = run_isolated("lodovico.imaging:turn_image",
                           {"src": str(src), "out": str(tmp), "degrees": deg, "limits": lim.to_dict()},
                           total_timeout=lim.worker_page_timeout_s * 2, idle_timeout=lim.worker_page_timeout_s,
                           memory_bytes=lim.worker_memory_bytes, cancel=cancel).result
        os.replace(tmp, project.path / new_rel)
        new_sha = sha256_file(project.path / new_rel)
        old_image = pg.image
        with project.transaction() as d:
            cur = d.page(page_id)
            if cur is None or cur.image_sha256 != pg.image_sha256:
                raise E.UsageError("The page changed while it was being turned. Try again.")
            W, H = cur.width, cur.height
            idx = next(i for i, p in enumerate(d.pages) if p.id == page_id)
            d.pages[idx] = cur.model_copy(update={
                "image": new_rel, "image_sha256": new_sha, "width": int(res["width"]), "height": int(res["height"]),
                "derived": True, "turned": (cur.turned + deg) % 360,
                "notes": [*cur.notes, f"turned by {deg} degrees in Lodovico"][-10:]})
            for i, r in enumerate(d.regions):
                if r.page_id == page_id:
                    x, y, w, h = _turn_box(r.x, r.y, r.w, r.h, W, H, deg)
                    d.regions[i] = Region.model_validate({**r.model_dump(), "x": x, "y": y, "w": w, "h": h,
                                                          "rotate": parse_rotation((r.rotate + deg) % 360)})
            for i, j in enumerate(d.rejections):
                if j.page_id == page_id:
                    x, y, w, h = _turn_box(j.x, j.y, j.w, j.h, W, H, deg)
                    d.rejections[i] = j.model_copy(update={"x": x, "y": y, "w": w, "h": h})
    except BaseException:
        with contextlib.suppress(OSError):
            tmp.unlink()
        if project.data.page(page_id) is None or project.data.page(page_id).image != new_rel:
            with contextlib.suppress(OSError):
                (project.path / new_rel).unlink()
        raise
    # the old working image, if it was one of ours and nothing else uses it
    if old_image.startswith("derived/") and not any(p.image == old_image for p in project.data.pages):
        with contextlib.suppress(OSError):
            (project.path / old_image).unlink()
    from .thumbs import discard
    discard(project, page_id)
    return {"page": page_id, "turned": deg, "width": int(res["width"]), "height": int(res["height"])}
