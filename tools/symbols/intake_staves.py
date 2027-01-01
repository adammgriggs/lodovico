#!/usr/bin/env python3
"""Add checked exchange staves to the real-strip training folder.

Lodovico sends checked staves as a zip in the lodovico-exchange format.
This tool opens that zip carefully, keeps only public-domain items with
known tokens, drops copies already in the pool, and files each new staff
as train or val.

    python tools/symbols/intake_staves.py BUNDLE.zip --real-dir DIR [--dry-run]

The whole of one source stays on one side of the split. A source already in
DIR/SPLIT.json keeps its side. A new source goes to val with 20% probability,
otherwise train. Near-duplicates never sit on opposite sides, because unique()
drops them before the split is applied.

Keep the zip and the real-strip folder outside the repository.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import stat
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from lodovico import errors as E  # noqa: E402
from lodovico.limits import Limits  # noqa: E402
from lodovico.staves import OPEN_LICENCES, unique  # noqa: E402

FORMAT_NAME = "lodovico-exchange"
FORMAT_VERSION = 1
from lodovico.symbols.agnostic import VOCAB  # noqa: E402

_ALLOWED = re.compile(
    r"^(INDEX\.json|CHECKSUMS\.sha256|strips/[0-9a-f]{16}\.png|images/[0-9a-f]{16}\.png)$")
_BAD_CHARS = re.compile(r"[\x00-\x1f\x7f]")
_VOCAB = set(VOCAB)
VAL_FRACTION = 0.2
SPLIT_SEED = "lodovico-staves-1"


def _open_zip(path: Path) -> zipfile.ZipFile:
    try:
        with open(path, "rb") as f:
            head = f.read(4)
    except OSError as e:
        raise E.InputRejected(f"The file '{path.name}' could not be read.", detail=repr(e)) from None
    if head != b"PK\x03\x04":
        raise E.UnsupportedFile(f"'{path.name}' is not a zip of exchange staves.")
    try:
        return zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError, ValueError, EOFError) as e:
        raise E.DamagedFile(f"The file '{path.name}' is damaged or incomplete.", detail=repr(e)) from None


def _read_member(z: zipfile.ZipFile, info: zipfile.ZipInfo, limit: int, what: str, name: str) -> bytes:
    if info.file_size > limit:
        raise E.TooLarge(f"The {what} in '{name}' is larger than the limit.")
    try:
        with z.open(info) as f:
            data = f.read(limit + 1)
    except Exception as e:  # noqa: BLE001
        raise E.DamagedFile(f"The file '{name}' is damaged ({what} cannot be read).", detail=repr(e)) from None
    if len(data) > limit:
        raise E.TooLarge(f"The {what} in '{name}' is larger than the limit.")
    return data


def scan_bundle(z: zipfile.ZipFile, name: str, limits: Limits) -> list[zipfile.ZipInfo]:
    """Check names, links, sizes and compression. Nothing is unpacked yet."""
    infos = z.infolist()
    if len(infos) > limits.max_archive_members:
        raise E.TooLarge("The file contains far too many parts.")
    names: set[str] = set()
    lowered: set[str] = set()
    todo: list[zipfile.ZipInfo] = []
    declared = 0
    for info in infos:
        fn = info.filename
        raw = info.orig_filename or fn
        if info.is_dir():
            if fn.rstrip("/") in ("staves", "strips", "images") or fn in ("staves/", "strips/", "images/"):
                continue
            raise E.InputRejected(f"The file contains an unexpected folder ({fn[:80]!r}).")
        if any(not _ALLOWED.match(n) or n.rsplit("/", 1)[-1] in (".", "..") or _BAD_CHARS.search(n)
               or n.startswith("/") or ".." in n.split("/")
               for n in (fn, raw)) or fn in names or fn.lower() in lowered or raw.lower() in lowered:
            raise E.InputRejected(f"The file contains an unexpected entry ({fn[:80]!r}), "
                                  "so it was not opened.")
        mode = (info.external_attr >> 16) & 0o170000
        if mode and not stat.S_ISREG(mode):
            raise E.InputRejected("The file contains a link or special file, which is not allowed.")
        if info.flag_bits & 0x1:
            raise E.InputRejected("The file is password-protected.")
        if info.compress_size and info.file_size / max(1, info.compress_size) > limits.max_archive_ratio:
            raise E.TooLarge("The file is compressed in a suspicious way (a possible 'zip bomb').")
        names.add(fn)
        lowered.add(fn.lower())
        declared += info.file_size
        todo.append(info)
    if declared > limits.max_archive_bytes:
        raise E.TooLarge("The file would unpack to more than the size limit.")
    for need in ("INDEX.json", "CHECKSUMS.sha256"):
        if need not in names:
            raise E.InputRejected(f"'{name}' is not a staff bundle (it has no {need}).")
    return todo


def _parse_checksums(text: str) -> dict[str, str]:
    out = {}
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        parts = line.split(None, 1)
        if len(parts) != 2 or not re.fullmatch(r"[0-9a-f]{64}", parts[0]):
            raise E.InputRejected("CHECKSUMS.sha256 is not in the expected form.")
        rel = parts[1].lstrip("*").strip()
        if rel == "CHECKSUMS.sha256":
            continue
        out[rel] = parts[0]
    return out


def read_bundle(path: Path, limits: Limits | None = None) -> tuple[dict, dict[str, bytes]]:
    """Open the zip safely, check checksums and INDEX.json, return index and file bytes."""
    limits = limits or Limits.from_env()
    path = Path(path)
    z = _open_zip(path)
    with z:
        todo = scan_bundle(z, path.name, limits)
        members = {i.filename: i for i in todo}
        blobs: dict[str, bytes] = {}
        written = 0
        declared = sum(i.file_size for i in todo)
        for info in todo:
            limit = limits.max_project_json_bytes if info.filename.endswith((".json", ".md", ".sha256")) \
                else limits.max_file_bytes
            data = _read_member(z, info, limit, info.filename, path.name)
            written += len(data)
            if written > limits.max_archive_bytes or written > declared + 1024:
                raise E.TooLarge("The file unpacks to more data than it declares; it was refused as unsafe.")
            blobs[info.filename] = data
    try:
        sums = _parse_checksums(blobs["CHECKSUMS.sha256"].decode("utf-8"))
    except UnicodeDecodeError:
        raise E.DamagedFile("CHECKSUMS.sha256 cannot be read.") from None
    for rel, want in sums.items():
        if rel not in blobs:
            raise E.ChecksumMismatch(f"'{path.name}' lists '{rel}' in its checksums, but that file is missing.")
        got = hashlib.sha256(blobs[rel]).hexdigest()
        if got != want:
            raise E.ChecksumMismatch(f"'{path.name}' does not match its checksums ({rel}).")
    for rel in blobs:
        if rel != "CHECKSUMS.sha256" and rel not in sums:
            raise E.ChecksumMismatch(f"'{path.name}' has '{rel}' with no checksum.")
    try:
        index = json.loads(blobs["INDEX.json"].decode("utf-8"))
    except (ValueError, UnicodeDecodeError, RecursionError):
        raise E.DamagedFile("INDEX.json cannot be read.") from None
    if not isinstance(index, dict) or index.get("format") != FORMAT_NAME:
        raise E.InputRejected("INDEX.json is not a lodovico-exchange index.")
    version = index.get("format_version")
    if version != FORMAT_VERSION:
        raise E.NewerFormat(
            f"This bundle uses format version {version}; this tool reads version {FORMAT_VERSION}.")
    items = index.get("items")
    if not isinstance(items, list):
        raise E.InputRejected("INDEX.json has no items list.")
    return index, blobs


def source_group(rec: dict) -> str:
    """A stable name for the printed source, so a whole source stays on one side."""
    src = rec.get("source") or {}
    parts = [str(src.get(k) or "").strip() for k in
             ("title", "holding_library", "shelfmark", "url")]
    key = " | ".join(parts).strip(" |")
    if key:
        return key
    return str(rec.get("project_id") or rec.get("id") or "unknown")


def _hash_side(group: str) -> str:
    h = int(hashlib.sha256(f"{SPLIT_SEED}|{group}".encode()).hexdigest()[:12], 16) / float(16 ** 12)
    return "val" if h < VAL_FRACTION else "train"


def load_split(real_dir: Path) -> dict:
    path = real_dir / "SPLIT.json"
    if not path.is_file():
        return {"seed": SPLIT_SEED, "val_fraction": VAL_FRACTION, "sources": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"seed": SPLIT_SEED, "val_fraction": VAL_FRACTION, "sources": {}}
    sources = data.get("sources") if isinstance(data, dict) else None
    if not isinstance(sources, dict):
        sources = {}
    clean = {str(k): v for k, v in sources.items() if v in ("train", "val")}
    return {"seed": data.get("seed", SPLIT_SEED) if isinstance(data, dict) else SPLIT_SEED,
            "val_fraction": VAL_FRACTION, "sources": clean}


def load_pool(real_dir: Path) -> list[dict]:
    """Existing real strips, with their PNG bytes, for duplicate checks."""
    real_dir = Path(real_dir)
    index_path = real_dir / "INDEX.json"
    items = []
    if index_path.is_file():
        try:
            items = json.loads(index_path.read_text(encoding="utf-8")).get("items") or []
        except (OSError, ValueError):
            items = []
    pool = []
    for rec in items:
        if not isinstance(rec, dict):
            continue
        rel = rec.get("file")
        if not rel:
            continue
        png_path = real_dir / rel
        if not png_path.is_file():
            continue
        row = dict(rec)
        row["_png"] = png_path.read_bytes()
        row["_from_existing"] = True
        pool.append(row)
    return pool


def _reject_item(rec: dict, blobs: dict[str, bytes]) -> str | None:
    src = rec.get("source") or {}
    licence = src.get("licence") if isinstance(src, dict) else None
    if licence not in OPEN_LICENCES:
        return f"licence is {licence or 'missing'}, not public domain"
    tokens = rec.get("tokens")
    if not isinstance(tokens, list) or not tokens:
        return "no tokens"
    unknown = [t for t in tokens if t not in _VOCAB]
    if unknown:
        return f"token not in the reader vocabulary: {unknown[0]}"
    ident = rec.get("id")
    png_name = rec.get("strip") or rec.get("file") or (f"strips/{ident}.png" if ident else "")
    image_name = rec.get("image") or (f"images/{ident}.png" if ident else "")
    if png_name not in blobs:
        return "picture missing from the bundle"
    if image_name and image_name not in blobs:
        return "original picture missing from the bundle"
    if ident and image_name in blobs:
        sha = hashlib.sha256(blobs[image_name]).hexdigest()
        if ident != sha[:16]:
            return "id does not match the picture"
    return None


def intake(bundle: Path, real_dir: Path, *, dry_run: bool = False, limits: Limits | None = None) -> dict:
    """Read a bundle, drop rejects and duplicates, and add the rest to the real-strip folder."""
    limits = limits or Limits.from_env()
    bundle, real_dir = Path(bundle), Path(real_dir)
    index, blobs = read_bundle(bundle, limits)
    rejected: list[dict] = []
    incoming: list[dict] = []
    for rec in index["items"]:
        if not isinstance(rec, dict):
            rejected.append({"id": None, "reason": "item is not a record"})
            continue
        why = _reject_item(rec, blobs)
        if why:
            rejected.append({"id": rec.get("id"), "reason": why})
            continue
        ident = rec["id"]
        png = blobs[rec.get("strip") or rec.get("file") or f"strips/{ident}.png"]
        row = dict(rec)
        row["_png"] = png
        incoming.append(row)

    pool = load_pool(real_dir) if real_dir.is_dir() else []
    kept, dropped = unique(incoming, existing=pool)
    new_kept = [r for r in kept if not r.get("_from_existing")]
    replaced = [r for r in dropped if r.get("_from_existing")]

    split = load_split(real_dir) if real_dir.is_dir() else {
        "seed": SPLIT_SEED, "val_fraction": VAL_FRACTION, "sources": {}}
    sources = dict(split["sources"])

    added = []
    for rec in new_kept:
        group = source_group(rec)
        if group not in sources:
            sources[group] = _hash_side(group)
        rec["split"] = sources[group]
        added.append(rec)

    report = {
        "added": [{"id": r["id"], "split": r["split"]} for r in added],
        "rejected": rejected,
        "duplicates": [{"id": r.get("id"), "reason": r.get("drop_reason"), "kept_id": r.get("kept_id")}
                       for r in dropped if not r.get("_from_existing")],
        "label_conflicts": [{"id": r.get("id"), "kept_id": r.get("kept_id"),
                             "tokens": r.get("tokens"), "reason": "label conflict"}
                            for r in dropped if r.get("drop_reason") == "label conflict"],
        "replaced": [{"id": r.get("id"), "kept_id": r.get("kept_id")} for r in replaced],
        "dry_run": dry_run,
    }
    if dry_run:
        return report

    real_dir.mkdir(parents=True, exist_ok=True)
    (real_dir / "train").mkdir(exist_ok=True)
    (real_dir / "val").mkdir(exist_ok=True)

    # Drop a pool copy that lost to a larger new picture.
    existing_items = []
    index_path = real_dir / "INDEX.json"
    if index_path.is_file():
        try:
            existing_items = json.loads(index_path.read_text(encoding="utf-8")).get("items") or []
        except (OSError, ValueError):
            existing_items = []
    drop_ids = {r.get("id") for r in replaced}
    kept_existing = []
    for rec in existing_items:
        if rec.get("id") in drop_ids:
            rel = rec.get("file")
            if rel:
                p = real_dir / rel
                p.unlink(missing_ok=True)
                p.with_suffix(".json").unlink(missing_ok=True)
            continue
        kept_existing.append(rec)

    new_items = list(kept_existing)
    for rec in added:
        split_name = rec["split"]
        ident = rec["id"]
        png_rel = f"{split_name}/{ident}.png"
        json_rel = f"{split_name}/{ident}.json"
        (real_dir / png_rel).write_bytes(rec["_png"])
        body = {k: v for k, v in rec.items() if k not in ("png",) and not str(k).startswith("_")}
        body["file"] = png_rel
        body["split"] = split_name
        (real_dir / json_rel).write_text(json.dumps(body, indent=1, ensure_ascii=False), encoding="utf-8")
        new_items.append(body)

    (real_dir / "INDEX.json").write_text(
        json.dumps({"items": new_items}, indent=1, ensure_ascii=False), encoding="utf-8")
    split["sources"] = dict(sorted(sources.items()))
    (real_dir / "SPLIT.json").write_text(json.dumps(split, indent=1, ensure_ascii=False), encoding="utf-8")
    return report


def report_text(report: dict) -> str:
    lines = []
    added = report.get("added") or []
    lines.append(f"Added {len(added)} staff(ves)." + (" (dry run: nothing written)" if report.get("dry_run") else ""))
    for row in added:
        lines.append(f"  {row['id']} -> {row['split']}")
    rejected = report.get("rejected") or []
    if rejected:
        lines.append(f"Rejected {len(rejected)}:")
        for row in rejected:
            lines.append(f"  {row.get('id')}: {row.get('reason')}")
    dups = report.get("duplicates") or []
    if dups:
        lines.append(f"Duplicates dropped {len(dups)}:")
        for row in dups:
            lines.append(f"  {row.get('id')}: {row.get('reason')} (kept {row.get('kept_id')})")
    conflicts = report.get("label_conflicts") or []
    if conflicts:
        lines.append("Label conflicts to review:")
        for row in conflicts:
            lines.append(f"  {row.get('id')} differs from {row.get('kept_id')}")
    if not added and not rejected and not dups:
        lines.append("Nothing new to add.")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description="Add exported verified staves to the real-strip folder")
    ap.add_argument("bundle", type=Path, help="zip of checked exchange staves")
    ap.add_argument("--real-dir", type=Path, required=True, help="real-strip folder (INDEX.json, train/, val/)")
    ap.add_argument("--dry-run", action="store_true", help="report what would be added; write nothing")
    args = ap.parse_args()
    if args.real_dir.resolve().is_relative_to(ROOT):
        ap.error("keep the real-strip folder outside the repository")
    try:
        report = intake(args.bundle, args.real_dir, dry_run=args.dry_run)
    except E.LodovicoError as e:
        print(f"Error: {e.message}", file=sys.stderr)
        if e.hint:
            print(f"       {e.hint}", file=sys.stderr)
        raise SystemExit(e.exit_code) from None
    print(report_text(report))


if __name__ == "__main__":
    main()
