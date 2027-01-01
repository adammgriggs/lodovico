"""Staff labels, verified-staff export, and duplicate filtering.

A person checks the symbols on each staff. This module turns those confirmed
symbols into the token strings the whole-staff reader trains on, cuts the
straightened staff picture, and packs the qualifying staves of the open
project into one zip file.

Only pages whose source licence is public domain (PDM-1.0 or CC0-1.0) are
exported. Reader profiles and earlier learning are left out: the zip holds
the strip pictures, the labels, and the source details stored in the project.

``unique()`` drops exact and near copies so the same staff is not added twice.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import uuid
import zipfile
from pathlib import Path

import numpy as np

from . import __version__
from . import errors as E
from .fsio import check_path_text, fsync_dir, sanitize_filename, sha256_file
from .model import now_iso
from .symbols.agnostic import takes_position, token_for
from .symbols.classes import CLASSES
from .vocab import LICENCES

# Signs the reader is not asked to name. They stay on the page; they get no token.
SKIP_ALWAYS = {"custos", "signum.congruentiae"}

# Licences that allow a page to leave the project as training data.
OPEN_LICENCES = frozenset({"PDM-1.0", "CC0-1.0"})

FORMAT_NAME = "lodovico-staves"
FORMAT_VERSION = 1
LICENCE_HINT = "Set the source's licence if it really is public domain."

# Near-duplicate thresholds on a 64-bit difference hash of the strip.
NEAR_SAME_TOKENS = 6
NEAR_ANY_TOKENS = 3


def _staff_line_ys(staff) -> list[float]:
    """Five staff-line heights at the middle of the staff, top line first."""
    from .symbols.strips import _line
    lines = []
    x0 = float(staff.x0 if hasattr(staff, "x0") else staff["x0"])
    x1 = float(staff.x1 if hasattr(staff, "x1") else staff["x1"])
    xs = np.linspace(x0, x1, 8)
    for i in range(5):
        lx, ly = _line(staff, i)
        lines.append([float(np.interp(x, lx, ly)) for x in xs])
    mid = len(xs) // 2
    return [row[mid] for row in lines]


def _measure_pos(region, staff) -> int | None:
    """Staff position from the box when the person did not store one."""
    if staff is None:
        return None
    try:
        from .pitch.staffpos import staff_position
        y = region.y + region.h / 2.0
        pos, _dist = staff_position(y, _staff_line_ys(staff))
        return int(pos)
    except Exception:  # noqa: BLE001
        return None


def _printed_cls(region) -> str:
    """The sign the page shows. An emendation keeps the earlier class when there is one."""
    if region.intent == "emendation" and region.was:
        return region.was
    return region.cls


def tokens_for_staff(regions: list, staff) -> tuple[list[str], list[str]]:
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
        pos = r.pos if isinstance(r.pos, int) else _measure_pos(r, staff)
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


def _label_blocks_export(warnings: list[str]) -> str | None:
    """A skip reason when labelling left a hole the reader cannot train on."""
    for w in warnings:
        if "unknown symbol" in w:
            return "unknown symbol"
        if "no staff position" in w:
            return "no staff position"
    return None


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


# ------------------------------------------------------------------ export

def default_bundle_name(title: str) -> str:
    stem = sanitize_filename((title or "project").strip() or "project", 80)
    if stem.lower().endswith(".zip"):
        stem = stem[:-4]
    return f"{stem}-staves.zip"


def _page_gray(project, page):
    """The page as 8-bit grey at its stored size, or None when it cannot be read."""
    from PIL import Image
    from .fsio import sha256_file as sha_of
    try:
        f = project.file(page.image)
        if sha_of(f) != page.image_sha256:
            return None
        if page.width * page.height > project.limits.max_pixels:
            return None
        with Image.open(f) as im:
            return np.asarray(im.convert("L"))
    except (OSError, ValueError, E.LodovicoError, MemoryError):
        return None


def _page_staves(project, page, gray) -> list:
    """Saved staves when the page has been analysed; otherwise find them now."""
    from .detect import read_layout
    rec = read_layout(project, page.id)
    if rec and isinstance(rec.get("layout"), dict):
        staves = rec["layout"].get("staves") or []
        if staves:
            return list(staves)
    try:
        from . import layout
        return list(layout.analyse(gray, deadline_s=30.0).staves)
    except Exception:  # noqa: BLE001 - a missing staff is a skip, not a crash
        return []


def _staff_index(region, staves) -> int | None:
    if not staves:
        return None
    from .reading import _staff_lines, _staff_of
    lines = _staff_lines(staves)
    return _staff_of(lines, (region.x, region.y, region.w, region.h))


def _source_block(project, page) -> dict:
    """Title, library, shelfmark, url and licence as stored on the project."""
    from .collation import holding_of_page
    d = project.data
    src = d.source(page.source_id)
    rights = src.rights if src else None
    hid = holding_of_page(d, page.id)
    holding = d.holding(hid) if hid else None
    piece = d.piece
    title = (piece.source_title or piece.imprint
             or (holding.name if holding else "") or d.title or "")
    library = piece.library or ""
    shelfmark = piece.shelfmark or (holding.siglum if holding else "") or ""
    url = piece.source_url or ""
    if not url and rights and rights.source_url:
        url = rights.source_url
    licence = rights.licence if rights else "unknown"
    licence_url = (rights.licence_url if rights and rights.licence_url else "") or ""
    if not licence_url:
        licence_url = LICENCES.get(licence, {}).get("url", "") or ""
    return {
        "title": title,
        "holding_library": library,
        "shelfmark": shelfmark,
        "url": url,
        "licence": licence,
        "licence_url": licence_url,
        "attribution": (rights.attribution if rights else "") or "",
    }


def _licences_md(records: list[dict]) -> str:
    by: dict[str, list[dict]] = {}
    for rec in records:
        lic = (rec.get("source") or {}).get("licence") or "unknown"
        by.setdefault(lic, []).append(rec)
    out = ["# Licences of the staves in this bundle", "",
           "Each staff keeps the licence of its source. Only public-domain pages "
           "(PDM-1.0 or CC0-1.0) are exported.", ""]
    for lic, items in sorted(by.items()):
        info = LICENCES.get(lic, {})
        out.append(f"## {info.get('name', lic)} ({lic})")
        url = info.get("url") or (items[0].get("source") or {}).get("licence_url") or ""
        if url:
            out.append(f"Licence: {url}")
        out.append("")
        attrs = sorted({
            ((i.get("source") or {}).get("attribution") or "",
             (i.get("source") or {}).get("url") or "",
             (i.get("source") or {}).get("title") or "")
            for i in items
        })
        for attr, src_url, title in attrs:
            n = sum(1 for i in items
                    if ((i.get("source") or {}).get("attribution") or "",
                        (i.get("source") or {}).get("url") or "",
                        (i.get("source") or {}).get("title") or "") == (attr, src_url, title))
            line = f"- {n} staff(ves): {attr or title or 'no attribution recorded'}"
            if src_url:
                line += f" <{src_url}>"
            out.append(line)
        out.append("")
    return "\n".join(out)


def _public_record(rec: dict) -> dict:
    """The JSON stored in the zip: no picture bytes, no split (intake decides)."""
    skip = {"png", "split"}
    return {k: v for k, v in rec.items() if k not in skip and not str(k).startswith("_")}


def collect_verified(project) -> dict:
    """Walk the open project and return qualifying staff records plus a summary.

    A page is used only when its source licence is PDM-1.0 or CC0-1.0. A staff
    is used when it has at least one confirmed symbol, no leftover suggestions,
    and labelling produces no unknown-symbol or missing-position warning.
    """
    skipped: dict[str, int] = {}
    excluded: list[dict] = []
    records: list[dict] = []
    exported_at = now_iso()
    d = project.data

    def skip(reason: str, n: int = 1) -> None:
        skipped[reason] = skipped.get(reason, 0) + n

    for page in d.pages:
        source = _source_block(project, page)
        licence = source["licence"] or "unknown"
        if licence not in OPEN_LICENCES:
            excluded.append({
                "page": page.label or page.id,
                "page_id": page.id,
                "licence": licence,
                "reason": f"licence is {licence}, not public domain",
                "hint": LICENCE_HINT,
            })
            continue
        gray = _page_gray(project, page)
        if gray is None:
            skip("page image unreadable")
            continue
        staves = _page_staves(project, page, gray)
        if not staves:
            skip("no staves found")
            continue
        symbols = [r for r in d.regions if r.page_id == page.id and r.kind == "symbol"]
        groups: dict[int, list] = {i: [] for i in range(len(staves))}
        leftover = []
        for r in symbols:
            si = _staff_index(r, staves)
            if si is None:
                leftover.append(r)
            else:
                groups.setdefault(si, []).append(r)
        if leftover:
            if len(staves) == 1:
                groups[0].extend(leftover)
            else:
                skip("symbol on no staff", len(leftover))
        from .symbols.strips import extract
        for si, staff in enumerate(staves):
            regs = groups.get(si, [])
            if not regs:
                continue
            confirmed = [r for r in regs if r.status == "confirmed"]
            suggested = [r for r in regs if r.status == "suggested"]
            if suggested:
                skip("unconfirmed suggestions")
                continue
            if not confirmed:
                skip("no confirmed symbols")
                continue
            tokens, warnings = tokens_for_staff(confirmed, staff)
            blocked = _label_blocks_export(warnings)
            if blocked:
                skip(blocked)
                continue
            if not tokens:
                skip("no labels")
                continue
            try:
                strip = extract(gray, staff)
            except Exception:  # noqa: BLE001
                skip("could not cut the staff strip")
                continue
            png = png_of(strip.image)
            sha = hashlib.sha256(png).hexdigest()
            ident = sha[:16]
            h, w = strip.image.shape[:2]
            src_public = {k: source[k] for k in
                          ("title", "holding_library", "shelfmark", "url", "licence", "licence_url")}
            rec = {
                "id": ident,
                "file": f"staves/{ident}.png",
                "tokens": tokens,
                "source": src_public,
                "page": page.label or page.id,
                "staff_index": si,
                "project_id": d.project_id,
                "lodovico_version": __version__,
                "exported": exported_at,
                "width": int(w),
                "height": int(h),
                "_png": png,
            }
            # attribution is used only for LICENCES.md, then dropped from the stored source
            rec["_attribution"] = source.get("attribution") or ""
            records.append(rec)

    kept, dropped = unique(records)
    return {
        "records": kept,
        "dropped": dropped,
        "skipped": skipped,
        "excluded": excluded,
        "exported_at": exported_at,
    }


def write_bundle(project, out: str | os.PathLike) -> dict:
    """Write ``<title>-staves.zip`` for the open project. The file appears complete or not at all."""
    out = Path(out)
    check_path_text(out, "staff bundle")
    if out.exists():
        raise E.UsageError(f"'{out}' already exists.", "Choose a new file name for the staff bundle.")
    collected = collect_verified(project)
    records = collected["records"]
    tmp = out.with_name(f".{out.name}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        staging = out.with_name(f".{out.name}.{uuid.uuid4().hex[:8]}.dir")
        staging.mkdir(parents=True)
        (staging / "staves").mkdir()
        public = []
        for rec in records:
            ident = rec["id"]
            png = rec["_png"]
            body = _public_record(rec)
            body["file"] = f"staves/{ident}.png"
            (staging / "staves" / f"{ident}.png").write_bytes(png)
            (staging / "staves" / f"{ident}.json").write_text(
                json.dumps(body, indent=1, ensure_ascii=False), encoding="utf-8")
            public.append(body)
        index = {"format": FORMAT_NAME, "format_version": FORMAT_VERSION, "items": public}
        (staging / "INDEX.json").write_text(json.dumps(index, indent=1, ensure_ascii=False), encoding="utf-8")
        licence_rows = []
        for rec in records:
            row = dict(rec)
            src = dict(row.get("source") or {})
            src["attribution"] = rec.get("_attribution") or ""
            row["source"] = src
            licence_rows.append(row)
        (staging / "LICENCES.md").write_text(_licences_md(licence_rows), encoding="utf-8")
        lines = []
        for f in sorted(staging.rglob("*")):
            if f.is_file():
                lines.append(f"{sha256_file(f)}  {f.relative_to(staging).as_posix()}")
        (staging / "CHECKSUMS.sha256").write_text("\n".join(lines) + "\n", encoding="utf-8")
        with zipfile.ZipFile(tmp, "w", allowZip64=True) as z:
            for f in sorted(staging.rglob("*")):
                if not f.is_file():
                    continue
                rel = f.relative_to(staging).as_posix()
                zi = zipfile.ZipInfo.from_file(f, rel)
                zi.compress_type = zipfile.ZIP_DEFLATED if rel.endswith((".json", ".md", ".sha256")) else zipfile.ZIP_STORED
                zi.external_attr = 0o100644 << 16
                z.write(f, rel)
        with open(tmp, "rb+") as fh:
            os.fsync(fh.fileno())
        if out.exists():
            raise E.UsageError(f"'{out}' already exists.", "Choose a new file name for the staff bundle.")
        os.replace(tmp, out)
        fsync_dir(out.parent)
    except OSError as e:
        tmp.unlink(missing_ok=True)
        raise E.storage_error_from_oserror(e, "write the staff bundle") from None
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    finally:
        import shutil
        if "staging" in locals():
            shutil.rmtree(staging, ignore_errors=True)
    summary = {
        "out": str(out),
        "exported": len(records),
        "skipped": collected["skipped"],
        "excluded": collected["excluded"],
        "duplicates": len(collected["dropped"]),
        "dropped": [{"id": r.get("id"), "reason": r.get("drop_reason"), "kept_id": r.get("kept_id")}
                    for r in collected["dropped"]],
        "label_conflicts": [r for r in collected["dropped"] if r.get("drop_reason") == "label conflict"],
    }
    return summary


def summary_text(summary: dict) -> str:
    """A short report a person can read after an export."""
    lines = [f"Exported {summary.get('exported', 0)} verified staff(ves)."]
    skipped = summary.get("skipped") or {}
    if skipped:
        lines.append("Skipped: " + "; ".join(f"{v} {k}" for k, v in skipped.items()) + ".")
    excluded = summary.get("excluded") or []
    if excluded:
        lines.append(f"Left out {len(excluded)} page(s) whose licence is not public domain.")
        for row in excluded[:8]:
            lines.append(f"  {row.get('page')}: {row.get('reason')}. {row.get('hint') or LICENCE_HINT}")
    n = summary.get("duplicates") or 0
    if n:
        lines.append(f"Dropped {n} duplicate staff(ves).")
    conflicts = summary.get("label_conflicts") or []
    if conflicts:
        lines.append(f"{len(conflicts)} labelling conflict(s) to review.")
    return "\n".join(lines)
