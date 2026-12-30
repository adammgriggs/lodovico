#!/usr/bin/env python3
"""Join several batches of generated LilyPond strips into one sorted training folder.

    python tools/symbols/combine_strips.py --out COMBINED BATCH [BATCH ...]

Each picture is linked into the new folder when the disk allows it, so the
same picture is not stored twice; otherwise it is copied. Linked pictures are
shared, so finish ageing each batch before combining it. The script refuses
duplicate identifiers, non-synthetic sources, validation strips and an existing
destination, which prevents one batch from silently replacing another. The
index is sorted by file name before training begins.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
from pathlib import Path


def combine(dest: Path, sources: list[Path]) -> list[dict]:
    """Validate all input batches, then create the combined folder and its index."""
    if dest.exists():
        raise SystemExit(f"destination already exists: {dest}; choose a new folder")
    combined = []
    ids = set()
    for src in sources:
        index = json.loads((src / "INDEX.json").read_text(encoding="utf-8"))
        if index["summary"].get("sources") != ["lilypond"]:
            raise SystemExit(f"{src} is not a set of LilyPond-generated strips")
        for item in index["items"]:
            sid = item["id"]
            if item.get("split") != "train":
                raise SystemExit(f"{src}: {sid} is not a training strip")
            if sid in ids:
                raise SystemExit(f"duplicate strip identifier: {sid}; generate batches with different --prefix values")
            if not (src / item["file"]).is_file():
                raise SystemExit(f"missing picture: {src / item['file']}")
            ids.add(sid)
            combined.append((src / item["file"], {**item, "file": f"train/{sid}.png"}))
    (dest / "train").mkdir(parents=True)
    for original, item in combined:
        target = dest / item["file"]
        try:
            os.link(original, target)
        except OSError:
            shutil.copy2(original, target)
    items = sorted((item for _, item in combined), key=lambda item: item["file"])
    summary = {"n": len(items), "train": len(items), "val": 0, "sources": ["lilypond"],
               "combined_from": [src.name for src in sources]}
    tmp = dest / "INDEX.json.tmp"
    tmp.write_text(json.dumps({"summary": summary, "items": items}, indent=1), encoding="utf-8")
    tmp.replace(dest / "INDEX.json")
    return items


def main() -> None:
    """Read the command line and combine the chosen batches."""
    ap = argparse.ArgumentParser(description="Combine generated LilyPond training strips")
    ap.add_argument("--out", type=Path, required=True, help="new combined folder")
    ap.add_argument("sources", nargs="+", type=Path)
    args = ap.parse_args()
    items = combine(args.out, args.sources)
    print(json.dumps({"combined": len(items), "out": str(args.out)}))


if __name__ == "__main__":
    main()
