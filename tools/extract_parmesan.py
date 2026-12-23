"""Take Parmesan outlines out of LilyPond's Emmentaler font.

The screens draw notes, rests and signs from SVG paths, not from a font file
at runtime. This helper reads emmentaler-20.otf (built from the parmesan-*.mf
Metafont sources) and writes those paths into web/src/glyphs/parmesan.ts.

The paths are stored in staff spaces, with the font's own origin kept, and
with the y axis turned the way SVG expects (downwards). One staff space in
Emmentaler-20 is 250 font units.

This script is only needed when the shipped outlines are rebuilt. Running
Lodovico does not need FontTools or LilyPond.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

# Glyphs the palette and overlay actually draw. Names are LilyPond's.
GLYPHS = [
    # Petrucci heads for the shorter values; mensural heads for breve and longer.
    "noteheads.s0petrucci", "noteheads.s1petrucci", "noteheads.s2petrucci",
    "noteheads.s0blackpetrucci", "noteheads.s1blackpetrucci", "noteheads.s2blackpetrucci",
    "noteheads.sM1mensural", "noteheads.sM1blackmensural",
    "noteheads.uM2mensural", "noteheads.dM2mensural",
    "noteheads.uM2blackmensural", "noteheads.dM2blackmensural",
    "noteheads.uM3mensural", "noteheads.dM3mensural",
    "noteheads.uM3blackmensural", "noteheads.dM3blackmensural",
    # Mensural rests, including the invented 16th (semifusa) rest.
    "rests.M3mensural", "rests.M2mensural", "rests.M1mensural",
    "rests.0mensural", "rests.1mensural", "rests.2mensural",
    "rests.3mensural", "rests.4mensural",
    # Mensural flags, "anywhere" placement, up and down.
    "flags.mensuralu23", "flags.mensurald23",
    "flags.mensuralu24", "flags.mensurald24",
    # Petrucci clefs, matching the Petrucci heads.
    "clefs.petrucci.c1", "clefs.petrucci.c2", "clefs.petrucci.c3",
    "clefs.petrucci.c4", "clefs.petrucci.c5",
    "clefs.petrucci.f", "clefs.petrucci.g",
    # Mensural sharp and flat. Parmesan has no mensural natural or double signs.
    "accidentals.mensural1", "accidentals.mensuralM1",
    # Parmesan duration dot (the vaticana dot in parmesan-dots.mf).
    "dots.dotvaticana",
    "custodes.mensural.u2", "custodes.mensural.d2",
    "timesig.mensural44", "timesig.mensural22", "timesig.mensural32",
    "timesig.mensural34", "timesig.mensural64", "timesig.mensural94",
    "timesig.mensural48", "timesig.mensural24",
]

# Emmentaler-20: design size 20 pt, staff space 5 pt, 1000 units per em.
UNITS_PER_SPACE = 250.0


def _round(n: float) -> float:
    return round(n, 4)


def extract(font_path: Path) -> dict:
    from fontTools.pens.boundsPen import BoundsPen
    from fontTools.pens.svgPathPen import SVGPathPen
    from fontTools.pens.transformPen import TransformPen
    from fontTools.ttLib import TTFont

    font = TTFont(font_path)
    glyphs = font.getGlyphSet()
    out = {}
    # Font y grows upwards; SVG y grows downwards. Scale to staff spaces.
    transform = (1 / UNITS_PER_SPACE, 0, 0, -1 / UNITS_PER_SPACE, 0, 0)
    for name in GLYPHS:
        if name not in glyphs:
            raise SystemExit(f"The font has no glyph named {name}.")
        svg = SVGPathPen(glyphs)
        glyphs[name].draw(TransformPen(svg, transform))
        bounds = BoundsPen(glyphs)
        glyphs[name].draw(TransformPen(bounds, transform))
        box = bounds.bounds or (0, 0, 0, 0)
        out[name] = {
            "d": svg.getCommands(),
            "width": _round(glyphs[name].width / UNITS_PER_SPACE),
            "x": _round(box[0]),
            "y": _round(box[1]),
            "w": _round(box[2] - box[0]),
            "h": _round(box[3] - box[1]),
        }
    return out


def write_ts(glyphs: dict, dest: Path) -> None:
    lines = [
        "// Parmesan outlines from LilyPond's Emmentaler font.",
        "//",
        "// Each path is one glyph, already scaled so that 1 unit is one staff",
        "// space, and already turned so that y grows downwards as SVG expects.",
        "// The origin is the font's own origin: a note head sits on that point,",
        "// a clef sits on its staff line, and a flag hangs from the stem tip.",
        "//",
        "// Source, version and licence are recorded in SOURCES.json next to",
        "// this file. The drawings are used by the score overlay, the Add-symbol",
        "// shadow, and the Palette tab.",
        "export type ParmesanGlyph = { d: string; width: number; x: number; y: number; w: number; h: number };",
        "",
        "export const PARMESAN: Record<string, ParmesanGlyph> = {",
    ]
    for name, g in glyphs.items():
        d = json.dumps(g["d"])
        lines.append(
            f'  {json.dumps(name)}: {{ d: {d}, width: {g["width"]}, '
            f'x: {g["x"]}, y: {g["y"]}, w: {g["w"]}, h: {g["h"]} }},'
        )
    lines.append("};")
    lines.append("")
    dest.write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("font", type=Path, help="emmentaler-20.otf built from the Parmesan Metafont sources")
    parser.add_argument("--out", type=Path, default=Path("web/src/glyphs/parmesan.ts"))
    args = parser.parse_args()
    glyphs = extract(args.font)
    write_ts(glyphs, args.out)
    digest = hashlib.sha256(args.font.read_bytes()).hexdigest()
    print(f"wrote {args.out} ({len(glyphs)} glyphs) from {args.font} sha256={digest}")


if __name__ == "__main__":
    main()
