"""Opening clefs of one voice stay in step with each other.

Changing the clef on one staff updates the clef at the start of the other
staves of that voice. A clef marked as a deliberate change is left alone,
and a clef that is not the first one on its staff is a change already: it
is not copied onto the other staves.
"""
from __future__ import annotations

from .model import Region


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
        if first.cls == edited.cls and first.pos == edited.pos:
            continue
        out.append(first.id)
    return out


def link_opening_clefs(project, region_id: str) -> list[Region]:
    """Copy the edited clef's class and line onto the other opening clefs.

    Returns the regions that changed. Does nothing when the clef is marked
    as a deliberate change, or when it is not the first clef on its staff.
    """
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

    wanted = opening_targets(list(project.data.regions), staff_of, region_id)
    if not wanted:
        return []
    edited = next(r for r in project.data.regions if r.id == region_id)
    changed: list[Region] = []
    with project.transaction() as d:
        for i, r in enumerate(d.regions):
            if r.id not in wanted:
                continue
            y = r.y
            lines = pages.get(r.page_id) or []
            si = _staff_of(lines, (r.x, r.y, r.w, r.h)) if lines else None
            if si is not None and isinstance(edited.pos, int):
                L = lines[si]
                cx = r.x + r.w / 2.0
                ys = L["at"](cx)
                new_cy = ys[4] - edited.pos * L["space"] / 2.0
                y = int(round(new_cy - r.h / 2.0))
                pg = d.page(r.page_id)
                if pg is not None:
                    y = max(0, min(y, pg.height - r.h))
            new = r.model_copy(update={"cls": edited.cls, "pos": edited.pos, "y": y})
            d.regions[i] = new
            changed.append(new)
    return changed
