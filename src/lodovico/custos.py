"""A custos at the end of a staff names the first pitch of the next staff.

The next staff is the next staff of the same voice. On the last staff of a
page, that is the first staff of the same voice on the next page. Leading
rests are skipped: the custos follows the first pitched note after them.

The custos position is counted under the clef in force at the start of the
next staff. If that staff opens with a deliberate clef change, the new clef
is used, so the custos still names the real pitch.

When the person edits either end, the other end moves with it. When a
printed or reader custos disagrees with the next note and neither was just
edited, the mismatch is flagged and neither sign is changed.
"""
from __future__ import annotations

from .clefs import voice_of
from .model import found_by_reader
from .pitch.read import CLEF_REF, diatonic, name

LETTERS = "cdefgab"


def _staff_pack(project):
    from .detect import read_layout
    from .reading import _staff_lines, _staff_of

    pages = {}
    for pg in project.data.pages:
        rec = read_layout(project, pg.id)
        staves = ((rec or {}).get("layout") or {}).get("staves") or []
        pages[pg.id] = _staff_lines(staves)
    return pages, _staff_of


def _staff_index(pages, staff_of, region) -> tuple | None:
    lines = pages.get(region.page_id) or []
    if not lines:
        return None
    si = staff_of(lines, (region.x, region.y, region.w, region.h))
    if si is None:
        return None
    return (region.page_id, si)


def _voice_key(regions, region) -> tuple:
    return voice_of(regions, region.page_id, region.x + region.w / 2.0, region.y + region.h / 2.0)


def _page_order(project) -> list[str]:
    # Page order in the project is the reading order, including a page that
    # is not in the working set, so a custos can still find the next page.
    return [pg.id for pg in project.data.pages]


def staff_sequence(project) -> list[dict]:
    """Every staff that has symbols, in reading order, with its voice."""
    pages, staff_of = _staff_pack(project)
    regions = list(project.data.regions)
    out = []
    for pid in _page_order(project):
        lines = pages.get(pid) or []
        for si in range(len(lines)):
            symbols = []
            for r in regions:
                if r.page_id != pid or r.kind != "symbol":
                    continue
                if staff_of(lines, (r.x, r.y, r.w, r.h)) != si:
                    continue
                symbols.append(r)
            symbols.sort(key=lambda r: (r.x, r.id))
            voice = None
            if symbols:
                voice = _voice_key(regions, symbols[0])
            elif lines:
                L = lines[si]
                mid_x = (L["x0"] + L["x1"]) / 2.0
                ys = L["at"](mid_x)
                voice = voice_of(regions, pid, mid_x, ys[2])
            out.append({"page": pid, "staff": si, "symbols": symbols, "voice": voice, "lines": lines[si] if lines else None})
    return out


def _opening_clef(symbols) -> dict | None:
    """The first clef on the staff, which is the clef in force at the start."""
    for r in symbols:
        cls = str(r.cls or "")
        if cls.startswith("clef."):
            shape = cls[5].upper() if len(cls) >= 6 else ""
            pos = r.pos if isinstance(r.pos, int) else None
            if shape in ("C", "F", "G") and isinstance(pos, int):
                return {"shape": shape, "pos": pos, "change": bool(r.clef_change)}
            if shape in ("C", "F", "G"):
                return {"shape": shape, "pos": 4 if shape == "C" else 2 if shape == "G" else 6, "change": bool(r.clef_change)}
    return None


def _first_pitched(symbols):
    """The first note after any leading rests, and whether the staff opens with rests."""
    leading_rest = False
    seen_note_or_rest = False
    for r in symbols:
        cls = str(r.cls or "")
        if cls.startswith(("clef.", "accid.", "mensur.", "proport.")) or cls in ("custos", "dot", "barLine", "barLine.double"):
            continue
        if cls.startswith("rest."):
            if not seen_note_or_rest:
                leading_rest = True
            seen_note_or_rest = True
            continue
        if cls.startswith("note."):
            return r, leading_rest
        seen_note_or_rest = True
    return None, leading_rest


def _pos_of(region, reading_pos=None) -> int | None:
    if isinstance(getattr(region, "pos", None), int):
        return int(region.pos)
    if isinstance(reading_pos, int):
        return reading_pos
    return None


def pitch_of(pos: int, clef: dict) -> tuple[str, int] | None:
    key = "clef." + str((clef or {}).get("shape") or "")
    if not clef or key not in CLEF_REF:
        return None
    letter, octave = CLEF_REF[key]
    d = diatonic(letter, octave) + (pos - clef["pos"])
    return name(d)


def pos_of_pitch(letter: str, octave: int, clef: dict) -> int | None:
    key = "clef." + str((clef or {}).get("shape") or "")
    if not clef or key not in CLEF_REF:
        return None
    ref_letter, ref_oct = CLEF_REF["clef." + clef["shape"]]
    return diatonic(letter, octave) - diatonic(ref_letter, ref_oct) + clef["pos"]


def next_staff_of(sequence: list[dict], page: str, staff: int, voice) -> dict | None:
    """The next staff of the same voice, including the first staff of the next page."""
    seen = False
    for row in sequence:
        if not seen:
            if row["page"] == page and row["staff"] == staff:
                seen = True
            continue
        if row["voice"] == voice:
            return row
    return None


def custos_on(symbols):
    found = [r for r in symbols if r.cls == "custos"]
    return found[-1] if found else None


def expected_custos_pos(next_row: dict, incoming_clef: dict | None) -> tuple[int | None, object | None, bool]:
    """Staff position the custos should have, the note it follows, and whether leading rests were skipped."""
    note, leading_rest = _first_pitched(next_row["symbols"])
    if note is None:
        return None, None, leading_rest
    clef = _opening_clef(next_row["symbols"]) or incoming_clef
    npos = _pos_of(note)
    if npos is None or clef is None:
        return None, note, leading_rest
    pitch = pitch_of(npos, clef)
    if pitch is None:
        return None, note, leading_rest
    return pos_of_pitch(pitch[0], pitch[1], clef), note, leading_rest


def _move_box_to_pos(region, lines, pos: int, page_height: int | None):
    y = region.y
    if lines is not None and isinstance(pos, int):
        cx = region.x + region.w / 2.0
        ys = lines["at"](cx)
        new_cy = ys[4] - pos * lines["space"] / 2.0
        y = int(round(new_cy - region.h / 2.0))
        if page_height is not None:
            y = max(0, min(y, page_height - region.h))
    return region.model_copy(update={"pos": pos, "y": y})


def lock_from_edit(project, region_id: str) -> list:
    """Move the custos or the next note so the two still name the same pitch.

    Called after the person edits a custos or a note. Returns the regions
    that changed. Does nothing when there is no next pitched note.
    """
    edited = next((r for r in project.data.regions if r.id == region_id), None)
    if edited is None or edited.kind != "symbol":
        return []
    cls = str(edited.cls or "")
    if cls != "custos" and not cls.startswith("note."):
        return []
    pages, staff_of = _staff_pack(project)
    here = _staff_index(pages, staff_of, edited)
    if here is None:
        return []
    sequence = staff_sequence(project)
    row = next((s for s in sequence if s["page"] == here[0] and s["staff"] == here[1]), None)
    if row is None:
        return []
    changed = []
    if cls == "custos":
        nxt = next_staff_of(sequence, row["page"], row["staff"], row["voice"])
        if nxt is None:
            return []
        note, _lead = _first_pitched(nxt["symbols"])
        if note is None:
            return []
        clef = _opening_clef(nxt["symbols"]) or _opening_clef(row["symbols"])
        cpos = _pos_of(edited)
        if cpos is None or clef is None:
            return []
        pitch = pitch_of(cpos, clef)
        if pitch is None:
            return []
        want = pos_of_pitch(pitch[0], pitch[1], clef)
        if want is None or note.pos == want:
            return []
        with project.transaction() as d:
            for i, r in enumerate(d.regions):
                if r.id != note.id:
                    continue
                pg = d.page(r.page_id)
                new = _move_box_to_pos(r, nxt["lines"], want, pg.height if pg is not None else None)
                d.regions[i] = new
                changed.append(new)
        return changed

    # A note was edited. If it is the first pitched note of its staff, move the previous custos.
    note, _lead = _first_pitched(row["symbols"])
    if note is None or note.id != edited.id:
        return []
    prev = None
    for s in sequence:
        if s["page"] == row["page"] and s["staff"] == row["staff"]:
            break
        if s["voice"] == row["voice"]:
            prev = s
    if prev is None:
        return []
    custos = custos_on(prev["symbols"])
    if custos is None:
        return []
    want, _n, _l = expected_custos_pos(row, _opening_clef(prev["symbols"]))
    if want is None or custos.pos == want:
        return []
    with project.transaction() as d:
        for i, r in enumerate(d.regions):
            if r.id != custos.id:
                continue
            pg = d.page(r.page_id)
            new = _move_box_to_pos(r, prev["lines"], want, pg.height if pg is not None else None)
            d.regions[i] = new
            changed.append(new)
    return changed


def custos_flags(project, page_id: str) -> list[dict]:
    """Flags for a missing custos, or a custos that does not match the next note."""
    sequence = staff_sequence(project)
    flags = []
    voices_with_custos = set()
    for row in sequence:
        if custos_on(row["symbols"]) is not None:
            voices_with_custos.add(row["voice"])
    incoming = {}
    for row in sequence:
        voice = row["voice"]
        clef_here = _opening_clef(row["symbols"]) or incoming.get(voice)
        if clef_here:
            incoming[voice] = clef_here
        nxt = next_staff_of(sequence, row["page"], row["staff"], voice)
        if nxt is None:
            continue
        custos = custos_on(row["symbols"])
        want, note, leading_rest = expected_custos_pos(nxt, incoming.get(voice))
        staff_no = row["staff"] + 1
        if custos is None:
            if leading_rest and note is None:
                continue
            if leading_rest:
                # The next staff opens with rests: a missing custos is allowed.
                continue
            if voice in voices_with_custos and row["page"] == page_id:
                last = row["symbols"][-1] if row["symbols"] else None
                flags.append({
                    "staff": staff_no,
                    "code": "CUSTOS_MISSING",
                    "message": "This staff has no custos, but other staves of the same voice have one.",
                    "region": last.id if last is not None else None,
                })
            continue
        if custos.page_id != page_id and row["page"] != page_id:
            continue
        if want is None or note is None:
            continue
        got = _pos_of(custos)
        if got == want:
            continue
        # A printed or reader custos that disagrees is flagged. A custos or
        # note the person has just corrected is locked instead, so a leftover
        # disagreement here is shown rather than silently rewritten.
        if custos.page_id == page_id or row["page"] == page_id:
            flags.append({
                "staff": staff_no,
                "code": "CUSTOS_MISMATCH",
                "message": "This custos does not name the first pitch of the next staff.",
                "region": custos.id,
            })
    return flags
