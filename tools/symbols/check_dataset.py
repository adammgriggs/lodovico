#!/usr/bin/env python3
"""Check a saved set of generated default-style strips in one command.

    python tools/symbols/check_dataset.py FOLDER [--exclude OTHER_FOLDER ...]

The script reads INDEX.json for the labels, META.json for the melodies, and the
LilyPond logs in png/ for the engraved positions of the signs. If a strip was
engraved again to remove an overlap, its later log replaces the earlier one.
It reports metre problems, melody problems, overlapping signs and missing files.
Each optional excluded folder, such as a test set, is compared picture by
picture so that no identical picture is shared with training. Ligature strips
are counted separately because the metre checker does not cover ligatures.

The command writes checks.json into the folder and returns an error if it finds
a problem. It does not change the pictures or the labels.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import make_default_strips as generator
from check_melodies import check as check_melody
from check_metre import check_metre


def digest(path: Path) -> str:
    """Calculate a fingerprint of a picture's contents."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_folder(folder: Path, exclude: list[Path] | None = None) -> dict:
    """Collect every problem found in one generated folder."""
    index = json.loads((folder / "INDEX.json").read_text(encoding="utf-8"))
    metas = json.loads((folder / "META.json").read_text(encoding="utf-8"))
    logs = sorted((folder / "png").glob("*.log"))
    logs = [p for p in logs if "-redo-" not in p.name] + [p for p in logs if "-redo-" in p.name]
    extents: dict = {}
    for p in logs:
        extents.update(generator.read_extents(p.read_text(encoding="utf-8")))

    problems: dict[str, dict] = {k: {} for k in
        ("metre", "melody", "collisions", "missing_extents", "missing_files", "missing_metadata")}
    hashes = set()
    ligatures = 0
    items = index["items"]
    for item in items:
        sid = item["id"]
        number = int(sid.rsplit("-", 1)[1])
        if "lig.open" in item["tokens"]:
            ligatures += 1
        else:
            found = check_metre(item)
            if found:
                problems["metre"][sid] = found
        if not extents.get(number):
            problems["missing_extents"][sid] = True
        else:
            found = generator.find_collisions(extents[number])
            if found:
                problems["collisions"][sid] = found
        path = folder / item["file"]
        if path.is_file():
            hashes.add(digest(path))
        else:
            problems["missing_files"][sid] = True
        if sid not in metas:
            problems["missing_metadata"][sid] = True
        else:
            found = check_melody(metas[sid])[0]
            if found:
                problems["melody"][sid] = found

    overlap = []
    for root in exclude or []:
        other = json.loads((root / "INDEX.json").read_text(encoding="utf-8"))
        for item in other.get("items", []):
            path = root / item["file"]
            if path.is_file() and digest(path) in hashes:
                overlap.append(str(item.get("id", item["file"])))

    unique = len({item["id"] for item in items})
    report = {"strips": len(items), "unique_ids": unique, "ligature_strips_not_checked_for_metre": ligatures,
              "sources": index["summary"].get("sources"),
              "splits": dict(Counter(item["split"] for item in items))}
    report.update({name: len(found) for name, found in problems.items()})
    report["identical_to_excluded_pictures"] = len(overlap)
    report["ok"] = bool(items) and unique == len(items) and not overlap and not any(problems.values())
    report["examples"] = {name: list(found.items())[:10] for name, found in problems.items() if found}
    return report


def main() -> None:
    """Run the checks, save the report, and signal failure to the caller."""
    ap = argparse.ArgumentParser(description="Check generated strips for metre, melody and overlap problems")
    ap.add_argument("folder", type=Path)
    ap.add_argument("--exclude", type=Path, action="append", default=[],
                    help="another strip folder whose pictures must not occur here; may be repeated")
    args = ap.parse_args()
    report = check_folder(args.folder, args.exclude)
    (args.folder / "checks.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(json.dumps(report, indent=1))
    raise SystemExit(0 if report["ok"] else 1)


if __name__ == "__main__":
    main()
