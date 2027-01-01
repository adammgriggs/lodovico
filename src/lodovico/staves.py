"""Staff labels, pictures, and duplicate filtering.

A person checks the symbols on each staff. This module turns those confirmed
symbols into the token strings the whole-staff reader trains on, and it keeps
the small picture helpers that training intake still needs.

``unique()`` drops exact and near copies so the same staff is not added twice.
An unset staff position is measured from the notehead ink, the same way the
learner measures a dragged box.
"""
from __future__ import annotations

import hashlib
import io
from pathlib import Path

import numpy as np

from .symbols.agnostic import takes_position, token_for
from .symbols.classes import CLASSES

# Signs the reader is not asked to name. They stay on the page; they get no token.
SKIP_ALWAYS = {"custos", "signum.congruentiae"}

# Licences that allow a page to leave the project as training data.
OPEN_LICENCES = frozenset({"PDM-1.0", "CC0-1.0"})

# Near-duplicate thresholds on a 64-bit difference hash of the strip.
NEAR_SAME_TOKENS = 6
NEAR_ANY_TOKENS = 3


def _measure_pos(region, staff, gray=None) -> int | None:
    """Staff position from the notehead ink when the person did not store one.

    The learner uses the same measurement, so a dragged box is labelled the
    same way in both places. The box's middle height is not used: a stemmed
    note's box sits on the stem, not on the head.
    """
    if staff is None:
        return None
    try:
        from .pitch.staffpos import head_y, staff_position
        from .symbols.strips import _line, staff_geometry
        x, y, w, h = region.x, region.y, region.w, region.h
        cx = x + w / 2.0
        lys = [float(np.interp(cx, *_line(staff, i))) for i in range(5)]
        _x0, _x1, space, _mx, _my = staff_geometry(staff)
        cls = _printed_cls(region)
        yy, _how = head_y(gray, cls, (x, y, w, h), space, lys)
        pos, _dist = staff_position(yy, lys)
        return int(pos)
    except Exception:  # noqa: BLE001
        return None


def _printed_cls(region) -> str:
    """The sign the page shows. An emendation keeps the earlier class when there is one."""
    if region.intent == "emendation" and region.was:
        return region.was
    return region.cls


def tokens_for_staff(regions: list, staff, gray=None) -> tuple[list[str], list[str]]:
    """Turn the confirmed symbols of one staff into reader tokens, left to right.

    Positions count staff steps: 0 = bottom line, 8 = top line. Every rest is
    labelled @4. A dot goes at the note's own position when that is a space,
    otherwise one step higher. Key-signature accidentals, editorial accidentals,
    a custos and a signum congruentiae get no token. Each note of a ligature is
    labelled on its own.
    """
    warnings: list[str] = []
    ordered = sorted(regions, key=lambda r: (r.x, r.y, r.id))
    tokens: list[str] = []
    last_note_pos: int | None = None
    for r in ordered:
        cls = _printed_cls(r)
        if cls in SKIP_ALWAYS:
            continue
        if cls.startswith("accid.") and r.intent == "emendation":
            warnings.append(f"{r.id}: editorial accidental left out")
            continue
        if cls.startswith("accid.") and r.key_signature is True:
            continue
        if cls not in CLASSES:
            warnings.append(f"{r.id}: unknown symbol '{cls}' left out")
            continue
        pos = r.pos if isinstance(r.pos, int) else _measure_pos(r, staff, gray)
        if cls.startswith("rest."):
            tok = token_for(cls, 4)
        elif cls == "dot":
            if last_note_pos is None:
                dot_pos = pos if pos is not None else 4
            else:
                dot_pos = last_note_pos if last_note_pos % 2 else last_note_pos + 1
            tok = token_for("dot", dot_pos)
        elif takes_position(cls):
            if pos is None:
                warnings.append(f"{r.id}: '{cls}' has no staff position")
                continue
            tok = token_for(cls, pos)
            if cls.startswith("note."):
                last_note_pos = pos
        else:
            tok = token_for(cls, None)
        if tok:
            tokens.append(tok)
        else:
            warnings.append(f"{r.id}: '{cls}' could not be labelled")
    return tokens, warnings


# ------------------------------------------------------------------ pictures

def png_of(gray: np.ndarray) -> bytes:
    """A grayscale PNG of a strip, at the strip's own size."""
    from PIL import Image
    buf = io.BytesIO()
    Image.fromarray(np.asarray(gray, dtype=np.uint8), mode="L").save(buf, format="PNG")
    return buf.getvalue()


def gray_of_png(png: bytes) -> np.ndarray:
    from PIL import Image
    with Image.open(io.BytesIO(png)) as im:
        return np.asarray(im.convert("L"))


def dhash64(gray: np.ndarray) -> int:
    """64-bit difference hash: resize to 9x8 grey, then compare neighbouring pixels."""
    from PIL import Image
    im = Image.fromarray(np.asarray(gray, dtype=np.uint8), mode="L")
    small = np.asarray(im.resize((9, 8), Image.Resampling.BILINEAR), dtype=np.int16)
    bits = 0
    for y in range(8):
        for x in range(8):
            bits = (bits << 1) | int(small[y, x + 1] > small[y, x])
    return bits


def hamming64(a: int, b: int) -> int:
    return int((a ^ b).bit_count())


def _png_bytes(rec: dict) -> bytes:
    png = rec.get("_png") or rec.get("png")
    if isinstance(png, (bytes, bytearray)):
        return bytes(png)
    path = rec.get("_png_path")
    if path:
        return Path(path).read_bytes()
    from . import errors as E
    raise E.UsageError("A staff record has no picture to compare.")


def _area(rec: dict, png: bytes) -> int:
    w, h = rec.get("width"), rec.get("height")
    if isinstance(w, int) and isinstance(h, int) and w > 0 and h > 0:
        return w * h
    gray = gray_of_png(png)
    return int(gray.shape[0] * gray.shape[1])


def _provenance(rec: dict) -> dict:
    """The details that travel with a dropped copy, so a person can find it."""
    out = {}
    for key in ("id", "file", "tokens", "source", "page", "staff_index",
                "project_id", "lodovico_version", "exported", "split"):
        if key in rec:
            out[key] = rec[key]
    return out


def _tokens_key(rec: dict) -> tuple:
    return tuple(rec.get("tokens") or [])


def unique(records, existing=()) -> tuple[list[dict], list[dict]]:
    """Keep one copy of each staff.

    Exact duplicate: the same PNG SHA-256.
    Near duplicate: the same tokens and a difference-hash distance of at most
    6 bits, or a distance of at most 3 bits even when the tokens differ (the
    same staff labelled two ways: keep the first and report the conflict).

    The better copy is the larger picture, then the earlier one. Provenance of
    a dropped copy is merged into ``also_from`` on the kept record.
    ``existing`` is the pool already stored, so intake can skip copies of those.
    """
    prepared = []
    order = 0
    for rec in list(existing) + list(records):
        png = _png_bytes(rec)
        sha = hashlib.sha256(png).hexdigest()
        gray = gray_of_png(png)
        item = dict(rec)
        item["_png"] = png
        item["_sha"] = sha
        item["_dhash"] = dhash64(gray)
        item["_area"] = _area(rec, png)
        item["_order"] = order
        item["_from_existing"] = order < len(existing)
        if not item.get("id"):
            item["id"] = sha[:16]
        prepared.append(item)
        order += 1

    kept: list[dict] = []
    dropped: list[dict] = []

    def merge(winner: dict, loser: dict) -> None:
        extra = list(winner.get("also_from") or [])
        extra.append(_provenance(loser))
        extra.extend(loser.get("also_from") or [])
        winner["also_from"] = extra

    for item in prepared:
        match = None
        kind = None
        for other in kept:
            if item["_sha"] == other["_sha"]:
                same_tokens = _tokens_key(item) == _tokens_key(other)
                match, kind = other, "exact duplicate" if same_tokens else "label conflict"
                break
            dist = hamming64(item["_dhash"], other["_dhash"])
            same_tokens = _tokens_key(item) == _tokens_key(other)
            if dist <= NEAR_ANY_TOKENS and not same_tokens:
                match, kind = other, "label conflict"
                break
            if dist <= NEAR_ANY_TOKENS or (same_tokens and dist <= NEAR_SAME_TOKENS):
                match, kind = other, "near duplicate"
                break
        if match is None:
            kept.append(item)
            continue
        # A labelling conflict keeps the first copy so a person can compare them.
        if kind == "label conflict":
            merge(match, item)
            item["drop_reason"] = kind
            item["kept_id"] = match.get("id")
            dropped.append(item)
            continue
        better = item["_area"] > match["_area"] or (
            item["_area"] == match["_area"] and item["_order"] < match["_order"])
        if better:
            merge(item, match)
            match["drop_reason"] = kind
            match["kept_id"] = item.get("id")
            dropped.append(match)
            kept[kept.index(match)] = item
        else:
            merge(match, item)
            item["drop_reason"] = kind
            item["kept_id"] = match.get("id")
            dropped.append(item)

    def public(rec: dict) -> dict:
        # Keep the picture and the existing-pool mark so the caller can write or skip.
        hide = {"_sha", "_dhash", "_area", "_order"}
        return {k: v for k, v in rec.items() if k not in hide}

    return [public(r) for r in kept], [public(r) for r in dropped]
