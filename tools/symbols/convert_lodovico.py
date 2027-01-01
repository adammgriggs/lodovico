#!/usr/bin/env python3
"""Turn Lodovico transcriptions of real staff strips into training labels.

The user transcribes each single-staff strip in Lodovico and saves it as a
``.lodovico`` file named ``NNNN_<basename>.lodovico``, for example
``0042_susato1544-scan07-s03.lodovico``. This tool reads those files and
writes one JSON label per staff, in the same token form that
``convert_transcription.py`` writes from a LilyPond transcription.

    python tools/symbols/convert_lodovico.py FILE.lodovico [MORE.lodovico ...]
           [--out DIR]

What it does
------------
1. Opens each ``.lodovico`` file the same careful way ``lodovico inspect``
   does: the archive is checked, and nothing is unpacked onto disk.
2. Reads the project description from inside the file.
3. Keeps only symbols the person entered or accepted. Reader suggestions
   that were never accepted are left out, and the summary says how many.
4. Writes tokens with the usual conventions:
     - positions count staff steps: 0 = bottom line, 8 = top line;
     - every rest is labelled @4, wherever it is drawn;
     - a dot goes at the note's own position when that is a space (odd),
       otherwise one step higher;
     - a key-signature accidental gets no token;
     - a custos and a signum congruentiae get no token;
     - each note of a ligature is labelled on its own;
     - an editorial accidental (marked as an emendation) is not labelled.
5. Writes ``<NNNN_basename>.json`` and a summary with warnings: unknown
   symbols, a staff that was not found, or more than one staff.

Keep the ``.lodovico`` files, the labels and the summary outside the
repository. Private scans never belong in git.
"""
from __future__ import annotations

import argparse
import io
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from lodovico import errors as E  # noqa: E402
from lodovico.archive import MANIFEST, _open_zip, _read_member, _scan  # noqa: E402
from lodovico.limits import Limits  # noqa: E402
from lodovico.project import _parse_manifest  # noqa: E402
from lodovico.symbols.agnostic import takes_position, token_for  # noqa: E402
from lodovico.symbols.classes import CLASSES  # noqa: E402

NAME_RE = re.compile(r"^(\d{4}_.+)$")
SKIP_ALWAYS = {"custos", "signum.congruentiae"}


def strip_key(path: Path) -> tuple[str, str | None]:
    """The NNNN_ basename, and a warning when the file name does not follow it."""
    stem = path.stem
    if NAME_RE.match(stem):
        return stem, None
    return stem, f"{path.name}: the name is not NNNN_<basename>.lodovico; using '{stem}'"


def read_project(path: Path, limits: Limits):
    """Read the manifest and page images from a .lodovico file without unpacking it."""
    path = Path(path)
    z = _open_zip(path)
    with z:
        todo, _info = _scan(z, path.name, limits)
        members = {i.filename: i for i in todo}
        if MANIFEST not in members:
            raise E.InputRejected(f"'{path.name}' is not a Lodovico project (it has no manifest.json).")
        raw = _read_member(z, members[MANIFEST], limits.max_project_json_bytes,
                           "project description", path.name)
        data = _parse_manifest(raw, f"manifest.json in {path.name}")
        images = {}
        for page in data.pages:
            info = members.get(page.image)
            if info is None:
                continue
            images[page.id] = _read_member(z, info, limits.max_file_bytes, "page image", path.name)
        autosave = "autosave/manifest.json" in members
    return data, images, autosave


def _staves_of(image_bytes: bytes | None) -> list:
    """Find the staves on a strip picture. An unreadable picture gives no staves."""
    if not image_bytes:
        return []
    try:
        import numpy as np
        from PIL import Image
        from lodovico import layout
        with Image.open(io.BytesIO(image_bytes)) as im:
            gray = np.asarray(im.convert("L"))
        return list(layout.analyse(gray, deadline_s=30.0).staves)
    except Exception:  # noqa: BLE001 - a missing staff is a warning, not a crash
        return []


def _staff_lines(staff) -> list[list[float]]:
    from lodovico.symbols.strips import _line
    import numpy as np
    lines = []
    x0 = float(staff.x0 if hasattr(staff, "x0") else staff["x0"])
    x1 = float(staff.x1 if hasattr(staff, "x1") else staff["x1"])
    xs = np.linspace(x0, x1, 8)
    for i in range(5):
        lx, ly = _line(staff, i)
        lines.append([float(np.interp(x, lx, ly)) for x in xs])
    # staff_position wants five y values, top line first. Use the middle of the staff.
    mid = len(xs) // 2
    return [row[mid] for row in lines]


def _measure_pos(region, staff) -> int | None:
    """Staff position from the box when the person did not store one."""
    if staff is None:
        return None
    try:
        from lodovico.pitch.staffpos import staff_position
        y = region.y + region.h / 2.0
        pos, _dist = staff_position(y, _staff_lines(staff))
        return int(pos)
    except Exception:  # noqa: BLE001
        return None


def _staff_for(region, staves) -> int | None:
    """Which staff a symbol sits on: the nearest middle line."""
    if not staves:
        return None
    from lodovico.reading import _staff_lines, _staff_of
    lines = _staff_lines(staves)
    return _staff_of(lines, (region.x, region.y, region.w, region.h))


def _printed_cls(region) -> str:
    """The sign the page shows. An emendation keeps the earlier class when there is one."""
    if region.intent == "emendation" and region.was:
        return region.was
    return region.cls


def tokens_for_staff(regions: list, staff) -> tuple[list[str], list[str]]:
    """Turn the confirmed symbols of one staff into reader tokens, left to right."""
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


def convert_one(path: Path, limits: Limits | None = None) -> dict:
    """Read one .lodovico file and return labels, skip counts and warnings."""
    limits = limits or Limits.from_env()
    key, name_warning = strip_key(path)
    warnings: list[str] = []
    if name_warning:
        warnings.append(name_warning)
    data, images, autosave = read_project(path, limits)
    if autosave:
        warnings.append(f"{path.name}: unsaved work is in the file; the saved project was used")
    skipped = sum(1 for r in data.regions if r.kind == "symbol" and r.status == "suggested")
    pages = list(data.pages)
    if not pages:
        warnings.append(f"{path.name}: staff not found (the project has no page)")
        return {"key": key, "labels": [], "skipped_suggestions": skipped, "warnings": warnings}

    labels = []
    for page in pages:
        staves = _staves_of(images.get(page.id))
        if not staves:
            warnings.append(f"{path.name}: staff not found on page {page.id}")
        elif len(staves) > 1:
            warnings.append(f"{path.name}: {len(staves)} staves on page {page.id}; one label was written for each")
        confirmed = [r for r in data.regions
                     if r.page_id == page.id and r.kind == "symbol" and r.status == "confirmed"]
        groups: dict[int, list] = {}
        leftover = []
        for r in confirmed:
            si = _staff_for(r, staves) if staves else None
            if si is None:
                leftover.append(r)
            else:
                groups.setdefault(si, []).append(r)
        if leftover and staves:
            # A symbol off every staff still belongs with the nearest one when there is only one.
            if len(staves) == 1:
                groups.setdefault(0, []).extend(leftover)
            else:
                warnings.append(f"{path.name}: {len(leftover)} symbol(s) sit on no staff")
        elif leftover:
            groups.setdefault(0, []).extend(leftover)
        staff_ids = sorted(groups) or [0]
        for si in staff_ids:
            staff = staves[si] if staves and 0 <= si < len(staves) else None
            tokens, more = tokens_for_staff(groups.get(si, []), staff)
            warnings.extend(f"{path.name}: {w}" for w in more)
            label_id = key if len(staff_ids) == 1 else f"{key}-s{si + 1:02d}"
            labels.append({
                "id": label_id,
                "file": f"{label_id}.png",
                "tokens": tokens,
            })
    return {"key": key, "labels": labels, "skipped_suggestions": skipped, "warnings": warnings}


def write_labels(result: dict, out: Path) -> list[Path]:
    """Write one JSON file per staff label."""
    out.mkdir(parents=True, exist_ok=True)
    written = []
    for rec in result["labels"]:
        dest = out / f"{rec['id']}.json"
        dest.write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
        written.append(dest)
    return written


def gather(paths: list[Path]) -> list[Path]:
    """Each given file, or every .lodovico file in a given folder."""
    found: list[Path] = []
    for p in paths:
        if p.is_dir():
            found.extend(sorted(p.glob("*.lodovico")))
        else:
            found.append(p)
    return found


def main() -> None:
    """Convert one or many .lodovico transcriptions and write a summary."""
    ap = argparse.ArgumentParser(description="Turn Lodovico staff transcriptions into reader labels")
    ap.add_argument("files", nargs="+", type=Path, help=".lodovico files, or a folder of them")
    ap.add_argument("--out", type=Path, default=Path("/tmp/lodovico-from-projects"),
                    help="folder for the label JSON files and the summary, outside the repository")
    args = ap.parse_args()
    if args.out.resolve().is_relative_to(ROOT):
        ap.error("keep the labels and the summary outside the repository")
    files = gather(args.files)
    if not files:
        ap.error("no .lodovico files were given")
    limits = Limits.from_env()
    summary = {"files": [], "skipped_suggestions": 0, "warnings": []}
    for path in files:
        try:
            result = convert_one(path, limits)
        except E.LodovicoError as e:
            summary["warnings"].append(f"{path.name}: {e.message}")
            summary["files"].append({"file": str(path), "ok": False, "error": e.message})
            continue
        written = write_labels(result, args.out)
        summary["skipped_suggestions"] += result["skipped_suggestions"]
        summary["warnings"].extend(result["warnings"])
        summary["files"].append({
            "file": str(path), "ok": True, "key": result["key"],
            "labels": [str(p) for p in written],
            "skipped_suggestions": result["skipped_suggestions"],
            "warnings": result["warnings"],
        })
    args.out.mkdir(parents=True, exist_ok=True)
    summary_path = args.out / "summary.json"
    summary_path.write_text(json.dumps(summary, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(summary, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
