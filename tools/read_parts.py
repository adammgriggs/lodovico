"""Run the full Lodovico pipeline on part pages and time it.

    python tools/read_parts.py PAGE.jpg [PAGE.jpg ...] [--out DIR] [--threads 2] [--title T]

Per page: decode, layout (staves), symbol model + rest check, rhythm (late16) + pitch,
voice assembly and MEI (validated). Writes DIR/<page>.voice.json and DIR/<page>.mei and a
timing summary (wall clock per page min/median/max; model load cold = first load in this
process including onnxruntime import, warm = a second load).
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time
from pathlib import Path

T0 = time.perf_counter()
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


def staves_for(g, res, dets):
    import numpy as np
    from lodovico.symbols.strips import _line, staff_geometry
    out = []
    for si, st in enumerate(res.staves):
        syms = [d for d in dets if d["staff"] == si]

        def at(x, st=st):
            return [float(np.interp(x, *_line(st, i))) for i in range(5)]
        out.append({"n": si + 1, "symbols": syms, "line_ys_at": at, "space": staff_geometry(st)[2]})
    return out


def read_page(path, sess, card, title="Untitled", label="Voice"):
    import numpy as np
    from PIL import Image
    from lodovico import layout, voice as V
    from lodovico.symbols import detector
    t = {}
    a = time.perf_counter()
    g = np.asarray(Image.open(path).convert("L"))
    t["decode"] = time.perf_counter() - a
    a = time.perf_counter()
    res = layout.analyse(g)
    t["layout"] = time.perf_counter() - a
    a = time.perf_counter()
    dets = detector.detect_page(g, res.staves, sess, card.get("threshold", 0.3))
    t["symbols"] = time.perf_counter() - a
    a = time.perf_counter()
    staves = staves_for(g, res, dets)
    voice = V.assemble(staves, gray=g)
    t["rhythm_pitch_voice"] = time.perf_counter() - a
    a = time.perf_counter()
    mei = V.to_mei(voice, title=title, label=label, source=Path(path).name)
    t["mei"] = time.perf_counter() - a
    t["total"] = sum(t.values())
    return {"voice": voice, "mei": mei, "staves": staves, "gray_shape": g.shape, "times": t,
            "n_staves": len(res.staves), "n_symbols": len(dets)}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("pages", nargs="+", type=Path)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--threads", type=int, default=2)
    ap.add_argument("--title", default="Untitled")
    a = ap.parse_args(argv)
    from lodovico.symbols import detector
    t_imp = time.perf_counter() - T0
    s = time.perf_counter()
    sess, card = detector.load(threads=a.threads)
    cold = time.perf_counter() - s
    s = time.perf_counter()
    sess2, _ = detector.load(threads=a.threads)
    warm = time.perf_counter() - s
    del sess2
    rows = []
    for p in a.pages:
        r = read_page(p, sess, card, a.title, p.stem)
        tot = r["times"]["total"]
        rows.append({"page": p.name, "staves": r["n_staves"], "symbols": r["n_symbols"],
                     "events": sum(len(st["events"]) for st in r["voice"]["staves"]),
                     "times_s": {k: round(v, 3) for k, v in r["times"].items()}})
        print(f"{p.name}: {r['n_staves']} staves, {r['n_symbols']} symbols, {tot:.2f} s "
              f"{ {k: round(v, 2) for k, v in r['times'].items()} }", flush=True)
        if a.out:
            a.out.mkdir(parents=True, exist_ok=True)
            (a.out / (p.stem + ".mei")).write_bytes(r["mei"])
            (a.out / (p.stem + ".voice.json")).write_text(json.dumps(r["voice"], default=str, indent=1))
    tots = [r["times_s"]["total"] for r in rows]
    summ = {"cpus": os.cpu_count(), "onnx_threads": a.threads, "python_and_imports_s": round(t_imp, 3),
            "model_load_cold_s": round(cold, 3), "model_load_warm_s": round(warm, 3),
            "per_page_s": {"min": min(tots), "median": round(statistics.median(tots), 3), "max": max(tots)},
            "pages": rows}
    print(json.dumps({k: v for k, v in summ.items() if k != "pages"}))
    if a.out:
        (a.out / "timing.json").write_text(json.dumps(summ, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
