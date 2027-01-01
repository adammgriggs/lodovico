#!/usr/bin/env python3
"""Publish licence-checked staff crops to the exchange queue.

Each crop file is named after a line in NOTES.tsv. The tool looks the print
up in docs/SOURCES.md, refuses anything that is not PDM-1.0 or CC0-1.0, runs
the base staff reader, and writes queue/<id>/ in groups of up to 20 staves.

    python tools/exchange/publish.py CROPS_DIR --notes NOTES.tsv [--limit N] [--dry-run]
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import random
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools" / "exchange"))

from lodovico import layout  # noqa: E402
from lodovico.symbols.ctc import load, read_strip  # noqa: E402
from lodovico.symbols.strips import extract  # noqa: E402
import github_api  # noqa: E402
import sources as source_table  # noqa: E402

DEFAULT_REPO = "adammgriggs/lodovico-exchange"
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".tif", ".tiff"}
# Native-size staff images are large. Saving a small group at a time keeps each
# GitHub commit manageable and preserves finished groups if a later one fails.
BATCH_SIZE = 20


def read_notes(path: Path) -> dict[str, dict]:
    rows = {}
    with path.open(encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f, delimiter="\t")
        for row in reader:
            name = (row.get("line_name") or "").strip()
            if name:
                rows[name] = row
    return rows


def crop_png(path: Path) -> bytes:
    """The crop as PNG at its native size, grey or RGB, without rescaling."""
    with Image.open(path) as im:
        if im.mode not in ("L", "RGB"):
            im = im.convert("RGB")
        from io import BytesIO
        buf = BytesIO()
        im.save(buf, format="PNG")
        return buf.getvalue()


def suggestions_for(png: bytes) -> list[dict]:
    """Find the staff, read it with the base reader, and return boxes in crop pixels."""
    from io import BytesIO
    with Image.open(BytesIO(png)) as im:
        gray = np.asarray(im.convert("L"))
    try:
        found = layout.analyse(gray, deadline_s=30.0)
    except Exception:  # noqa: BLE001
        return []
    if not found.staves:
        return []
    sess, _card = load()
    out = []
    for staff in found.staves:
        try:
            strip = extract(gray, staff)
            symbols = read_strip(sess, strip.image)
        except Exception:  # noqa: BLE001
            continue
        for det in symbols:
            try:
                x, y, w, h = strip.box_to_page(tuple(det["box"]))
            except (ValueError, TypeError, KeyError):
                continue
            rec = {"cls": det["cls"], "x": round(x, 2), "y": round(y, 2),
                   "w": round(w, 2), "h": round(h, 2), "pos": det.get("pos")}
            out.append(rec)
    return out


def already_known(repo: str) -> set[str]:
    ids = set()
    for row in github_api.list_dir(repo, "queue"):
        name = str(row.get("name") or "")
        if name:
            ids.add(name)
    for folder in ("incoming", "processed"):
        for row in github_api.list_dir(repo, folder):
            name = str(row.get("name") or "")
            if name:
                ids.add(name)
    return ids


def ensure_readme(repo: str, *, dry_run: bool) -> None:
    try:
        github_api.get_raw(repo, "README.md")
        text = github_api.get_raw(repo, "README.md").decode("utf-8", "replace")
        if "queue/<item-id>/item.png" in text:
            return
    except RuntimeError:
        text = ""
    github_api.commit_files(repo, {"README.md": github_api.README.encode("utf-8")},
                            "Document the staff-exchange layout", dry_run=dry_run)


def publish(crops_dir: Path, notes_path: Path, *, repo: str = DEFAULT_REPO, limit: int | None = None,
            dry_run: bool = False) -> dict:
    notes = read_notes(notes_path)
    table = source_table.load_sources(ROOT / "docs" / "SOURCES.md")
    crops = [p for p in sorted(crops_dir.iterdir()) if p.suffix.lower() in IMAGE_EXT]
    random.SystemRandom().shuffle(crops)
    if limit is not None:
        crops = crops[: max(0, int(limit))]
    known = set() if dry_run else already_known(repo)
    refused = []
    published = []
    files: dict[str, bytes] = {}

    def save_batch() -> None:
        """Save the current group to GitHub and release its images from memory."""
        count = len(files) // 2  # Each staff has one image and one description.
        github_api.commit_files(repo, files, f"Publish {count} exchange staves")
        files.clear()

    if not dry_run:
        ensure_readme(repo, dry_run=False)
    for path in crops:
        stem = path.stem
        note = notes.get(stem)
        if not note:
            refused.append({"file": path.name, "reason": "no row in NOTES.tsv"})
            continue
        src = source_table.find_source(table, note.get("source") or note.get("print") or "", note.get("print") or "")
        if src is None:
            refused.append({"file": path.name, "reason": "source not found in docs/SOURCES.md"})
            continue
        if src["licence"] not in source_table.OPEN:
            refused.append({"file": path.name, "reason": f"licence is {src['licence']}, not public domain"})
            continue
        png = crop_png(path)
        ident = hashlib.sha256(png).hexdigest()[:16]
        if ident in known:
            refused.append({"file": path.name, "reason": "already in the queue or already received"})
            continue
        suggestions = suggestions_for(png)
        rec = {
            "format": "lodovico-exchange-item",
            "format_version": 1,
            "id": ident,
            "source": {
                "title": src["title"],
                "holding_library": src["holding_library"],
                "shelfmark": src["shelfmark"],
                "url": src["url"],
                "licence": src["licence"],
                "licence_url": src["licence_url"],
                "page": note.get("line_name") or stem,
            },
            "suggestions": suggestions,
            "reader": {"model": "staff-ctc-2", "profile": "base-mensural"},
            "published": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        files[f"queue/{ident}/item.png"] = png
        files[f"queue/{ident}/item.json"] = json.dumps(rec, indent=1, ensure_ascii=False).encode("utf-8")
        published.append({"id": ident, "file": path.name})
        known.add(ident)
        if not dry_run and len(files) >= 2 * BATCH_SIZE:
            save_batch()
    if not dry_run and files:
        save_batch()
    return {"published": published, "refused": refused, "dry_run": dry_run}


def main() -> None:
    ap = argparse.ArgumentParser(description="Publish staff crops to the exchange queue")
    ap.add_argument("crops", type=Path)
    ap.add_argument("--notes", type=Path, required=True)
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--repo", default=DEFAULT_REPO)
    args = ap.parse_args()
    report = publish(args.crops, args.notes, repo=args.repo, limit=args.limit, dry_run=args.dry_run)
    print(f"Published {len(report['published'])} staff(ves)." + (" (dry run)" if args.dry_run else ""))
    for row in report["published"]:
        print(f"  {row['id']}  {row['file']}")
    if report["refused"]:
        print(f"Refused {len(report['refused'])}:")
        for row in report["refused"]:
            print(f"  {row['file']}: {row['reason']}")


if __name__ == "__main__":
    main()
