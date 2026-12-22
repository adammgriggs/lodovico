"""Deep-zoom image pyramids for smooth zoom and pan in the facsimile pane.

A page image is cut into 512-pixel JPEG tiles at every zoom level (the Deep
Zoom layout that OpenSeadragon reads), so the browser only ever loads the
tiles it is showing, even for a 200-megapixel scan. Pyramids are made in the
helper process (time and memory limits apply), written to a temporary folder
and renamed into place when complete. They are kept in the project's
``tiles/`` folder, named after the image's checksum, and can always be rebuilt.
"""

from __future__ import annotations

import json
import math
import os
import shutil
import uuid
from pathlib import Path
from typing import Any, Callable

from . import errors as E
from .limits import Limits

TILE = 510          # 510 + 2 x 1 pixel overlap = 512-pixel tiles
OVERLAP = 1
QUALITY = 85
THUMB = 256
FORMAT = "jpg"


def tile_key(page_id: str, sha: str) -> str:
    return f"{page_id}-{sha[:16]}"


def levels_for(w: int, h: int) -> int:
    return int(math.ceil(math.log2(max(w, h)))) if max(w, h) > 1 else 0


def level_size(w: int, h: int, level: int, max_level: int) -> tuple[int, int]:
    s = 2 ** (max_level - level)
    return max(1, math.ceil(w / s)), max(1, math.ceil(h / s))


def build_pyramid(*, emit: Callable[[str, Any], None], src: str, out_dir: str, limits: dict,
                  tile: int = TILE, overlap: int = OVERLAP, quality: int = QUALITY) -> dict:
    """Runs in the helper process. Writes ``out_dir`` (must not exist) atomically."""
    from PIL import Image
    lim = Limits.from_dict(limits)
    Image.MAX_IMAGE_PIXELS = lim.max_pixels
    out = Path(out_dir)
    tmp = out.with_name(f".tmp-{out.name}-{uuid.uuid4().hex[:8]}")
    tmp.mkdir(parents=True)
    try:
        with Image.open(src) as im0:
            w, h = im0.size
            if w * h > lim.max_pixels or max(w, h) > lim.max_side:
                raise E.TooLarge("The page image is larger than the pixel limit.")
            im0.load()
            img = im0.convert("L") if im0.mode in ("1", "L", "LA", "I", "I;16", "F") else im0.convert("RGB")
        max_level = levels_for(w, h)
        total = sum(math.ceil(level_size(w, h, L, max_level)[0] / tile) *
                    math.ceil(level_size(w, h, L, max_level)[1] / tile) for L in range(max_level + 1))
        emit("total", total)
        done = 0
        thumb_done = False
        for level in range(max_level, -1, -1):
            lw, lh = level_size(w, h, level, max_level)
            if img.size != (lw, lh):
                img = img.resize((lw, lh), Image.Resampling.BOX if lw * 2 >= img.width else Image.Resampling.LANCZOS)
            if not thumb_done and max(lw, lh) <= THUMB:
                img.save(tmp / "thumb.jpg", quality=80)
                thumb_done = True
            ldir = tmp / str(level)
            ldir.mkdir()
            cols, rows = math.ceil(lw / tile), math.ceil(lh / tile)
            for y in range(rows):
                for x in range(cols):
                    x0 = max(0, x * tile - overlap)
                    y0 = max(0, y * tile - overlap)
                    x1 = min(lw, (x + 1) * tile + overlap)
                    y1 = min(lh, (y + 1) * tile + overlap)
                    img.crop((x0, y0, x1, y1)).save(ldir / f"{x}_{y}.{FORMAT}", quality=quality)
                done += cols
                emit("progress", done)
        if not thumb_done:  # pragma: no cover - level 0 is 1x1, so always reached
            img.save(tmp / "thumb.jpg", quality=80)
        info = {"width": w, "height": h, "tileSize": tile, "overlap": overlap, "format": FORMAT,
                "maxLevel": max_level}
        (tmp / "info.json").write_text(json.dumps(info))
        try:
            os.replace(tmp, out)
        except OSError:
            if (out / "info.json").is_file():  # built by someone else meanwhile
                shutil.rmtree(tmp, ignore_errors=True)
            else:
                raise
        return info
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise


def read_info(tile_dir: Path) -> dict | None:
    try:
        info = json.loads((tile_dir / "info.json").read_text("utf-8"))
        if all(isinstance(info.get(k), int) for k in ("width", "height", "tileSize", "overlap", "maxLevel")):
            return info
    except (OSError, ValueError):
        pass
    return None
