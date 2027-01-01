"""What Lodovico reads on a page *now*: the symbol regions (the reader's suggestions and the
person's corrections) put on the staves found, with the pitch of every note.

This is the bridge between the correction screens and the reader: a staff position the
person set (``Region.pos``), an accidental they marked heeded/unheeded (``Region.heeded``),
or an accidental they marked as a key signature or not (``Region.key_signature``)
wins over what the reader measured, and a symbol they deleted is simply not there. Nothing
here changes the project.
"""
from __future__ import annotations

import threading
from collections import OrderedDict

import numpy as np

from . import errors as E
from .model import pitch_position


def reader_symbol(r, *, lyrics: bool = False, figured_bass: bool = False, stem_up: bool = False) -> dict:
    """One saved symbol as the staff reader expects it.

    The screens include suggestions. An export leaves suggestions out and may
    also pass lyrics, figured bass, and (for LilyPond) stem direction.
    """
    auth = pitch_position(r.cls, r.pos)
    out = {"cls": r.cls, "box": [r.x, r.y, r.w, r.h], "id": r.id}
    if auth is not None:
        out["user_pos"] = auth
    if r.heeded is not None:
        out["user_heeded"] = r.heeded
    if r.key_signature is not None:
        out["user_key_signature"] = r.key_signature
    if r.intent in ("reading", "emendation"):
        out["intent"] = r.intent
    if lyrics and r.lyrics:
        out["lyrics"] = r.lyrics
    if figured_bass and r.figured_bass:
        out["figured_bass"] = r.figured_bass
    if r.ligature:
        out["ligature"] = r.ligature
    if r.pos is not None:
        out["pos"] = r.pos
    if stem_up and r.stem_up is not None:
        out["stem_up"] = r.stem_up
    return out

_CACHE: "OrderedDict[str, np.ndarray]" = OrderedDict()
_LOCK = threading.Lock()
_KEEP = 2


def _gray(project, page):
    """The page image as 8-bit gray (cached by checksum), or None when it cannot be read."""
    from .fsio import sha256_file
    key = page.image_sha256
    with _LOCK:
        if key in _CACHE:
            _CACHE.move_to_end(key)
            return _CACHE[key]
    try:
        f = project.file(page.image)
        if sha256_file(f) != page.image_sha256:
            return None
        from PIL import Image
        lim = project.limits
        if page.width * page.height > lim.max_pixels:
            return None
        with Image.open(f) as im:
            g = np.asarray(im.convert("L"))
    except (OSError, ValueError, E.LodovicoError, MemoryError, Image.DecompressionBombError):
        return None
    with _LOCK:
        _CACHE[key] = g
        while len(_CACHE) > _KEEP:
            _CACHE.popitem(last=False)
    return g


def _staff_lines(staves):
    from .symbols.strips import _line, staff_geometry
    out = []
    for st in staves:
        try:
            lines = [_line(st, i) for i in range(5)]
            x0, x1, space, _, _ = staff_geometry(st)
        except (KeyError, IndexError, TypeError, ValueError):
            continue
        if not (space > 1 and np.isfinite(space)):
            continue

        def at(x, lines=lines):
            return [float(np.interp(x, xs, ys)) for xs, ys in lines]
        out.append({"at": at, "x0": x0, "x1": x1, "space": space})
    return out


def _staff_of(lines, box) -> int | None:
    """The staff a symbol belongs to: the nearest middle line within reach (ledger notes too)."""
    x, y, w, h = box
    cx, cy = x + w / 2, y + h / 2
    best, bd = None, None
    for i, L in enumerate(lines):
        s = L["space"]
        if not L["x0"] - 3 * s <= cx <= L["x1"] + 3 * s:
            continue
        ys = L["at"](cx)
        d = abs(cy - ys[2])
        if d <= 2 * s + 4 * s and (bd is None or d < bd):
            best, bd = i, d
    return best


def page_reading(project, page_id: str) -> dict:
    """{"page", "staves": n, "symbols": {region id: {...}}, "flags": [...]} for one page.

    Each symbol: staff (1-based, None = on no staff found), pos (staff position, 0 = bottom
    line), how ("user" when the person set it), y (image y of the head); for notes
    pname/oct/pitch, accid, accid_ges, heeded; for accidentals pname/oct of the staff
    step they sit on (the letter the clef in force gives that step, the same way a note
    gets its letter), role ("signature"/"source"), user_heeded (the person's setting,
    None = default), user_key_signature (the person's key-signature choice, None =
    follow the reading) and heeded (in effect now).
    A staff-start flat that is not a signature has role "unlikely".
    Naming the letter of an accidental does not change how that accidental is read."""
    from .detect import read_layout
    from .pitch import read_staff_pitches
    pg = project.data.page(page_id)
    if pg is None:
        raise E.UsageError(f"There is no page '{str(page_id)[:40]}' in this project.")
    regs = [r for r in project.data.regions if r.page_id == page_id and r.kind == "symbol"]
    rec = read_layout(project, page_id)
    staves = ((rec or {}).get("layout") or {}).get("staves") or []
    lines = _staff_lines(staves)
    out: dict[str, dict] = {r.id: {"staff": None} for r in regs}
    flags: list[dict] = []
    if not lines or not regs:
        return {"page": page_id, "staves": len(lines), "symbols": out, "flags": flags}
    gray = _gray(project, pg)
    per: list[list] = [[] for _ in lines]
    for r in regs:
        si = _staff_of(lines, (r.x, r.y, r.w, r.h))
        if si is not None:
            per[si].append(r)
    clef = sig = active = suspended = None
    for si, (L, rs) in enumerate(zip(lines, per)):
        if not rs:
            continue
        syms = [reader_symbol(r) for r in rs]
        try:
            p = read_staff_pitches(syms, L["at"], L["space"], gray, clef=clef, signature=sig,
                                   active=active, suspended=suspended)
        except (E.LodovicoError, ValueError, IndexError, TypeError, FloatingPointError) as e:
            flags.append({"staff": si + 1, "code": "READ_FAILED", "message": f"This staff could not be read ({e})."[:300]})
            continue
        # Keep the clef that entered this staff. After the read, p["clef"] is the
        # clef at the end, which would mis-letter an accidental before a change.
        incoming_clef = dict(clef) if isinstance(clef, dict) else None
        clef, sig = p["clef"], p["signature"]
        active, suspended = p.get("active"), p.get("suspended")
        # The clef in force starts as the one carried from the staff before, then
        # changes when this staff shows a new clef. Accidentals use that clef.
        clef_now = incoming_clef
        for it in p["items"]:
            rid = syms[it["symbol"]]["id"]
            o = out[rid]
            o.update(staff=si + 1, pos=it.get("pos"), how=it.get("how"), y=it.get("y"),
                     unsure=bool(it.get("unsure")))
            if isinstance(it.get("clef"), dict):
                clef_now = it["clef"]
            if "pname" in it:
                o.update(pname=it["pname"], oct=it["oct"], pitch=f"{it['pname']}{it['oct']}",
                         accid=it.get("accid"), accid_ges=it.get("accid_ges"), heeded=it.get("heeded"),
                         accid_id=it.get("accid_id"))
                # An accidental the editor supplied is not printed beside the note.
                if it.get("editorial"):
                    o["editorial"] = True
            if it.get("custos"):
                o["pitch"] = it["custos"]
            if syms[it["symbol"]]["cls"].startswith("accid."):
                o.update(role=it.get("role"), user_heeded=it.get("user_heeded"),
                         user_key_signature=it.get("user_key_signature"))
                if it.get("editorial"):
                    o["editorial"] = True
                if it.get("pitch"):
                    o["pitch"] = it["pitch"]
                named = _letter_of_step(clef_now, it.get("pos"))
                if named:
                    o["pname"], o["oct"] = named
            if it.get("clef"):
                o["clef"] = it["clef"]
        for f in p["flags"]:
            sym = f.get("symbol")
            flags.append({"staff": si + 1, "code": f["code"], "message": f["message"],
                          "region": syms[sym]["id"] if isinstance(sym, int) and 0 <= sym < len(syms) else None})
    # a source accidental: is it heeded now (by default or by the person)? its note knows
    for o in list(out.values()):
        a = o.get("accid_id")
        if a in out and out[a].get("role") == "source":
            out[a]["heeded"] = o.get("heeded")
            out[a]["note"] = next((k for k, v in out.items() if v is o), None)
    from .clefs import clef_mismatch_flags
    from .custos import custos_flags
    flags.extend(clef_mismatch_flags(project, page_id))
    flags.extend(custos_flags(project, page_id))
    return {"page": page_id, "staves": len(lines), "symbols": out, "flags": flags}


def _letter_of_step(clef, pos) -> tuple[str, int] | None:
    """The letter and octave a staff step names under the clef in force.

    Notes already get this letter from the pitch reader. An accidental sits on
    a staff step too, so the same clef and the same counting give its letter.
    Returns None when there is no clef yet, or the step is not a whole number.
    """
    if not isinstance(clef, dict) or isinstance(pos, bool) or not isinstance(pos, int):
        return None
    from .pitch.read import CLEF_REF, diatonic, name
    shape = clef.get("shape")
    cpos = clef.get("pos")
    if shape not in ("C", "F", "G") or isinstance(cpos, bool) or not isinstance(cpos, int):
        return None
    letter, octave = CLEF_REF["clef." + shape]
    return name(diatonic(letter, octave) + (pos - cpos))


def measured_position(project, region) -> int | None:
    """The staff position the reader measures for a symbol (whatever the person set), or None
    when it is on no staff that was found."""
    from .detect import read_layout
    from .pitch.staffpos import head_y, staff_position
    pg = project.data.page(region.page_id)
    if pg is None:
        return None
    rec = read_layout(project, region.page_id)
    lines = _staff_lines(((rec or {}).get("layout") or {}).get("staves") or [])
    si = _staff_of(lines, (region.x, region.y, region.w, region.h)) if lines else None
    if si is None:
        return None
    L = lines[si]
    ys = L["at"](region.x + region.w / 2)
    try:
        yref, _ = head_y(_gray(project, pg), region.cls, [region.x, region.y, region.w, region.h], L["space"], ys)
        return int(staff_position(yref, ys)[0])
    except (ValueError, IndexError, TypeError, FloatingPointError):
        return None
