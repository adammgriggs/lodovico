"""Export the tagged staves of a page as one voice in MEI (mensural).

    python tools/voice_page.py [PAGE] --out voice.mei
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))
from rhythm_page import FIX, staves_of  # noqa: E402
from lodovico import voice as V  # noqa: E402


def build(page="onb/gabrieli_ss1597_c32.jpg"):
    from PIL import Image
    g = np.asarray(Image.open(FIX / page).convert("L"))
    sts, S = staves_of(page)
    staves = []
    for k, st, top, bot, syms in sts:
        def at(x, st=st):
            return [float(np.interp(x, *zip(*sorted(ln)))) for ln in st["lines"]]
        staves.append({"n": k, "symbols": syms, "line_ys_at": at, "space": S})
    return V.assemble(staves, gray=g)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("page", nargs="?", default="onb/gabrieli_ss1597_c32.jpg")
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args(argv)
    v = build(a.page)
    data = V.to_mei(v, title="Giovanni Gabrieli, Jubilemus singuli (Sacrae symphoniae, 1597), Cantus p. 27",
                    label="Cantus", source=a.page)
    a.out.write_bytes(data)
    print(f"{a.out}: {len(data)} bytes, {V.minims_total(v)} minims, flags {len(v['flags'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
