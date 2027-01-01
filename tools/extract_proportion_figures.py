"""Take the proportion-figure outlines 2 and 3 out of Josefin Sans.

The screens draw these figures as fixed SVG paths, not by loading a font at
runtime. This helper downloads the upright variable font at extraction time,
sets the weight to 600, and writes the default outlines of "2" and "3" into
web/src/glyphs/figures.ts.

The outlines are scaled so that one unit is one staff space, and turned so
that y grows downwards as SVG expects. The derived outlines are not the
Josefin Sans font itself: the font has a Reserved Font Name, so the shipped
file credits them as a numeral outline drawn from Josefin Sans (SIL OFL 1.1).

This script is only needed when the shipped outlines are rebuilt. Running
Lodovico does not need FontTools. The .ttf is not committed.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import urllib.request
from pathlib import Path

from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont

FONT_URL = "https://raw.githubusercontent.com/google/fonts/main/ofl/josefinsans/JosefinSans%5Bwght%5D.ttf"
# Height of a capital-like figure on the staff, in staff spaces. The old
# text drawing used about 0.9 staff spaces; 1.15 keeps the new outline
# readable on the Palette without overflowing the time-sign box.
FIGURE_HEIGHT = 1.15
WEIGHT = 600


def _download(dest: Path) -> bytes:
    dest.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(FONT_URL, timeout=60) as resp:
        data = resp.read()
    dest.write_bytes(data)
    return data


def _glyph_path(font: TTFont, name: str, scale: float) -> dict:
    glyph_set = font.getGlyphSet()
    glyph = glyph_set[name]
    pen = SVGPathPen(glyph_set)
    # Font y grows upwards; SVG y grows downwards. Centre the outline on x=0
    # after measuring, so the figure sits on the middle of its drawing.
    transform = TransformPen(pen, (scale, 0, 0, -scale, 0, 0))
    glyph.draw(transform)
    d = pen.getCommands()
    # Bounding box from the transformed outline.
    from fontTools.pens.boundsPen import BoundsPen
    bounds = BoundsPen(glyph_set)
    glyph.draw(TransformPen(bounds, (scale, 0, 0, -scale, 0, 0)))
    if not bounds.bounds:
        raise SystemExit(f"The glyph {name} has no outline.")
    x0, y0, x1, y1 = bounds.bounds
    width = x1 - x0
    # Shift so the outline is centred sideways and its vertical middle is y=0.
    cx = (x0 + x1) / 2
    cy = (y0 + y1) / 2
    pen2 = SVGPathPen(glyph_set)
    glyph.draw(TransformPen(pen2, (scale, 0, 0, -scale, -cx, -cy)))
    d = _round_path(pen2.getCommands())
    return {
        "d": d,
        "width": round(width, 4),
        "x": round(x0 - cx, 4),
        "y": round(y0 - cy, 4),
        "w": round(width, 4),
        "h": round(y1 - y0, 4),
    }


def _round_path(d: str) -> str:
    """Keep four decimal places so the shipped path stays short and stable."""
    import re

    def repl(m: re.Match) -> str:
        v = float(m.group(0))
        t = f"{v:.4f}".rstrip("0").rstrip(".")
        return t if t != "-0" else "0"

    return re.sub(r"-?\d+\.\d+", repl, d)


def extract(ttf: Path) -> dict:
    font = TTFont(ttf)
    if "fvar" in font:
        font = instantiateVariableFont(font, {"wght": WEIGHT}, inplace=False)
    upem = font["head"].unitsPerEm
    cmap = font.getBestCmap() or {}
    names = {}
    for ch in ("2", "3"):
        g = cmap.get(ord(ch))
        if not g:
            raise SystemExit(f"The font has no glyph for '{ch}'.")
        names[ch] = g
    # Scale so the taller of the two figures is FIGURE_HEIGHT staff spaces.
    glyph_set = font.getGlyphSet()
    heights = []
    for gname in names.values():
        from fontTools.pens.boundsPen import BoundsPen
        b = BoundsPen(glyph_set)
        glyph_set[gname].draw(b)
        if b.bounds:
            heights.append(b.bounds[3] - b.bounds[1])
    if not heights:
        raise SystemExit("The figure glyphs have no outline.")
    scale = FIGURE_HEIGHT / max(heights)
    figures = {ch: _glyph_path(font, names[ch], scale) for ch in names}
    return {
        "figures": figures,
        "units_per_em": upem,
        "weight": WEIGHT,
        "scale": scale,
        "glyph_names": names,
    }


def write_ts(figures: dict, dest: Path) -> None:
    lines = [
        "// Proportion-figure outlines drawn from Josefin Sans (SIL OFL 1.1).",
        "//",
        "// These are the default upright outlines of the digits 2 and 3 at",
        "// weight 600, extracted once with FontTools. They are not the Josefin",
        "// Sans font: that name is reserved. The screens draw these paths in",
        "// the Palette, Fair copy and the score overlay. No font is loaded at",
        "// runtime, and no OpenType stylistic sets are used.",
        "//",
        "// Rebuild with: python tools/extract_proportion_figures.py",
        "export type FigureGlyph = { d: string; width: number; x: number; y: number; w: number; h: number };",
        "",
        "export const FIGURES: Record<string, FigureGlyph> = {",
    ]
    for ch in ("2", "3"):
        g = figures[ch]
        d = g["d"].replace("\\", "\\\\").replace('"', '\\"')
        lines.append(
            f'  "{ch}": {{ d: "{d}", width: {g["width"]}, x: {g["x"]}, y: {g["y"]}, w: {g["w"]}, h: {g["h"]} }},'
        )
    lines.append("};")
    lines.append("")
    dest.write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ttf", type=Path, help="already downloaded Josefin Sans variable font")
    parser.add_argument("--out", type=Path, default=Path("web/src/glyphs/figures.ts"))
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    ttf = args.ttf or Path("/tmp/josefin/JosefinSans.ttf")
    if not ttf.is_file():
        print(f"Downloading {FONT_URL}")
        _download(ttf)
    data = ttf.read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    result = extract(ttf)
    out = args.out if args.out.is_absolute() else root / args.out
    write_ts(result["figures"], out)
    meta = {
        "sha256_font": sha,
        "url": FONT_URL,
        "weight": WEIGHT,
        "glyph_names": result["glyph_names"],
        "figures": result["figures"],
    }
    print(json.dumps({k: meta[k] for k in ("sha256_font", "weight", "glyph_names")}, indent=2))
    print(f"Wrote {out}")


if __name__ == "__main__":
    main()
