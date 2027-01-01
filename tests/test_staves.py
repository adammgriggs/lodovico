"""Staff tokens, duplicate filtering, and intake of a tiny exchange bundle."""
from __future__ import annotations

import hashlib
import json
import sys
import zipfile
from pathlib import Path

import numpy as np

from lodovico.staves import png_of, unique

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


def _write_bundle(path: Path, items: list[dict], images: dict[str, bytes], strips: dict[str, bytes]) -> None:
    staging = path.parent / (path.stem + "-stage")
    (staging / "strips").mkdir(parents=True)
    (staging / "images").mkdir(parents=True)
    public = []
    for rec in items:
        ident = rec["id"]
        (staging / "images" / f"{ident}.png").write_bytes(images[ident])
        (staging / "strips" / f"{ident}.png").write_bytes(strips[ident])
        body = {k: v for k, v in rec.items() if k not in ("png", "_png")}
        body["strip"] = f"strips/{ident}.png"
        body["image"] = f"images/{ident}.png"
        public.append(body)
    (staging / "INDEX.json").write_text(json.dumps({
        "format": "lodovico-exchange", "format_version": 1, "items": public,
    }), encoding="utf-8")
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
    image_png = png_of(img)
    ident = hashlib.sha256(image_png).hexdigest()[:16]
    strip_png = png_of(_strip(18))
    good = {
        "id": ident,
        "tokens": ["clef.C@4", "note.semibrevis@4"],
        "source": {"title": "Demo", "holding_library": "Lib", "shelfmark": "A1",
                   "url": "", "licence": "PDM-1.0", "licence_url": ""},
        "staff_index": 0,
    }
    bad_img = _strip(9)
    bad_image = png_of(bad_img)
    bad_id = hashlib.sha256(bad_image).hexdigest()[:16]
    bad = dict(good)
    bad["id"] = bad_id
    bad["source"] = dict(good["source"], licence="CC-BY-4.0")
    bundle = tmp_path / "bundle.zip"
    _write_bundle(bundle, [good, bad],
                  {ident: image_png, bad_id: bad_image},
                  {ident: strip_png, bad_id: png_of(_strip(19))})
    real = tmp_path / "real"
    report = intake.intake(bundle, real)
    assert len(report["added"]) == 1
    assert report["rejected"]
    items = json.loads((real / "INDEX.json").read_text(encoding="utf-8"))["items"]
    assert items[0]["split"] in ("train", "val")
    again = intake.intake(bundle, real)
    assert again["added"] == []
    assert again["duplicates"]


def test_intake_dry_run_writes_nothing(tmp_path):
    img = _strip(10)
    image_png = png_of(img)
    ident = hashlib.sha256(image_png).hexdigest()[:16]
    rec = {
        "id": ident,
        "tokens": ["note.minima@4"],
        "source": {"title": "Other", "holding_library": "", "shelfmark": "",
                   "url": "", "licence": "CC0-1.0", "licence_url": ""},
        "staff_index": 0,
    }
    bundle = tmp_path / "dry.zip"
    _write_bundle(bundle, [rec], {ident: image_png}, {ident: png_of(_strip(20))})
    real = tmp_path / "real-dry"
    report = intake.intake(bundle, real, dry_run=True)
    assert report["added"]
    assert not real.exists()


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


def test_intake_refuses_old_staves_format(tmp_path):
    path = tmp_path / "old.zip"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("INDEX.json", json.dumps({"format": "lodovico-staves", "format_version": 1, "items": []}))
        z.writestr("CHECKSUMS.sha256", "")
    try:
        intake.read_bundle(path)
    except Exception as e:
        text = str(e).lower()
        assert "exchange" in text or "not a" in text or "checksum" in text or "unexpected" in text
    else:
        raise AssertionError("the old lodovico-staves format should be refused")
