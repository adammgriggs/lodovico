"""Verified-staff export, duplicate filtering, and intake of a tiny bundle."""
from __future__ import annotations

import hashlib
import io
import json
import sys
import zipfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from lodovico import ops
from lodovico.importer import import_files
from lodovico.project import Project
from lodovico.staves import png_of, unique, write_bundle

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "symbols"))

import intake_staves as intake  # noqa: E402


def _strip(seed: int = 0, w: int = 160, h: int = 80) -> np.ndarray:
    """A small grey picture with a few dark bars, distinct for each seed."""
    img = np.full((h, w), 240, dtype=np.uint8)
    rng = np.random.default_rng(seed)
    for i in range(5):
        y = 12 + i * 12
        img[y:y + 2, 8:w - 8] = 20
    for _ in range(6):
        x = int(rng.integers(16, w - 24))
        y = int(rng.integers(10, h - 20))
        img[y:y + 14, x:x + 8] = 10
    return img


def _rec(img: np.ndarray, tokens: list[str], ident: str | None = None) -> dict:
    png = png_of(img)
    sha = hashlib.sha256(png).hexdigest()
    return {
        "id": ident or sha[:16],
        "tokens": tokens,
        "png": png,
        "_png": png,
        "width": img.shape[1],
        "height": img.shape[0],
        "source": {"title": "Demo", "licence": "PDM-1.0"},
        "page": "1",
        "staff_index": 0,
    }


def test_unique_exact_duplicate_keeps_one():
    a = _rec(_strip(1), ["note.semibrevis@4"])
    b = dict(a)
    b["page"] = "2"
    kept, dropped = unique([a, b])
    assert len(kept) == 1
    assert len(dropped) == 1
    assert dropped[0]["drop_reason"] == "exact duplicate"
    assert kept[0]["also_from"]


def test_unique_near_duplicate_recrop_and_brightness():
    base = _strip(2, w=180, h=90)
    recrop = base[1:-1, 2:-1]
    bright = np.clip(base.astype(np.int16) + 8, 0, 255).astype(np.uint8)
    tokens = ["clef.C@4", "note.semibrevis@4"]
    kept, dropped = unique([_rec(base, tokens), _rec(recrop, tokens), _rec(bright, tokens)])
    assert len(kept) == 1
    assert len(dropped) == 2
    assert all(d["drop_reason"] in ("near duplicate", "exact duplicate") for d in dropped)


def test_unique_label_conflict_keeps_first():
    img = _strip(3)
    first = _rec(img, ["note.semibrevis@4"])
    # Same staff, slightly brighter, labelled differently: a conflict to review.
    other = np.clip(img.astype(np.int16) + 6, 0, 255).astype(np.uint8)
    second = _rec(other, ["note.minima@4"])
    kept, dropped = unique([first, second])
    assert len(kept) == 1
    assert kept[0]["tokens"] == ["note.semibrevis@4"]
    assert dropped[0]["drop_reason"] == "label conflict"


def test_unique_distinct_staves_are_kept():
    kept, dropped = unique([
        _rec(_strip(4), ["note.semibrevis@4"]),
        _rec(_strip(5), ["note.minima@6"]),
    ])
    assert len(kept) == 2
    assert dropped == []


def test_unique_against_existing_pool():
    pool = [_rec(_strip(6), ["note.brevis@3"])]
    incoming = [_rec(_strip(6), ["note.brevis@3"]), _rec(_strip(7), ["note.fusa@5"])]
    kept, dropped = unique(incoming, existing=pool)
    new_kept = [r for r in kept if not r.get("_from_existing")]
    assert len(new_kept) == 1
    assert new_kept[0]["tokens"] == ["note.fusa@5"]
    assert any(d.get("drop_reason") for d in dropped)


def _staff_png() -> bytes:
    im = Image.new("L", (480, 160), 255)
    draw = ImageDraw.Draw(im)
    for i in range(5):
        y = 40 + i * 16
        draw.line([(20, y), (460, y)], fill=0, width=2)
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


def _project(tmp_path, licence="PDM-1.0", extra=None):
    proj = Project.create(tmp_path / "proj", title="Demo book")
    png = tmp_path / "page.png"
    png.write_bytes(_staff_png())
    import_files(proj, [png])
    proj = Project.open(proj.path)
    page = proj.data.pages[0]
    symbols = [
        {"box": (30, 50, 18, 40), "cls": "clef.C", "pos": 4},
        {"box": (80, 70, 16, 16), "cls": "note.semibrevis", "pos": 4},
        {"box": (120, 70, 16, 16), "cls": "note.minima", "pos": 5},
    ]
    if extra:
        symbols.extend(extra)
    for spec in symbols:
        ops.add_region(proj, page.id, spec["box"], kind="symbol", cls=spec["cls"],
                       status=spec.get("status", "confirmed"), origin=spec.get("origin", "user-click"),
                       pos=spec.get("pos"))
    if licence:
        ops.set_rights(proj, None, {"licence": licence})
    return Project.open(proj.path)


def test_export_writes_zip_of_verified_public_domain_staves(tmp_path):
    proj = _project(tmp_path)
    out = tmp_path / "Demo-staves.zip"
    summary = write_bundle(proj, out)
    assert summary["exported"] >= 1
    assert out.is_file()
    with zipfile.ZipFile(out) as z:
        names = set(z.namelist())
        assert "INDEX.json" in names
        assert "LICENCES.md" in names
        assert "CHECKSUMS.sha256" in names
        index = json.loads(z.read("INDEX.json"))
        assert index["format"] == "lodovico-staves"
        assert index["format_version"] == 1
        assert index["items"]
        item = index["items"][0]
        assert item["tokens"][:2] == ["clef.C@4", "note.semibrevis@4"]
        assert item["source"]["licence"] == "PDM-1.0"
        assert "split" not in item
        png = z.read(item["file"])
        assert hashlib.sha256(png).hexdigest()[:16] == item["id"]
        rec = json.loads(z.read(f"staves/{item['id']}.json"))
        assert rec["tokens"] == item["tokens"]


def test_export_skips_other_licences_and_leftover_suggestions(tmp_path):
    proj = _project(tmp_path, licence="CC-BY-4.0")
    out = tmp_path / "by.zip"
    summary = write_bundle(proj, out)
    assert summary["exported"] == 0
    assert summary["excluded"]
    assert "public domain" in summary["excluded"][0]["reason"]
    assert "licence" in summary["excluded"][0]["hint"].lower() or "licence" in summary["excluded"][0]["reason"]

    proj2 = _project(tmp_path / "b", extra=[
        {"box": (200, 70, 16, 16), "cls": "note.brevis", "pos": 3, "status": "suggested",
         "origin": "staff-ctc-2"},
    ])
    summary2 = write_bundle(proj2, tmp_path / "sug.zip")
    assert summary2["exported"] == 0
    assert summary2["skipped"].get("unconfirmed suggestions")


def _write_bundle(path: Path, items: list[dict], pngs: dict[str, bytes]) -> None:
    staging = path.parent / (path.stem + "-stage")
    (staging / "staves").mkdir(parents=True)
    public = []
    for rec in items:
        ident = rec["id"]
        (staging / "staves" / f"{ident}.png").write_bytes(pngs[ident])
        body = {k: v for k, v in rec.items() if k != "png"}
        body["file"] = f"staves/{ident}.png"
        (staging / "staves" / f"{ident}.json").write_text(json.dumps(body), encoding="utf-8")
        public.append(body)
    (staging / "INDEX.json").write_text(json.dumps({
        "format": "lodovico-staves", "format_version": 1, "items": public,
    }), encoding="utf-8")
    (staging / "LICENCES.md").write_text("# Licences\n", encoding="utf-8")
    lines = []
    for f in sorted(staging.rglob("*")):
        if f.is_file():
            lines.append(f"{hashlib.sha256(f.read_bytes()).hexdigest()}  {f.relative_to(staging).as_posix()}")
    (staging / "CHECKSUMS.sha256").write_text("\n".join(lines) + "\n", encoding="utf-8")
    with zipfile.ZipFile(path, "w") as z:
        for f in sorted(staging.rglob("*")):
            if f.is_file():
                z.write(f, f.relative_to(staging).as_posix())


def test_intake_adds_rejects_and_drops_duplicates(tmp_path):
    img = _strip(8)
    png = png_of(img)
    ident = hashlib.sha256(png).hexdigest()[:16]
    good = {
        "id": ident, "file": f"staves/{ident}.png",
        "tokens": ["clef.C@4", "note.semibrevis@4"],
        "source": {"title": "Demo", "holding_library": "Lib", "shelfmark": "A1",
                   "url": "", "licence": "PDM-1.0", "licence_url": ""},
        "page": "1", "staff_index": 0, "project_id": "a" * 32,
        "lodovico_version": "0", "exported": "2027-01-01T00:00:00+00:00",
    }
    bad_img = _strip(9)
    bad_png = png_of(bad_img)
    bad_id = hashlib.sha256(bad_png).hexdigest()[:16]
    bad = dict(good)
    bad["id"] = bad_id
    bad["file"] = f"staves/{bad_id}.png"
    bad["source"] = dict(good["source"], licence="CC-BY-4.0")
    bundle = tmp_path / "bundle.zip"
    _write_bundle(bundle, [good, bad], {ident: png, bad_id: bad_png})
    real = tmp_path / "real"
    report = intake.intake(bundle, real)
    assert len(report["added"]) == 1
    assert report["rejected"]
    assert (real / "INDEX.json").is_file()
    items = json.loads((real / "INDEX.json").read_text(encoding="utf-8"))["items"]
    assert items[0]["split"] in ("train", "val")
    assert (real / items[0]["file"]).is_file()
    again = intake.intake(bundle, real)
    assert again["added"] == []
    assert again["duplicates"]


def test_intake_dry_run_writes_nothing(tmp_path):
    img = _strip(10)
    png = png_of(img)
    ident = hashlib.sha256(png).hexdigest()[:16]
    rec = {
        "id": ident, "file": f"staves/{ident}.png",
        "tokens": ["note.minima@4"],
        "source": {"title": "Other", "holding_library": "", "shelfmark": "",
                   "url": "", "licence": "CC0-1.0", "licence_url": ""},
        "page": "2", "staff_index": 0, "project_id": "b" * 32,
        "lodovico_version": "0", "exported": "2027-01-01T00:00:00+00:00",
    }
    bundle = tmp_path / "dry.zip"
    _write_bundle(bundle, [rec], {ident: png})
    real = tmp_path / "real-dry"
    report = intake.intake(bundle, real, dry_run=True)
    assert report["added"]
    assert not real.exists()


def test_cli_export_staves(tmp_path):
    import os
    import subprocess
    import sys
    proj = _project(tmp_path)
    out = tmp_path / "cli-staves.zip"
    env = dict(os.environ)
    r = subprocess.run(
        [sys.executable, "-m", "lodovico", "export-staves", str(proj.path), "--out", str(out)],
        capture_output=True, text=True, env=env, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    assert out.is_file()
    assert "Exported" in r.stdout


def test_intake_refuses_path_escape(tmp_path):
    bad = tmp_path / "hostile.zip"
    with zipfile.ZipFile(bad, "w") as z:
        z.writestr("../INDEX.json", "{}")
        z.writestr("CHECKSUMS.sha256", "")
    try:
        intake.read_bundle(bad)
    except Exception as e:
        assert "unexpected" in str(e).lower() or "not a" in str(e).lower() or "damaged" in str(e).lower()
    else:
        raise AssertionError("a hostile zip should be refused")
