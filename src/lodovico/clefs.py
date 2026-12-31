"""Opening clefs of one voice stay in step with each other.

Changing the clef on one staff updates the clef at the start of the other
staves of that voice. A clef marked as a deliberate change is left alone,
and a clef that is not the first one on its staff is a change already: it
is not copied onto the other staves.

After a page is read, a clef the reader found on a later staff takes the
voice's established opening clef. A clef the person entered that differs,
and is not marked deliberate, is flagged rather than overwritten.
"""
from __future__ import annotations

from .model import Region, found_by_reader

# How far each clef box reaches above and below the line it names, in staff
# spaces. These match the correction screens, so a box with no stored line
# can still be put back on that line.
_G_ABOVE, _G_BELOW, _G_SIZE = 3.804, 0.688, 4.2
CLEF_EXTENTS = {
    "G": (_G_SIZE * _G_ABOVE / (_G_ABOVE + _G_BELOW), _G_SIZE * _G_BELOW / (_G_ABOVE + _G_BELOW)),
    "C": (1.6, 1.6),
    "F": (1.4, 1.8),
}


def voice_of(regions: list, page_id: str, cx: float, cy: float) -> tuple:
    """Which voice a point belongs to.

    A voice region that contains the point wins (matched by its label, so the
    same part on the next page stays together). With no voice regions in the
    project, the whole project is one part. Otherwise an unmarked point stays
    on its own page.
    """
    voices = [r for r in regions if getattr(r, "kind", None) == "voice"]
    for r in voices:
        if r.page_id == page_id and r.x <= cx <= r.x + r.w and r.y <= cy <= r.y + r.h:
            return ("voice", (r.label or r.id))
    if not voices:
        return ("project", "one")
    return ("page", page_id)


def opening_targets(regions: list, staff_of, edited_id: str) -> list:
    """Region ids of the opening clefs that should copy ``edited_id``.

    ``staff_of(region)`` returns a staff key (anything hashable) or None when
    the clef is not on a staff. The edited clef is included only as the source;
    it is not in the returned list.
    """
    by_id = {r.id: r for r in regions}
    edited = by_id.get(edited_id)
    if edited is None or not str(getattr(edited, "cls", "")).startswith("clef."):
        return []
    if getattr(edited, "clef_change", False):
        return []
    key = staff_of(edited)
    if key is None:
        return []
    cx = edited.x + edited.w / 2.0
    cy = edited.y + edited.h / 2.0
    voice = voice_of(regions, edited.page_id, cx, cy)
    clefs = [r for r in regions if str(getattr(r, "cls", "")).startswith("clef.") and staff_of(r) is not None]
    on_staff: dict = {}
    for r in clefs:
        sk = staff_of(r)
        on_staff.setdefault(sk, []).append(r)
    mine = on_staff.get(key) or []
    if not mine or min(mine, key=lambda r: (r.x, r.id)).id != edited.id:
        return []  # a clef later in the staff is a change of its own
    out = []
    for sk, group in on_staff.items():
        if sk == key:
            continue
        first = min(group, key=lambda r: (r.x, r.id))
        if getattr(first, "clef_change", False):
            continue
        pcx, pcy = first.x + first.w / 2.0, first.y + first.h / 2.0
        if voice_of(regions, first.page_id, pcx, pcy) != voice:
            continue
        # A missing line still needs copying: two empty lines are not "already the same".
        if first.cls == edited.cls and first.pos == edited.pos and first.pos is not None:
            continue
        out.append(first.id)
    return out


def clef_shape(cls: str) -> str:
    """C, F or G from a clef class name."""
    text = str(cls or "")
    if text.startswith("clef.") and len(text) >= 6:
        return text[5].upper()
    return ""


def clef_line_y(region, space: float) -> float:
    """Image height of the line this clef names.

    A stored line wins. Otherwise the line is measured from the box, using
    how far that clef reaches above and below its line. The middle of a G
    clef box is not the curl.
    """
    if isinstance(getattr(region, "pos", None), int):
        return None  # the caller places a stored line from the staff itself
    shape = clef_shape(getattr(region, "cls", ""))
    above, below = CLEF_EXTENTS.get(shape, (1.6, 1.6))
    span = above + below
    if span <= 0 or not (space > 0):
        return region.y + region.h / 2.0
    return region.y + region.h * (above / span)


def _staff_helpers(project):
    """Staff lines of every page, and a staff key for one clef."""
    from .detect import read_layout
    from .reading import _staff_lines, _staff_of

    pages = {}
    for pg in project.data.pages:
        rec = read_layout(project, pg.id)
        staves = ((rec or {}).get("layout") or {}).get("staves") or []
        pages[pg.id] = _staff_lines(staves)

    def staff_of(region) -> tuple | None:
        lines = pages.get(region.page_id) or []
        if lines:
            si = _staff_of(lines, (region.x, region.y, region.w, region.h))
            if si is not None:
                return (region.page_id, si)
        return _band(region)

    def _band(region) -> tuple:
        # No staff lines saved: clefs whose middles are close in height share a staff.
        cy = region.y + region.h / 2.0
        return (region.page_id, int(round(cy / max(region.h, 40))))

    return pages, staff_of, _staff_of


def measure_clef_pos(region, pages, staff_of_line) -> int | None:
    """The line a clef stands on: the stored line, or the line under its box."""
    if isinstance(getattr(region, "pos", None), int):
        return int(region.pos)
    lines = pages.get(region.page_id) or []
    si = staff_of_line(lines, (region.x, region.y, region.w, region.h)) if lines else None
    if si is None:
        return None
    L = lines[si]
    cx = region.x + region.w / 2.0
    ys = L["at"](cx)
    y = clef_line_y(region, L["space"])
    raw = (ys[4] - y) / (L["space"] / 2.0)
    pos = int(round(raw))
    if pos % 2:
        pos += 1 if raw > pos else -1
    return pos


def _place_clef(region, pages, staff_of_line, cls: str, pos: int | None, page_height: int | None):
    """Copy a clef class and line, and slide the box so the line stays put."""
    y = region.y
    lines = pages.get(region.page_id) or []
    si = staff_of_line(lines, (region.x, region.y, region.w, region.h)) if lines else None
    if si is not None and isinstance(pos, int):
        L = lines[si]
        cx = region.x + region.w / 2.0
        ys = L["at"](cx)
        new_cy = ys[4] - pos * L["space"] / 2.0
        shape = clef_shape(cls)
        above, below = CLEF_EXTENTS.get(shape, (1.6, 1.6))
        span = above + below
        y = int(round(new_cy - region.h * (above / span if span else 0.5)))
        if page_height is not None:
            y = max(0, min(y, page_height - region.h))
    return region.model_copy(update={"cls": cls, "pos": pos, "y": y})


def link_opening_clefs(project, region_id: str) -> list[Region]:
    """Copy the edited clef's class and line onto the other opening clefs.

    Returns the regions that changed. Does nothing when the clef is marked
    as a deliberate change, or when it is not the first clef on its staff.
    A move that left the line empty still copies a line measured from the box.
    """
    pages, staff_of, staff_of_line = _staff_helpers(project)
    wanted = opening_targets(list(project.data.regions), staff_of, region_id)
    if not wanted:
        return []
    edited = next(r for r in project.data.regions if r.id == region_id)
    pos = measure_clef_pos(edited, pages, staff_of_line)
    changed: list[Region] = []
    with project.transaction() as d:
        for i, r in enumerate(d.regions):
            if r.id not in wanted:
                continue
            pg = d.page(r.page_id)
            new = _place_clef(r, pages, staff_of_line, edited.cls, pos, pg.height if pg is not None else None)
            d.regions[i] = new
            changed.append(new)
        # Keep the edited clef's own line when a free move left it empty.
        for i, r in enumerate(d.regions):
            if r.id == region_id and r.pos is None and isinstance(pos, int):
                pg = d.page(r.page_id)
                d.regions[i] = _place_clef(r, pages, staff_of_line, r.cls, pos, pg.height if pg is not None else None)
                changed.append(d.regions[i])
                break
    return changed


def _person_entered(region) -> bool:
    """True when the person added or corrected this clef, rather than the reader alone."""
    if not found_by_reader(getattr(region, "origin", "") or ""):
        return True
    return bool(getattr(region, "edited", "") or "")


def _opening_clefs_of_voice(project, pages, staff_of) -> dict:
    """Opening clefs grouped by voice, in reading order of page then staff."""
    page_order = {pg.id: i for i, pg in enumerate(project.data.pages)}
    groups: dict = {}
    by_staff: dict = {}
    for r in project.data.regions:
        if r.kind != "symbol" or not str(r.cls or "").startswith("clef."):
            continue
        key = staff_of(r)
        if key is None:
            continue
        by_staff.setdefault(key, []).append(r)
    for key, group in by_staff.items():
        first = min(group, key=lambda r: (r.x, r.id))
        cx, cy = first.x + first.w / 2.0, first.y + first.h / 2.0
        voice = voice_of(list(project.data.regions), first.page_id, cx, cy)
        staff_n = key[1] if isinstance(key, tuple) and len(key) > 1 and isinstance(key[1], int) else 0
        groups.setdefault(voice, []).append((page_order.get(first.page_id, 0), staff_n, first))
    for voice in groups:
        groups[voice].sort(key=lambda row: (row[0], row[1], row[2].x, row[2].id))
    return groups


def inherit_reader_opening_clefs(project, page_id: str | None = None) -> list[Region]:
    """Give later reader-found opening clefs the voice's established opening clef.

    The established clef is the opening clef of the first staff of that voice.
    A deliberate change is left alone. A clef the person entered is not
    overwritten here; a later reading flags it if it differs.
    """
    pages, staff_of, staff_of_line = _staff_helpers(project)
    groups = _opening_clefs_of_voice(project, pages, staff_of)
    planned = []
    for rows in groups.values():
        if len(rows) < 2:
            continue
        established = rows[0][2]
        if getattr(established, "clef_change", False):
            continue
        want_cls = established.cls
        want_pos = measure_clef_pos(established, pages, staff_of_line)
        for _pi, _si, clef in rows[1:]:
            if page_id and clef.page_id != page_id:
                continue
            if getattr(clef, "clef_change", False):
                continue
            if _person_entered(clef):
                continue
            if clef.cls == want_cls and clef.pos == want_pos:
                continue
            planned.append((clef.id, want_cls, want_pos))
    if not planned:
        return []
    changed: list[Region] = []
    with project.transaction() as d:
        by_id = {rid: (cls, pos) for rid, cls, pos in planned}
        for i, r in enumerate(d.regions):
            if r.id not in by_id:
                continue
            cls, pos = by_id[r.id]
            pg = d.page(r.page_id)
            new = _place_clef(r, pages, staff_of_line, cls, pos, pg.height if pg is not None else None)
            d.regions[i] = new
            changed.append(new)
    return changed


def clef_mismatch_flags(project, page_id: str) -> list[dict]:
    """Flags for a person-entered opening clef that differs from its voice and is not deliberate."""
    pages, staff_of, staff_of_line = _staff_helpers(project)
    groups = _opening_clefs_of_voice(project, pages, staff_of)
    flags = []
    for rows in groups.values():
        if len(rows) < 2:
            continue
        established = rows[0][2]
        want_cls = established.cls
        want_pos = measure_clef_pos(established, pages, staff_of_line)
        for _pi, _si, clef in rows[1:]:
            if clef.page_id != page_id:
                continue
            if getattr(clef, "clef_change", False):
                continue
            if not _person_entered(clef):
                continue
            got_pos = measure_clef_pos(clef, pages, staff_of_line)
            if clef.cls == want_cls and got_pos == want_pos:
                continue
            flags.append({
                "staff": (_si + 1) if isinstance(_si, int) else 1,
                "code": "CLEF_UNLINKED",
                "message": "This opening clef differs from the other staves of the same voice, "
                           "and it is not marked as a deliberate clef change.",
                "region": clef.id,
            })
    return flags
