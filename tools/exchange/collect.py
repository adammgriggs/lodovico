#!/usr/bin/env python3
"""Collect uploaded exchange bundles into the real-strip training folder.

Each zip in incoming/ is downloaded, checked, and added with the intake tool.
The zip then moves to processed/, and the matching queue items are deleted,
in one commit.

    python tools/exchange/collect.py --real-dir DIR [--dry-run]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import zipfile
from io import BytesIO
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools" / "symbols"))
sys.path.insert(0, str(ROOT / "tools" / "exchange"))

import github_api  # noqa: E402
import intake_staves as intake  # noqa: E402

DEFAULT_REPO = "adammgriggs/lodovico-exchange"


def verify_zip(data: bytes) -> dict:
    with zipfile.ZipFile(BytesIO(data)) as z:
        names = set(z.namelist())
        if "INDEX.json" not in names or "CHECKSUMS.sha256" not in names:
            raise ValueError("the zip is not an exchange bundle")
        sums = {}
        for line in z.read("CHECKSUMS.sha256").decode("utf-8").splitlines():
            parts = line.split(None, 1)
            if len(parts) == 2:
                sums[parts[1].lstrip("*").strip()] = parts[0]
        for rel, want in sums.items():
            if rel == "CHECKSUMS.sha256":
                continue
            got = hashlib.sha256(z.read(rel)).hexdigest()
            if got != want:
                raise ValueError(f"checksum mismatch: {rel}")
        return json.loads(z.read("INDEX.json"))


def collect(real_dir: Path, *, repo: str = DEFAULT_REPO, dry_run: bool = False) -> dict:
    incoming = [r for r in github_api.list_dir(repo, "incoming")
                if str(r.get("name") or "").endswith(".zip")]
    reports = []
    files: dict[str, bytes | None] = {}
    for row in incoming:
        name = row["name"]
        data = github_api.get_raw(repo, f"incoming/{name}")
        index = verify_zip(data)
        tmp = real_dir.parent / f".collect-{name}"
        tmp.write_bytes(data)
        try:
            report = intake.intake(tmp, real_dir, dry_run=dry_run)
        finally:
            tmp.unlink(missing_ok=True)
        reports.append({"zip": name, "intake": report, "items": [it.get("id") for it in index.get("items") or []]})
        files[f"processed/{name}"] = data
        files[f"incoming/{name}"] = None
        for ident in reports[-1]["items"]:
            if ident:
                files[f"queue/{ident}/item.png"] = None
                files[f"queue/{ident}/item.json"] = None
    if files and not dry_run:
        github_api.commit_files(repo, files, f"Collect {len(incoming)} exchange bundle(s)")
    return {"bundles": reports, "dry_run": dry_run}


def main() -> None:
    ap = argparse.ArgumentParser(description="Collect uploaded exchange staves")
    ap.add_argument("--real-dir", type=Path, required=True)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--repo", default=DEFAULT_REPO)
    args = ap.parse_args()
    if args.real_dir.resolve().is_relative_to(ROOT):
        ap.error("keep the real-strip folder outside the repository")
    report = collect(args.real_dir, repo=args.repo, dry_run=args.dry_run)
    if not report["bundles"]:
        print("Nothing waiting in incoming/.")
        return
    for row in report["bundles"]:
        added = (row["intake"] or {}).get("added") or []
        print(f"{row['zip']}: added {len(added)} staff(ves).")
        print(intake.report_text(row["intake"]))


if __name__ == "__main__":
    main()
